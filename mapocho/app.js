/* Monitor Mapocho — mediciones del río Mapocho y sus afluentes. */
const state = {
  data: null,
  rivers: null,
  map: null,
  layers: {},
  stationMarkers: {},
  chart: null,
  paramsByKey: {},
  stationsById: {},
  param: "cobre total",
  station: "RM-LA",
  source: "",
  range: "1A",
  tab: "latest",
};

const GROUP_COLORS = {
  "Río Mapocho": "#0b6bcb",
  "Estero San Francisco y quebradas": "#dc2626",
  "Afluentes cordilleranos": "#0d9488",
  "Afluentes y canales": "#d97706",
  "Otros puntos de la cuenca": "#64748b",
};
const SOURCE_COLORS = { SMA: "#dc2626", DGA: "#0b6bcb", DGA_SENSOR: "#0d9488" };
const SOURCE_SHORT = { SMA: "SMA 2026", DGA: "DGA 2020–2025", DGA_SENSOR: "Sensor DGA" };
const PALETTE = [
  "#0b6bcb", "#dc2626", "#0d9488", "#d97706", "#7c3aed", "#db2777",
  "#2563eb", "#059669", "#ea580c", "#4f46e5", "#be123c", "#0e7490",
];

const esc = (s) => String(s ?? "").replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const nf0 = new Intl.NumberFormat("es-CL", { maximumFractionDigits: 0 });
const nf1 = new Intl.NumberFormat("es-CL", { maximumFractionDigits: 1 });

function fmtInt(v) {
  if (v == null || !Number.isFinite(Number(v))) return "—";
  return nf0.format(Number(v));
}
function fmtVal(v) {
  if (v == null || !Number.isFinite(Number(v))) return "—";
  const n = Number(v), a = Math.abs(n);
  if (a >= 100) return n.toLocaleString("es-CL", { maximumFractionDigits: 1 });
  if (a >= 1) return n.toLocaleString("es-CL", { maximumFractionDigits: 2 });
  if (a >= 0.01) return n.toLocaleString("es-CL", { maximumFractionDigits: 4 });
  return n.toLocaleString("es-CL", { maximumFractionDigits: 6 });
}
function fmtTs(ts) {
  if (!ts) return "—";
  return String(ts).replace("T", " ").slice(0, 16);
}
function tsToMs(ts) {
  const s = String(ts || "");
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return new Date(s + "T12:00:00").getTime();
  return new Date(s).getTime();
}
function cutoffForRange(range) {
  if (!state.data || range === "ALL") return null;
  const end = state.data.coverage.end;
  if (!end) return null;
  const days = range === "1M" ? 30 : range === "3M" ? 90 : 365;
  const d = new Date(end + "T12:00:00Z");
  if (Number.isNaN(d.getTime())) return null;
  d.setUTCDate(d.getUTCDate() - days);
  return d.toISOString().slice(0, 10);
}
function sourcePill(source) {
  const cls = source === "SMA" ? "src-sma" : (source === "DGA_SENSOR" ? "src-sensor" : "src-dga");
  return `<span class="pill ${cls}">${esc(SOURCE_SHORT[source] || source || "—")}</span>`;
}
function sourceLabel(source) {
  if (source === "SMA") return "SMA fiscalización 2026";
  if (source === "DGA_SENSOR") return "DGA sensor diario 2020–2026";
  if (source === "DGA") return "DGA red nacional 2020–2025";
  return source || "—";
}

async function loadJSON(url) {
  const r = await fetch(url, { cache: "no-store" });
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return r.json();
}

/* ---------- límites y filtrado ---------- */
function limitForStation(paramKey, stationId) {
  const param = state.paramsByKey[paramKey];
  if (!param) return null;
  const limits = param.limits || [];
  if (!limits.length) return null;
  const st = stationId === "__all__" ? null : state.stationsById[stationId];
  let candidates;
  if (stationId === "__all__") {
    candidates = limits.filter((l) => (l.area || "todas") === "todas");
  } else {
    candidates = limits.filter((l) => {
      const area = (l.area || "").trim();
      if (area === "todas") return true;
      return !!(st && st.area_ds53 && area === st.area_ds53);
    });
  }
  if (!candidates.length) return null;
  const mins = candidates.filter((l) => l.min != null).map((l) => ({ v: Number(l.min), l }));
  const maxs = candidates.filter((l) => l.max != null).map((l) => ({ v: Number(l.max), l }));
  if (!mins.length && !maxs.length) return null;
  const low = mins.length ? mins.reduce((a, b) => (b.v > a.v ? b : a)) : null;
  const high = maxs.length ? maxs.reduce((a, b) => (b.v < a.v ? b : a)) : null;
  const binding = low || high;
  const norms = Array.from(new Set(candidates.map((l) => l.norm).filter(Boolean)));
  let norm = binding ? binding.l.norm : (norms[0] || "");
  if (low && high && low.l.norm !== high.l.norm) norm = `${low.l.norm} + ${high.l.norm}`;
  return {
    min: low ? low.v : null,
    max: high ? high.v : null,
    norm,
    norms,
    area: binding ? binding.l.area : "todas",
    unit: binding ? binding.l.unit : param.unit,
  };
}

function pointExceeds(value, lim) {
  if (!lim || value == null || !Number.isFinite(Number(value))) return null;
  const v = Number(value);
  if (lim.max != null && v > lim.max) return { over: true, direction: "max", limit: lim.max };
  if (lim.min != null && v < lim.min) return { over: true, direction: "min", limit: lim.min };
  return null;
}

function filteredSeries(opts = {}) {
  if (!state.data) return [];
  const cutoff = cutoffForRange(state.range);
  const out = [];
  for (const s of state.data.series) {
    if (s.param_key !== state.param) continue;
    if (state.source && s.source !== state.source) continue;
    if (state.station !== "__all__" && s.station_id !== state.station) continue;
    let pts = s.points || [];
    if (cutoff) pts = pts.filter((p) => String(p[0]).slice(0, 10) >= cutoff);
    if (!pts.length) continue;
    out.push({ ...s, points: pts });
  }
  out.sort((a, b) => {
    const d = (state.station === "__all__" ? b.points.length - a.points.length : 0);
    if (d) return d;
    return String(a.source).localeCompare(String(b.source));
  });
  if (opts.chart && state.station === "__all__") return out.slice(0, 10);
  return out;
}

/* ---------- mapa ---------- */
function initMap() {
  state.map = L.map("map", { preferCanvas: true, zoomControl: true })
    .setView([-33.45, -70.55], 10);
  if (window.OpenWAQ) window.OpenWAQ.addCitySearch(state.map);
  L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}", {
    maxZoom: 19,
    maxNativeZoom: 16,
    attribution: "Tiles &copy; Esri &mdash; Esri, HERE, Garmin, &copy; OpenStreetMap contributors",
  }).addTo(state.map);
  L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}", {
    maxZoom: 19,
    maxNativeZoom: 16,
    attribution: "",
  }).addTo(state.map);
  L.control.scale({ imperial: false }).addTo(state.map);

  const riverGroup = L.layerGroup().addTo(state.map);
  L.geoJSON(state.rivers, {
    style: (ft) => {
      const name = (ft.properties || {}).name || "";
      const isMain = name === "Río Mapocho";
      return {
        color: isMain ? "#0b6bcb" : "#38bdf8",
        weight: isMain ? 3.2 : 1.6,
        opacity: isMain ? 0.85 : 0.6,
        fillOpacity: 0,
      };
    },
    onEachFeature: (ft, layer) => {
      const name = (ft.properties || {}).name || "Curso de agua";
      layer.bindTooltip(name, { sticky: true });
    },
  }).addTo(riverGroup);
  state.layers.rivers = riverGroup;

  const stationGroup = L.layerGroup().addTo(state.map);
  state.layers.stations = stationGroup;
  const coords = [];
  for (const st of state.data.stations) {
    if (st.lat == null || st.lon == null) continue;
    const color = GROUP_COLORS[st.group] || "#64748b";
    const r = Math.min(11, 5 + Math.log10(Math.max(10, st.n_points || 10)) * 1.45);
    const hasAlert = (st.n_exceedances || 0) > 0 && (st.max_times_limit || 0) >= 10;
    const marker = L.circleMarker([st.lat, st.lon], {
      radius: r,
      color: hasAlert ? "#7f1d1d" : "#ffffff",
      weight: hasAlert ? 2.4 : 1.5,
      fillColor: color,
      fillOpacity: 0.86,
    });
    const excTxt = st.n_exceedances
      ? `Superaciones: <b>${fmtInt(st.n_exceedances)}</b> · máx. <b>${fmtVal(st.max_times_limit)}×</b>${st.worst_param ? ` (${esc(st.worst_param)})` : ""}`
      : "Sin superaciones registradas";
    const latestTxt = st.latest
      ? `<br>Última: ${esc(st.latest.parameter)} = <b>${fmtVal(st.latest.value)}</b> ${esc(st.latest.unit || "")} (${esc(fmtTs(st.latest.ts))})`
      : "";
    marker.bindTooltip(
      `<b>${esc(st.name)}</b><br>${esc(st.group)} · ${esc(st.source || "sin fuente")}` +
      `<br>${fmtInt(st.n_params)} parámetros · ${fmtInt(st.n_points)} mediciones` +
      `<br>${excTxt}${latestTxt}`,
      { sticky: true, maxWidth: 320 }
    );
    marker.on("click", () => selectStation(st.id, false));
    marker.addTo(stationGroup);
    state.stationMarkers[st.id] = marker;
    coords.push([st.lat, st.lon]);
  }
  if (coords.length) state.map.fitBounds(L.latLngBounds(coords), { padding: [24, 24] });
  highlightMarker();
}

function highlightMarker() {
  for (const [id, marker] of Object.entries(state.stationMarkers)) {
    const st = state.stationsById[id] || {};
    const alert = (st.n_exceedances || 0) > 0 && (st.max_times_limit || 0) >= 10;
    const selected = id === state.station;
    marker.setStyle({
      color: selected ? "#0f172a" : (alert ? "#7f1d1d" : "#ffffff"),
      weight: selected ? 3.4 : (alert ? 2.4 : 1.5),
    });
    if (selected) marker.bringToFront();
  }
}

/* ---------- controles ---------- */
function populateControls() {
  const paramSel = document.getElementById("paramSelect");
  const keySet = new Set(state.data.key_params || []);
  const keyOpts = [];
  const otherOpts = [];
  for (const p of state.data.parameters) {
    const label = `${p.label}${p.unit ? ` (${p.unit})` : ""}`;
    const opt = `<option value="${esc(p.key)}">${esc(label)}</option>`;
    if (keySet.has(p.key)) keyOpts.push(opt); else otherOpts.push(opt);
  }
  paramSel.innerHTML =
    `<optgroup label="Parámetros destacados">${keyOpts.join("")}</optgroup>` +
    `<optgroup label="Otros parámetros (${otherOpts.length})">${otherOpts.join("")}</optgroup>`;
  if (!state.paramsByKey[state.param]) state.param = state.data.key_params[0] || state.data.parameters[0].key;
  paramSel.value = state.param;

  const stationSel = document.getElementById("stationSelect");
  const groups = new Map();
  for (const g of state.data.groups) groups.set(g, []);
  for (const st of state.data.stations) {
    if (!groups.has(st.group)) groups.set(st.group, []);
    groups.get(st.group).push(st);
  }
  let html = `<option value="__all__">Todas las estaciones</option>`;
  for (const [g, list] of groups) {
    if (!list.length) continue;
    html += `<optgroup label="${esc(g)}">`;
    for (const st of list) {
      const n = st.n_points ? ` · ${fmtInt(st.n_points)} med.` : "";
      const coords = st.lat == null ? " · sin coords." : "";
      html += `<option value="${esc(st.id)}">${esc(st.name)}${n}${coords}</option>`;
    }
    html += `</optgroup>`;
  }
  stationSel.innerHTML = html;
  if (state.station !== "__all__" && !state.stationsById[state.station]) state.station = "__all__";
  stationSel.value = state.station;

  document.querySelectorAll(".range-btns button").forEach((b) => {
    b.classList.toggle("active", b.dataset.range === state.range);
  });
}

function renderKpis() {
  const c = state.data.coverage;
  const params = state.data.parameters;
  const byParam = state.data.exceedances.by_param || [];
  document.getElementById("kpiStations").textContent = fmtInt(c.stations);
  document.getElementById("kpiStationsSub").textContent =
    `${fmtInt(c.stations_on_map)} en mapa · ${fmtInt(c.stations - c.stations_on_map)} sin coordenadas`;
  document.getElementById("kpiParams").textContent = fmtInt(c.parameters);
  document.getElementById("kpiParamsSub").textContent =
    `${(state.data.key_params || []).length} destacados · ${params.length} disponibles`;
  document.getElementById("kpiPoints").textContent = fmtInt(c.total_points);
  document.getElementById("kpiPointsSub").textContent =
    `${fmtInt(c.lab_points)} laboratorio · ${fmtInt(c.sensor_points)} sensores`;
  document.getElementById("kpiExceed").textContent = fmtInt(c.exceedances_total);
  const worst = byParam[0];
  document.getElementById("kpiExceedSub").textContent = worst
    ? `máx. ${fmtVal(worst.max_times_limit)}× ${worst.parameter}`
    : "sin superaciones";
  document.getElementById("kpiCoverage").textContent =
    `${String(c.start || "").slice(0, 4)}–${String(c.end || "").slice(0, 4)}`;
  document.getElementById("kpiCoverageSub").textContent =
    `${c.start || "—"} → ${c.end || "—"}`;

  const g = String(state.data.generated_utc || "");
  document.getElementById("syncInfo").innerHTML =
    `Actualizado ${esc(g.slice(0, 10))}<br>datos hasta ${esc(c.end || "—")} · ${fmtInt(c.total_points)} mediciones`;
}

/* ---------- gráfico ---------- */
const limitLinesPlugin = {
  id: "mapochoLimitLines",
  afterDraw(chart) {
    const lines = chart.options.plugins.mapochoLimitLines || [];
    if (!lines.length) return;
    const y = chart.scales.y;
    const x = chart.scales.x;
    const ctx = chart.ctx;
    if (!y || !x) return;
    ctx.save();
    for (const line of lines) {
      const py = y.getPixelForValue(line.value);
      if (!Number.isFinite(py)) continue;
      ctx.beginPath();
      ctx.strokeStyle = line.color || "#dc2626";
      ctx.setLineDash([5, 4]);
      ctx.lineWidth = 1.2;
      ctx.moveTo(x.left, py);
      ctx.lineTo(x.right, py);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = line.color || "#dc2626";
      ctx.font = "600 10px Inter, system-ui, sans-serif";
      ctx.textAlign = "right";
      ctx.fillText(line.label, x.right - 4, Math.max(y.top + 10, py - 4));
    }
    ctx.restore();
  },
};

function fmtTickDate(ms, range) {
  const d = new Date(Number(ms));
  if (Number.isNaN(d.getTime())) return "";
  const dd = String(d.getDate()).padStart(2, "0");
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const yy = String(d.getFullYear()).slice(2);
  if (range === "1M" || range === "3M") return `${dd}-${mm}`;
  if (range === "1A") return `${mm}-${yy}`;
  return `${yy}-${mm}`;
}

function renderChart() {
  const canvas = document.getElementById("seriesChart");
  const empty = document.getElementById("emptyChart");
  const statsEl = document.getElementById("seriesStats");
  const noteEl = document.getElementById("limitNote");
  if (state.chart) { state.chart.destroy(); state.chart = null; }

  const series = filteredSeries({ chart: true });
  const param = state.paramsByKey[state.param] || { label: state.param, unit: "" };
  const lim = limitForStation(state.param, state.station);
  const unit = param.unit || (series[0] && series[0].unit) || "";

  if (!series.length) {
    empty.style.display = "grid";
    statsEl.innerHTML = "";
    noteEl.innerHTML = `<b>${esc(param.label)}</b>: no hay mediciones para esta combinación de estación, fuente y rango. Prueba con «Todo» o cambia de estación.`;
    return;
  }
  empty.style.display = "none";

  const isAll = state.station === "__all__";
  const datasets = series.map((s, idx) => {
    const st = state.stationsById[s.station_id] || { name: s.station_id };
    const color = isAll ? PALETTE[idx % PALETTE.length]
      : (SOURCE_COLORS[s.source] || PALETTE[idx % PALETTE.length]);
    const label = isAll
      ? `${st.name} · ${SOURCE_SHORT[s.source] || s.source}`
      : `${SOURCE_SHORT[s.source] || s.source}${s.unit && s.unit !== unit ? ` (${s.unit})` : ""}`;
    const data = s.points.map((p) => ({
      x: tsToMs(p[0]), y: Number(p[1]), censored: !!p[2], ts: p[0],
    })).filter((p) => Number.isFinite(p.x) && Number.isFinite(p.y));
    return {
      label,
      data,
      borderColor: color,
      backgroundColor: color,
      borderWidth: 1.8,
      pointRadius: data.length > 220 ? 0 : 2,
      pointHoverRadius: 4,
      tension: 0,
      spanGaps: true,
      parsing: false,
    };
  }).filter((d) => d.data.length);

  if (!datasets.length) {
    empty.style.display = "grid";
    statsEl.innerHTML = "";
    noteEl.innerHTML = `<b>${esc(param.label)}</b>: los puntos no tienen valores numéricos válidos en este rango.`;
    return;
  }

  const lines = [];
  if (lim && lim.max != null) lines.push({ value: lim.max, label: `Máx. ${fmtVal(lim.max)} ${unit}`, color: "#dc2626" });
  if (lim && lim.min != null) lines.push({ value: lim.min, label: `Mín. ${fmtVal(lim.min)} ${unit}`, color: "#dc2626" });

  state.chart = new Chart(canvas, {
    type: "line",
    data: { datasets },
    plugins: [limitLinesPlugin],
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: { mode: "nearest", intersect: false },
      plugins: {
        legend: {
          display: isAll || datasets.length > 1,
          labels: { boxWidth: 10, boxHeight: 10, font: { size: 10 }, usePointStyle: true },
        },
        mapochoLimitLines: { lines },
        tooltip: {
          callbacks: {
            title: (items) => items.length ? fmtTs(items[0].raw.ts) : "",
            label: (item) => {
              const base = `${item.dataset.label}: ${fmtVal(item.raw.y)} ${unit}`;
              return item.raw.censored ? `${base} (límite de reporte)` : base;
            },
          },
        },
      },
      scales: {
        x: {
          type: "linear",
          grid: { display: false },
          ticks: {
            maxTicksLimit: 6,
            font: { size: 10 },
            callback: (v) => fmtTickDate(v, state.range),
          },
        },
        y: {
          grid: { color: "#eef2f7" },
          ticks: { font: { size: 10 }, callback: (v) => fmtVal(v) },
          title: { display: !!unit, text: unit, font: { size: 10 } },
        },
      },
    },
  });

  // estadísticas de la selección
  let allPts = [];
  let nExc = 0;
  let latest = null;
  for (const s of series) {
    const stLim = limitForStation(state.param, s.station_id);
    for (const p of s.points) {
      const v = Number(p[1]);
      if (!Number.isFinite(v)) continue;
      allPts.push({ ts: p[0], v, censored: !!p[2] });
      if (latest == null || String(p[0]) > String(latest.ts)) latest = { ts: p[0], v, unit: s.unit || unit };
      if (!p[2] && pointExceeds(v, stLim)) nExc += 1;
    }
  }
  const vals = allPts.map((p) => p.v).sort((a, b) => a - b);
  const med = vals.length ? (vals.length % 2
    ? vals[(vals.length - 1) / 2]
    : (vals[vals.length / 2 - 1] + vals[vals.length / 2]) / 2) : null;
  const vmax = vals.length ? vals[vals.length - 1] : null;
  const vmin = vals.length ? vals[0] : null;
  statsEl.innerHTML =
    `<div class="s"><div class="l">Puntos</div><div class="v">${fmtInt(allPts.length)}</div></div>` +
    `<div class="s"><div class="l">Mediana</div><div class="v">${fmtVal(med)}</div></div>` +
    `<div class="s"><div class="l">Máximo</div><div class="v">${fmtVal(vmax)}</div></div>` +
    `<div class="s"><div class="l">Superan límite</div><div class="v ${nExc ? "alert" : ""}">${fmtInt(nExc)}</div></div>`;

  const st = isAll ? null : state.stationsById[state.station];
  const stTxt = isAll ? "Todas las estaciones" : (st ? st.name : state.station);
  let limTxt = "";
  if (lim) {
    const parts = [];
    if (lim.min != null) parts.push(`mín. ${fmtVal(lim.min)}`);
    if (lim.max != null) parts.push(`máx. ${fmtVal(lim.max)}`);
    limTxt = ` Límite aplicable (${esc(lim.norm || "normativa")}): <b>${parts.join(" / ")} ${esc(unit)}</b>.`;
  } else {
    limTxt = " Sin límite normativo asociado en standards.json; la serie se muestra solo como contexto.";
  }
  noteEl.innerHTML =
    `<b>${esc(param.label)}</b> · ${esc(stTxt)} · rango ${esc(state.range)} · ` +
    `${allPts.length ? `mín. ${fmtVal(vmin)} / máx. ${fmtVal(vmax)} ${esc(unit)}` : "sin valores"}` +
    (latest ? ` · última ${esc(fmtTs(latest.ts))}: <b>${fmtVal(latest.v)} ${esc(latest.unit || unit)}</b>` : "") +
    `.${limTxt} Los triángulos o puntos marcados como «límite de reporte» corresponden a valores censurados (bajo_ld=1).`;
}

/* ---------- pestañas ---------- */
function renderTab() {
  const body = document.getElementById("tabBody");
  if (!body) return;
  if (state.tab === "latest") return renderLatest(body);
  if (state.tab === "exceed") return renderExceed(body);
  if (state.tab === "stations") return renderStations(body);
  return renderMethod(body);
}

function renderLatest(body) {
  const series = filteredSeries({ chart: false });
  if (!series.length) {
    body.innerHTML = `<p>No hay mediciones para el filtro actual (<b>${esc((state.paramsByKey[state.param] || {}).label || state.param)}</b>). Cambia de parámetro, estación, fuente o rango.</p>`;
    return;
  }
  const rows = [];
  for (const s of series) {
    const st = state.stationsById[s.station_id] || { name: s.station_id };
    const lim = limitForStation(state.param, s.station_id);
    for (const p of s.points) {
      const v = Number(p[1]);
      if (!Number.isFinite(v)) continue;
      const censored = !!p[2];
      const exc = censored ? null : pointExceeds(v, lim);
      rows.push({
        ts: p[0], station: st.name, group: st.group, value: v,
        unit: s.unit || "", source: s.source, censored, exc, limit: lim,
      });
    }
  }
  rows.sort((a, b) => String(b.ts).localeCompare(String(a.ts)));
  const shown = rows.slice(0, 150);
  body.innerHTML = `
    <p><b>${fmtInt(rows.length)}</b> mediciones en el filtro actual;
    se muestran las <b>${fmtInt(shown.length)}</b> más recientes.
    ${state.source ? `Fuente: <b>${esc(sourceLabel(state.source))}</b>.` : "Todas las fuentes."}</p>
    <div class="tbl-wrap"><table class="data">
      <thead><tr>
        <th>Fecha</th><th>Estación</th><th>Parámetro</th>
        <th class="num">Valor</th><th>Unidad</th><th>Fuente</th><th>Estado</th>
      </tr></thead>
      <tbody>${shown.map((r) => {
        let status = `<span class="pill ok">normal</span>`;
        if (r.censored) status = `<span class="pill censored">límite de reporte</span>`;
        else if (r.exc) {
          const dir = r.exc.direction === "max" ? ">" : "<";
          status = `<span class="pill alert">${dir} límite ${fmtVal(r.exc.limit)}</span>`;
        }
        return `<tr>
          <td>${esc(fmtTs(r.ts))}</td>
          <td><b>${esc(r.station)}</b><div class="group-tag">${esc(r.group || "")}</div></td>
          <td>${esc((state.paramsByKey[state.param] || {}).label || state.param)}</td>
          <td class="num">${fmtVal(r.value)}</td>
          <td>${esc(r.unit)}</td>
          <td>${sourcePill(r.source)}</td>
          <td>${status}</td>
        </tr>`;
      }).join("")}</tbody>
    </table></div>`;
}

function renderExceed(body) {
  const d = state.data.exceedances;
  const byParam = d.by_param || [];
  const byStation = d.by_station || [];
  const top = d.top || [];
  const byNorm = Object.entries(d.by_norm || {});
  body.innerHTML = `
    <h3>Superaciones registradas en la cuenca del Mapocho</h3>
    <p>El registro contiene <b>${fmtInt(d.total)}</b> superaciones (valores no censurados por sobre o
    bajo el límite más exigente aplicable). Ventana reciente de referencia:
    <b>${esc((d.recent_window || {}).start || "—")} → ${esc((d.recent_window || {}).end || "—")}</b>.
    Distribución por norma: ${byNorm.map(([k, v]) => `<b>${esc(k)}</b> ${fmtInt(v)}`).join(" · ")}.</p>
    <h3>Por parámetro</h3>
    <div class="tbl-wrap"><table class="data">
      <thead><tr>
        <th>Parámetro</th><th class="num">N.º</th><th class="num">Estaciones</th>
        <th class="num">Máx. veces límite</th><th class="num">Peor valor</th>
        <th class="num">Límite</th><th>Peor estación</th><th>Norma</th>
      </tr></thead>
      <tbody>${byParam.slice(0, 30).map((p) => `<tr>
        <td><b>${esc(p.parameter)}</b> <span class="group-tag">${esc(p.unit || "")}</span></td>
        <td class="num">${fmtInt(p.n)}</td>
        <td class="num">${fmtInt(p.n_stations)}</td>
        <td class="num"><span class="pill ${p.max_times_limit >= 10 ? "alert" : "watch"}">${fmtVal(p.max_times_limit)}×</span></td>
        <td class="num">${fmtVal(p.worst_value)}</td>
        <td class="num">${fmtVal(p.worst_limit)}</td>
        <td>${esc(p.worst_station || "—")}</td>
        <td>${esc(p.norm || "—")}</td>
      </tr>`).join("")}</tbody>
    </table></div>
    <h3>Estaciones con mayores superaciones</h3>
    <div class="tbl-wrap"><table class="data">
      <thead><tr>
        <th>Estación</th><th>Grupo</th><th class="num">N.º</th>
        <th class="num">Máx. veces límite</th><th>Peor parámetro</th>
        <th class="num">Valor / límite</th>
      </tr></thead>
      <tbody>${byStation.slice(0, 30).map((s) => `<tr>
        <td>${s.lat != null ? `<a href="#" data-station="${esc(s.station_id)}">${esc(s.station_name)}</a>` : esc(s.station_name)}</td>
        <td class="group-tag">${esc(s.group || "")}</td>
        <td class="num">${fmtInt(s.n)}</td>
        <td class="num"><span class="pill ${s.max_times_limit >= 10 ? "alert" : "watch"}">${fmtVal(s.max_times_limit)}×</span></td>
        <td>${esc(s.worst_param || "—")}</td>
        <td class="num">${fmtVal(s.worst_value)} / ${fmtVal(s.worst_limit)}</td>
      </tr>`).join("")}</tbody>
    </table></div>
    <h3>Top ${fmtInt(top.length)} superaciones por veces sobre el límite</h3>
    <div class="tbl-wrap"><table class="data">
      <thead><tr>
        <th>Fecha</th><th>Estación</th><th>Parámetro</th>
        <th class="num">Valor</th><th class="num">Límite</th>
        <th class="num">Veces</th><th>Norma</th><th>Fuente</th>
      </tr></thead>
      <tbody>${top.map((e) => `<tr>
        <td>${esc(fmtTs(e.timestamp))}</td>
        <td>${esc(e.station_name)}</td>
        <td>${esc(e.parameter)} <span class="group-tag">${esc(e.unit || "")}</span></td>
        <td class="num">${fmtVal(e.value)}</td>
        <td class="num">${fmtVal(e.limit)}</td>
        <td class="num"><span class="pill ${e.times_limit >= 10 ? "alert" : "watch"}">${fmtVal(e.times_limit)}×</span></td>
        <td>${esc(e.norm || "—")}</td>
        <td>${sourcePill(e.source)}</td>
      </tr>`).join("")}</tbody>
    </table></div>`;
  body.querySelectorAll("a[data-station]").forEach((a) => {
    a.addEventListener("click", (ev) => {
      ev.preventDefault();
      selectStation(a.dataset.station, true);
    });
  });
}

function renderStations(body) {
  const stations = state.data.stations;
  body.innerHTML = `
    <p>Las <b>${fmtInt(stations.length)}</b> estaciones del registro curado Mapocho.
    ${fmtInt(state.data.coverage.stations_on_map)} tienen coordenadas y se muestran en el mapa;
    las estaciones SMA sin coordenadas aparecen solo en las tablas y series. Haz clic en una fila para graficarla.</p>
    <div class="tbl-wrap"><table class="data">
      <thead><tr>
        <th>Grupo</th><th>Estación</th><th>Coordenadas</th>
        <th class="num">Parám.</th><th class="num">Mediciones</th>
        <th>Cobertura</th><th class="num">Superac.</th><th>Peor resultado</th><th>Última medición</th>
      </tr></thead>
      <tbody>${stations.map((s) => {
        const coord = s.lat != null && s.lon != null
          ? `${Number(s.lat).toFixed(4)}, ${Number(s.lon).toFixed(4)}` : "sin coordenadas";
        const worst = s.n_exceedances
          ? `${esc(s.worst_param || "—")}: ${fmtVal(s.worst_value)} (límite ${fmtVal(s.worst_limit)})`
          : "—";
        const latest = s.latest
          ? `${esc(s.latest.parameter)} = ${fmtVal(s.latest.value)} ${esc(s.latest.unit || "")}<br><span class="group-tag">${esc(fmtTs(s.latest.ts))} · ${esc(SOURCE_SHORT[s.latest.source] || s.latest.source)}</span>`
          : "—";
        return `<tr class="clickable" data-id="${esc(s.id)}">
          <td><span class="group-tag">${esc(s.group || "")}</span></td>
          <td><b>${esc(s.name)}</b><div class="group-tag">${esc(s.source || "")}${s.area_ds53 ? ` · área DS 53: ${esc(s.area_ds53)}` : ""}</div></td>
          <td>${esc(coord)}</td>
          <td class="num">${fmtInt(s.n_params)}</td>
          <td class="num">${fmtInt(s.n_points)}<div class="group-tag">${fmtInt(s.n_lab)} lab · ${fmtInt(s.n_sensor)} sensor</div></td>
          <td>${esc(s.first || "—")}<br>${esc(s.last || "—")}</td>
          <td class="num">${fmtInt(s.n_exceedances)}${s.max_times_limit ? `<div class="group-tag">máx. ${fmtVal(s.max_times_limit)}×</div>` : ""}</td>
          <td>${worst}</td>
          <td>${latest}</td>
        </tr>`;
      }).join("")}</tbody>
    </table></div>`;
  body.querySelectorAll("tr.clickable").forEach((tr) => {
    tr.addEventListener("click", () => selectStation(tr.dataset.id, true));
  });
}

function renderMethod(body) {
  const d = state.data;
  const c = d.coverage;
  const notes = d.notes || [];
  const keys = (d.key_params || []).map((k) => state.paramsByKey[k]).filter(Boolean);
  body.innerHTML = `
    <h3>Qué muestra este monitor</h3>
    <p>Series de mediciones de calidad de agua en la cuenca del río Mapocho: laboratorio de
    fiscalización SMA 2026, red nacional DGA 2020–2025 y sensores diarios DGA 2020–2026
    (pH, conductividad específica y turbiedad). Cobertura del registro:
    <b>${esc(c.start || "—")} → ${esc(c.end || "—")}</b>, con
    <b>${fmtInt(c.total_points)}</b> mediciones (<b>${fmtInt(c.lab_points)}</b> de laboratorio y
    <b>${fmtInt(c.sensor_points)}</b> de sensores), <b>${fmtInt(c.stations)}</b> estaciones y
    <b>${fmtInt(c.parameters)}</b> parámetros.</p>
    <h3>Parámetros destacados y límites</h3>
    <div class="tbl-wrap"><table class="data">
      <thead><tr><th>Parámetro</th><th>Unidad</th><th class="num">Mediciones</th><th class="num">Estaciones</th><th>Límites disponibles</th></tr></thead>
      <tbody>${keys.map((p) => `<tr>
        <td><b>${esc(p.label)}</b></td><td>${esc(p.unit || "—")}</td>
        <td class="num">${fmtInt(p.n_points)}</td><td class="num">${fmtInt(p.n_stations)}</td>
        <td>${(p.limits || []).map((l) => `${esc(l.norm || "")} ${esc(l.area || "")}: ${l.min != null ? `mín. ${fmtVal(l.min)}` : ""}${l.min != null && l.max != null ? " / " : ""}${l.max != null ? `máx. ${fmtVal(l.max)}` : ""}`).join(" · ") || "sin límite"}</td>
      </tr>`).join("")}</tbody>
    </table></div>
    <h3>Metodología</h3>
    <ul>${notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>
    <h3>Fuentes</h3>
    <ul>${(d.sources || []).map((s) => `<li>${esc(s)}</li>`).join("")}</ul>
    <h3>Reproducir</h3>
    <p>
      <code>python mapocho/scripts/build_mapocho.py</code><br>
      Luego <code>python -m http.server 8000</code> y abrir
      <code>http://localhost:8000/mapocho/</code>.
    </p>
    <p>Datos crudos y pipeline heredados del monitor de agua:
      <code>water_monitor/data/history/water_quality_history.json</code>,
      <code>water_monitor/data/standards.json</code> y
      <code>water_monitor/data/geo/santiago_rivers.geojson</code>.</p>`;
}

/* ---------- interacción ---------- */
function selectStation(id, center) {
  if (id === "__all__") {
    state.station = "__all__";
    document.getElementById("stationSelect").value = "__all__";
  } else {
    const st = state.stationsById[id];
    if (!st) return;
    state.station = id;
    document.getElementById("stationSelect").value = id;
    if (center && st.lat != null && st.lon != null && state.map) {
      state.map.setView([st.lat, st.lon], Math.max(state.map.getZoom(), 11));
    }
    // si la estación no tiene el parámetro actual, elegir uno con datos
    if (state.param && !state.data.series.some((s) => s.station_id === id && s.param_key === state.param)) {
      const candidates = state.data.series.filter((s) => s.station_id === id);
      if (candidates.length) {
        const preferred = candidates.find((s) => s.param_key === (st.worst_param || "").toLowerCase());
        // preferir un parámetro destacado con datos en la estación
        const keySet = new Set(state.data.key_params || []);
        const pick = candidates.slice().sort((a, b) => {
          const ka = keySet.has(a.param_key) ? 0 : 1;
          const kb = keySet.has(b.param_key) ? 0 : 1;
          return ka - kb || (b.points || []).length - (a.points || []).length;
        })[0];
        state.param = (preferred || pick).param_key;
        document.getElementById("paramSelect").value = state.param;
      }
    }
  }
  highlightMarker();
  renderChart();
  renderTab();
}

function downloadCsv() {
  const series = filteredSeries({ chart: false });
  const param = state.paramsByKey[state.param] || { label: state.param };
  const lines = [["estacion", "parametro", "unidad", "fuente", "fecha", "valor", "censurado"]];
  for (const s of series) {
    const st = state.stationsById[s.station_id] || { name: s.station_id };
    for (const p of s.points) {
      lines.push([
        st.name, param.label, s.unit || "", sourceLabel(s.source),
        p[0], p[1], p[2] ? "1" : "0",
      ]);
    }
  }
  const csv = "\uFEFF" + lines.map((row) =>
    row.map((v) => `"${String(v ?? "").replace(/"/g, '""')}"`).join(",")
  ).join("\r\n");
  const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `mapocho_${state.param.replace(/\s+/g, "_")}_${state.station.replace(/\s+/g, "_")}_${state.range}.csv`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

function bindEvents() {
  document.getElementById("paramSelect").addEventListener("change", (e) => {
    state.param = e.target.value;
    renderChart();
    renderTab();
  });
  document.getElementById("stationSelect").addEventListener("change", (e) => {
    state.station = e.target.value;
    highlightMarker();
    renderChart();
    renderTab();
  });
  document.getElementById("sourceSelect").addEventListener("change", (e) => {
    state.source = e.target.value;
    renderChart();
    renderTab();
  });
  document.querySelectorAll(".range-btns button").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.range = btn.dataset.range;
      document.querySelectorAll(".range-btns button").forEach((b) =>
        b.classList.toggle("active", b === btn));
      renderChart();
      renderTab();
    });
  });
  document.getElementById("btnCsv").addEventListener("click", downloadCsv);
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.tab = btn.dataset.tab;
      document.querySelectorAll(".tab").forEach((b) =>
        b.classList.toggle("active", b === btn));
      renderTab();
    });
  });
  document.getElementById("chkRivers").addEventListener("change", (e) => {
    if (!state.layers.rivers) return;
    if (e.target.checked) state.layers.rivers.addTo(state.map);
    else state.map.removeLayer(state.layers.rivers);
  });
  document.getElementById("chkStations").addEventListener("change", (e) => {
    if (!state.layers.stations) return;
    if (e.target.checked) state.layers.stations.addTo(state.map);
    else state.map.removeLayer(state.layers.stations);
  });
}

async function init() {
  try {
    const [data, rivers] = await Promise.all([
      loadJSON("data/mapocho.json"),
      loadJSON("data/rivers_mapocho.geojson"),
    ]);
    state.data = data;
    state.rivers = rivers;
    for (const p of data.parameters) state.paramsByKey[p.key] = p;
    for (const st of data.stations) state.stationsById[st.id] = st;
    // estación por defecto: la de mejor serie para el parámetro destacado
    if (!state.stationsById[state.station]) {
      state.station = data.stations.find((s) => s.lat != null)?.id || "__all__";
    }
    renderKpis();
    populateControls();
    initMap();
    bindEvents();
    renderChart();
    renderTab();
  } catch (err) {
    console.error(err);
    const e = document.getElementById("err");
    e.style.display = "block";
    e.textContent = `No se pudieron cargar los datos del monitor Mapocho (${err.message}). ` +
      "Sirve el repositorio con python -m http.server 8000 y abre /mapocho/.";
    document.getElementById("syncInfo").textContent = "error cargando datos";
    document.getElementById("tabBody").textContent =
      "No se pudieron cargar los datos. Revisa que mapocho/data/mapocho.json exista y que estés sirviendo el repositorio por HTTP.";
  }
}

init();
