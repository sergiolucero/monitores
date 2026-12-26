(function () {
  "use strict";

  const STATUS_COLORS = {
    alert: "#dc2626", watch: "#d97706", ok: "#16a34a",
    stale: "#64748b", nodata: "#cbd5e1"
  };
  const STATUS_LABEL = {
    alert: "Alerta", watch: "Vigilancia", ok: "OK", stale: "Desactualizado",
    nodata: "Solo catálogo"
  };
  const KIND_LABEL = {
    regulatory: "normativa", anomaly: "anomalía", hydrometric_alert: "alerta hidrométrica"
  };
  const SOURCE_LABEL = {
    live_dga: "sensor DGA en vivo",
    live_dga_hidrometrica: "DGA hidrométrica en vivo",
    gemstat_validated: "laboratorio validado",
    "DGA/SMA": "DGA/SMA"
  };
  const TYPE_LABEL = {
    river: "río", stream: "estero", lake: "lago/embalse",
    groundwater: "agua subterránea", canal: "canal",
    "río": "río", "estero": "estero", "lago/embalse": "lago/embalse",
    "agua subterránea": "agua subterránea", "canal": "canal"
  };
  function sourceLabel(s) { return SOURCE_LABEL[s] || s || ""; }
  function typeLabel(t) { return TYPE_LABEL[t] || t || ""; }
  const SERIES_COLORS = ["#0b6bcb", "#0f766e", "#7c3aed", "#be123c", "#b45309"];

  const state = {
    registry: null,
    cities: {},
    currentCity: null,
    cityDocs: {},
    geo: null,
    baseline: null,
    standards: null,
    alertsGlobal: null,
    recentExceedances: null,
    map: null,
    layer: null,
    markers: new Map(),
    activeTab: "alerts",
    chart: null
  };

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  function fmtNum(v, digits = 2) {
    if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
    const n = Number(v);
    if (Math.abs(n) >= 1000) return n.toLocaleString(undefined, { maximumFractionDigits: 1 });
    if (Math.abs(n) >= 100) return n.toFixed(Math.min(1, digits));
    return n.toFixed(digits);
  }
  function fmtTs(ts) {
    if (!ts) return "—";
    return String(ts).replace("T", " ").slice(0, 16);
  }
  function fmtChile(ts) {
    if (!ts) return "—";
    const d = new Date(ts);
    if (Number.isNaN(d.getTime())) return String(ts);
    const parts = {};
    new Intl.DateTimeFormat("es-CL", {
      timeZone: "America/Santiago", day: "2-digit", month: "2-digit",
      year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23"
    }).formatToParts(d).forEach((p) => { parts[p.type] = p.value; });
    return `${parts.day}-${parts.month}-${parts.year} ${parts.hour}:${parts.minute}`;
  }
  function statusClass(s) { return STATUS_COLORS[s] ? s : "nodata"; }
  function pillHtml(status, text) {
    return `<span class="pill ${statusClass(status)}">${esc(text || STATUS_LABEL[status] || status)}</span>`;
  }

  async function loadJSON(path) {
    const r = await fetch(path, { cache: "no-store" });
    if (!r.ok) throw new Error(path + " → HTTP " + r.status);
    return r.json();
  }

  function showBanner(msg) {
    const b = $("banner");
    b.textContent = msg;
    b.style.display = msg ? "block" : "none";
  }

  async function init() {
    try {
      const [registry, geo, baseline, standards, alertsGlobal, recent] = await Promise.all([
        loadJSON("data/cities.json"),
        loadJSON("data/stations_geo.json"),
        loadJSON("data/history/baseline_stats.json").catch(() => ({ parameters: {}, by_station: {} })),
        loadJSON("data/standards.json").catch(() => ({ limits: [] })),
        loadJSON("data/alerts.json").catch(() => ({ cities: {} })),
        loadJSON("data/history/recent_exceedances.json").catch(() => ({ items: [] }))
      ]);
      state.registry = registry;
      state.geo = geo;
      state.baseline = baseline;
      state.standards = standards;
      state.alertsGlobal = alertsGlobal;
      state.recentExceedances = recent;

      registry.cities.forEach((c) => { state.cities[c.id] = c; });
      const sel = $("citySelect");
      sel.innerHTML = registry.cities.map((c) =>
        `<option value="${esc(c.id)}">${esc(c.name)} — ${esc(c.region)}</option>`).join("");
      sel.value = registry.default || registry.cities[0].id;
      sel.addEventListener("change", () => selectCity(sel.value));

      initMap();
      bindTabs();
      await selectCity(sel.value);
    } catch (err) {
      showBanner(
        "No se pudieron cargar los archivos de datos estáticos (" + err.message + "). " +
        "Si abriste index.html vía file://, sirve la carpeta con " +
        "python -m http.server 8000 → http://localhost:8000/"
      );
      $("syncInfo").textContent = "error al cargar datos";
    }
  }

  function initMap() {
    state.map = L.map("map", { zoomControl: true, scrollWheelZoom: true, minZoom: 4 });
    L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}", {
      attribution: "Tiles &copy; Esri &mdash; Esri, HERE, Garmin, &copy; OpenStreetMap contributors",
      maxZoom: 16
    }).addTo(state.map);
    L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}", {
      attribution: "", maxZoom: 16
    }).addTo(state.map);
    state.layer = L.layerGroup().addTo(state.map);
  }

  async function selectCity(cityId) {
    const city = state.cities[cityId];
    if (!city) return;
    state.currentCity = city;
    if (!state.cityDocs[cityId]) {
      state.cityDocs[cityId] = await loadJSON(`data/latest/${cityId}.json`);
    }
    const doc = state.cityDocs[cityId];
    updateKPIs(city, doc);
    updateCityNote(city, doc);
    drawStations(city, doc);
    renderTab();
    renderEventLog();
    $("stationSearch").value = "";
    $("statusFilter").value = "";
  }

  function updateKPIs(city, doc) {
    const k = doc.kpis || {};
    const status = k.basin_status || "nodata";
    $("kpiStatus").innerHTML = pillHtml(status);
    $("kpiStatusSub").textContent = `${k.stations_total || 0} estaciones en ${city.name}`;
    $("kpiAlerts").textContent = k.active_alerts ?? 0;
    $("kpiAlerts").style.color = (k.active_alerts ?? 0) > 0 ? "var(--alert)" : "var(--ink)";
    $("kpiAlertsSub").textContent = `${k.total_flags ?? 0} marcas dentro de la ventana de vigencia`;
    $("kpiWatch").textContent = k.active_watch ?? 0;
    $("kpiWatch").style.color = (k.active_watch ?? 0) > 0 ? "var(--watch)" : "var(--ink)";
    $("kpiWatchSub").textContent = "anomalías de línea base y cercanas al límite";
    $("kpiStations").textContent = k.stations_live ?? 0;
    $("kpiStationsSub").textContent =
      `${k.stations_lab ?? 0} laboratorio validado · ${k.stations_total ?? 0} en total`;
    $("kpiLatest").textContent = fmtTs(k.last_reading_ts || doc.generated_utc);
    $("kpiLatestSub").textContent = "lectura más reciente de la instantánea estática";
    $("syncInfo").innerHTML =
      `Última actualización de datos: ${esc(fmtChile(doc.generated_utc))} (hora de Chile)<br>` +
      `Ciudad: ${esc(city.name)}`;
  }

  function updateCityNote(city, doc) {
    const k = doc.kpis || {};
    const chips = (city.focus || []).map((p) => `<span class="chip">${esc(p)}</span>`).join("");
    $("cityNote").innerHTML =
      `<b>${esc(city.name)}</b> · ${esc(city.headline || city.basins.join(" / "))}` +
      `<div class="chips">${chips}</div>` +
      `<div style="margin-top:6px;color:#64748b">Hora de referencia: ${esc(fmtTs(k.reference_ts))} ` +
      `· inicio de ventana activa: ${esc(fmtTs(k.active_window_start))}</div>`;
    $("mapTitle").textContent = `${city.name} — ${city.basins.join(" / ")}`;
    $("mapSub").textContent =
      `${k.stations_live ?? 0} en vivo · ${k.stations_lab ?? 0} validadas · ${k.stations_total ?? 0} estaciones`;
  }

  function drawStations(city, doc) {
    state.layer.clearLayers();
    state.markers.clear();
    const stations = doc.stations || [];
    stations.forEach((st) => {
      if (st.lat == null || st.lon == null) return;
      const status = st.status || "nodata";
      const color = STATUS_COLORS[status] || STATUS_COLORS.nodata;
      const marker = L.circleMarker([st.lat, st.lon], {
        radius: status === "alert" ? 8 : status === "watch" ? 7 : 6,
        color: "#ffffff", weight: 1.5, fillColor: color,
        fillOpacity: status === "nodata" ? 0.75 : 0.92
      });
      marker.bindTooltip(
        `<b>${esc(st.name)}</b><br>` +
        `${esc(STATUS_LABEL[status] || status)} · ${esc(sourceLabel(st.source))}<br>` +
        (st.latest_ts ? `Última: ${esc(fmtTs(st.latest_ts))}` : "Sin lectura en vivo"),
        { direction: "top", offset: [0, -6] }
      );
      marker.on("click", () => openStation(st, doc));
      marker.addTo(state.layer);
      state.markers.set(String(st.id), { marker, station: st });
    });
    const bbox = city.bbox;
    if (bbox) {
      state.map.fitBounds([[bbox[0], bbox[1]], [bbox[2], bbox[3]]], { padding: [16, 16] });
    } else if (city.center) {
      state.map.setView(city.center, city.zoom || 9);
    }
  }

  function bindTabs() {
    document.querySelectorAll(".tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.activeTab = btn.dataset.tab;
        $("stationFilters").style.display = state.activeTab === "stations" ? "flex" : "none";
        renderTab();
      });
    });
    $("stationSearch").addEventListener("input", renderStationsTab);
    $("statusFilter").addEventListener("change", renderStationsTab);
    $("modalClose").addEventListener("click", closeModal);
    $("stationModal").addEventListener("click", (e) => {
      if (e.target.id === "stationModal") closeModal();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeModal();
    });
  }

  function renderTab() {
    const doc = state.cityDocs[state.currentCity.id];
    const body = $("tabBody");
    if (state.activeTab === "alerts") {
      renderAlertsTab(doc, body);
    } else if (state.activeTab === "stations") {
      renderStationsTab();
    } else {
      renderEventLog();
    }
  }

  function renderAlertsTab(doc, body) {
    const alerts = doc.alerts || [];
    if (!alerts.length) {
      body.innerHTML = `<div class="empty">Sin marcas frescas de umbral o línea base en la ventana de datos actual de esta ciudad.</div>`;
      return;
    }
    body.innerHTML = alerts.map((a) => {
      const sev = a.severity === "watch" ? "watch" : "alert";
      const badge = a.times_limit ? `<span class="badge">×${fmtNum(a.times_limit, 1)}</span>` : "";
      return `<div class="item" data-station="${esc(a.station_id)}">
        <i class="dot ${sev}"></i>
        <div class="main">
          <div class="t1">${esc(a.station_name)}</div>
          <div class="t2">${esc(a.parameter)} = <b>${esc(fmtNum(a.value, 3))} ${esc(a.unit || "")}</b>
            · ${esc(a.norm || KIND_LABEL[a.kind] || a.kind)}${a.limit != null ? " límite " + esc(fmtNum(a.limit, 3)) : ""}</div>
          <div class="t3">${esc(KIND_LABEL[a.kind] || a.kind)} · ${esc(fmtTs(a.timestamp))}${a.stale ? " · fuera de vigencia" : ""}</div>
        </div>
        ${badge}
      </div>`;
    }).join("");
    body.querySelectorAll(".item").forEach((el) => {
      el.addEventListener("click", () => focusStation(el.dataset.station));
    });
  }

  function renderStationsTab() {
    const doc = state.cityDocs[state.currentCity.id];
    const body = $("tabBody");
    const q = ($("stationSearch").value || "").toLowerCase();
    const sf = $("statusFilter").value;
    const stations = (doc.stations || []).filter((st) => {
      if (sf && (st.status || "nodata") !== sf) return false;
      if (q && !(String(st.name) + " " + String(st.id)).toLowerCase().includes(q)) return false;
      return true;
    }).sort((a, b) => {
      const rank = { alert: 0, watch: 1, ok: 2, stale: 3, nodata: 4 };
      const d = (rank[a.status] ?? 5) - (rank[b.status] ?? 5);
      return d !== 0 ? d : String(a.name).localeCompare(String(b.name));
    });
    if (!stations.length) {
      body.innerHTML = `<div class="empty">Ninguna estación coincide con el filtro.</div>`;
      return;
    }
    body.innerHTML = stations.slice(0, 400).map((st) => {
      const status = st.status || "nodata";
      const readingBits = (st.readings || []).slice(0, 2).map((r) =>
        `${esc(r.parameter)} ${esc(fmtNum(r.value, 2))} ${esc(r.unit || "")}`).join(" · ");
      return `<div class="item" data-station="${esc(st.id)}">
        <i class="dot ${statusClass(status)}"></i>
        <div class="main">
          <div class="t1">${esc(st.name)}</div>
          <div class="t2">${esc(STATUS_LABEL[status] || status)} · ${esc(sourceLabel(st.source))}${st.basin ? " · " + esc(st.basin) : ""}</div>
          <div class="t3">${readingBits || (st.latest_ts ? "Última: " + esc(fmtTs(st.latest_ts)) : "Registro de catálogo de estaciones")}</div>
        </div>
      </div>`;
    }).join("");
    body.querySelectorAll(".item").forEach((el) => {
      el.addEventListener("click", () => focusStation(el.dataset.station));
    });
  }

  function renderEventLog() {
    if (state.activeTab !== "log") return;
    const body = $("tabBody");
    const items = (state.recentExceedances && state.recentExceedances.items) || [];
    if (!items.length) {
      body.innerHTML = `<div class="empty">No hay registro reciente de superaciones de fiscalización.</div>`;
      return;
    }
    const win = state.recentExceedances;
    body.innerHTML = `<div class="empty" style="padding:6px 8px 10px;text-align:left">
        Superaciones registradas SMA / DGA ${esc(win.window_start)} → ${esc(win.window_end)}
      </div>` + items.slice(0, 120).map((it) => {
      return `<div class="item" data-station="${esc(it.station)}">
        <i class="dot alert"></i>
        <div class="main">
          <div class="t1">${esc(it.station)}</div>
          <div class="t2">${esc(it.parameter)} = <b>${esc(fmtNum(it.value, 3))} ${esc(it.unit || "")}</b>
            · ${esc(it.norm || "")} límite ${esc(fmtNum(it.limit, 3))}</div>
          <div class="t3">${esc(it.ts)}${it.flag ? " · " + esc(it.flag) : ""}</div>
        </div>
        <span class="badge">×${fmtNum(it.times_limit, 1)}</span>
      </div>`;
    }).join("");
    body.querySelectorAll(".item").forEach((el) => {
      el.addEventListener("click", () => {
        const doc = state.cityDocs[state.currentCity.id];
        const target = (doc.stations || []).find((s) =>
          s.id === el.dataset.station || s.name === el.dataset.station);
        if (target) openStation(target, doc);
      });
    });
  }

  function focusStation(stationId) {
    const doc = state.cityDocs[state.currentCity.id];
    const st = (doc.stations || []).find((s) => String(s.id) === String(stationId));
    if (!st) return;
    const m = state.markers.get(String(st.id));
    if (m) {
      state.map.setView([st.lat, st.lon], Math.max(state.map.getZoom(), 12), { animate: true });
      m.marker.openTooltip();
    }
    openStation(st, doc);
  }

  function closeModal() {
    $("stationModal").classList.remove("open");
    if (state.chart) { state.chart.destroy(); state.chart = null; }
  }

  function baselineFor(station, key) {
    if (!state.baseline) return null;
    const byStation = (state.baseline.by_station || {})[String(station.id)] || {};
    if (byStation[key]) return byStation[key];
    const p = (state.baseline.parameters || {})[key];
    return p && p.dga ? p.dga : null;
  }

  function limitsFor(station, key) {
    const limits = (state.standards && state.standards.limits) || [];
    return limits.filter((l) => l.key === key &&
      (l.norm.startsWith("NCh") ||
       (l.norm.startsWith("DS 53") && station.ds53_area && l.area === station.ds53_area)));
  }

  function openStation(st, doc) {
    const status = st.status || "nodata";
    $("modalTitle").textContent = st.name;
    const has = st.has || {};
    const flags = [
      sourceLabel(st.source), typeLabel(st.type),
      st.basin ? st.basin : "", st.subbasin ? st.subbasin : "",
      st.ds53_area ? "zona DS53 " + st.ds53_area : "",
      has.lab ? "laboratorio" : "", has.sensor ? "sensor" : "", has.flow ? "caudal" : ""
    ].filter(Boolean);
    $("modalMeta").innerHTML =
      `${pillHtml(status)} <span class="tag">${esc(String(st.id))}</span><br>` +
      `${esc(flags.join(" · "))}<br>` +
      `Última lectura: ${esc(fmtTs(st.latest_ts))}` +
      (st.parameters_raw ? `<br>${esc(String(st.parameters_raw).replace(/\n/g, " ").slice(0, 220))}` : "");

    const readings = st.readings || [];
    const seriesKeys = Object.keys(st.series || {});
    const paramKeys = [];
    const addKey = (k) => { if (k && !paramKeys.includes(k)) paramKeys.push(k); };
    seriesKeys.forEach(addKey);
    readings.forEach((r) => addKey(r.parameter_key));
    const chartKey = paramKeys[0] || "";

    const readingsHtml = readings.length ? `
      <table class="readings">
        <thead><tr><th>Parámetro</th><th>Valor</th><th>Fuente</th><th>Fecha y hora</th><th></th></tr></thead>
        <tbody>${readings.map((r) => {
          const stt = r.status || "ok";
          const stale = r.stale ? " stale" : "";
          return `<tr>
            <td>${esc(r.parameter)}</td>
            <td><b>${esc(fmtNum(r.value, 4))}</b> ${esc(r.unit || "")}${r.censored ? ' <span class="tag">LD</span>' : ""}</td>
            <td><span class="tag">${esc(sourceLabel(r.source))}</span>${r.historical ? ' <span class="tag stale">hist</span>' : ""}</td>
            <td>${esc(fmtTs(r.timestamp))}</td>
            <td><span class="tag ${statusClass(stt)}${stale}">${esc(STATUS_LABEL[stt] || stt)}</span></td>
          </tr>`;
        }).join("")}</tbody>
      </table>` : `<div class="empty">Sin lecturas para esta estación en el nivel de datos actual.</div>`;

    const alertsHtml = (st.alerts || []).length ? (st.alerts || []).map((a) => `
      <div class="a ${a.severity === "watch" ? "watch" : ""}${a.stale ? " stale" : ""}">
        <b>${esc(a.severity === "watch" ? "Vigilancia" : "Alerta")}</b> · ${esc(a.message || "")}
        ${a.times_limit ? `<b> ×${fmtNum(a.times_limit, 1)}</b>` : ""}
        <div style="opacity:.75">${esc(a.norm || "")}${a.stale ? " · fuera de la ventana de vigencia" : ""}</div>
      </div>`).join("") : `<div class="empty" style="padding:6px">Sin marcas de umbral ni de línea base.</div>`;

    const paramOptions = paramKeys.map((k) => {
      const label = (st.series[k] && st.series[k].label) ||
        (readings.find((r) => r.parameter_key === k) || {}).parameter || k;
      return `<option value="${esc(k)}"${k === chartKey ? " selected" : ""}>${esc(label)}</option>`;
    }).join("");

    $("modalBody").innerHTML = `
      <div class="detail-grid">
        <div class="card">
          <h3>Tendencia vs banda histórica
            <select id="paramSelect" aria-label="Elegir parámetro">${paramOptions}</select>
          </h3>
          <div class="chart-wrap"><canvas id="stationChart"></canvas></div>
          <div id="chartNote" style="font-size:11px;color:#64748b;margin-top:6px"></div>
        </div>
        <div class="card">
          <h3>Marcas</h3>
          <div class="alert-box">${alertsHtml}</div>
        </div>
      </div>
      <div class="card">
        <h3>Últimas lecturas (${readings.length})</h3>
        ${readingsHtml}
      </div>`;

    $("stationModal").classList.add("open");
    const draw = () => drawChart(st, readings, chartKey, $("paramSelect").value);
    $("paramSelect").addEventListener("change", () => drawChart(st, readings, chartKey, $("paramSelect").value));
    draw();
  }

  const bandPlugin = {
    id: "baselineBand",
    beforeDatasetsDraw(chart, args, opts) {
      const cfg = chart.options.plugins.baselineBand || {};
      if (!cfg.band) return;
      const { ctx, chartArea, scales } = chart;
      const y = scales.y;
      const band = cfg.band;
      const toY = (v) => y.getPixelForValue(v);
      ctx.save();
      const drawBand = (lo, hi, fill) => {
        if (lo == null || hi == null) return;
        const y1 = Math.max(chartArea.top, Math.min(chartArea.bottom, toY(hi)));
        const y2 = Math.max(chartArea.top, Math.min(chartArea.bottom, toY(lo)));
        ctx.fillStyle = fill;
        ctx.fillRect(chartArea.left, Math.min(y1, y2), chartArea.right - chartArea.left, Math.abs(y2 - y1));
      };
      drawBand(band.p05, band.p95, "rgba(11,107,203,0.10)");
      drawBand(band.p25, band.p75, "rgba(11,107,203,0.18)");
      if (band.p50 != null) {
        const y0 = toY(band.p50);
        ctx.strokeStyle = "rgba(11,107,203,0.65)";
        ctx.setLineDash([5, 4]);
        ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(chartArea.left, y0); ctx.lineTo(chartArea.right, y0); ctx.stroke();
      }
      ctx.restore();
    }
  };

  function drawChart(st, readings, fallbackKey, key) {
    if (state.chart) { state.chart.destroy(); state.chart = null; }
    const canvas = $("stationChart");
    if (!canvas) return;
    const series = (st.series || {})[key];
    const reading = readings.find((r) => r.parameter_key === key);
    const label = (series && series.label) || (reading && reading.parameter) || key;
    const unit = (series && series.unit) || (reading && reading.unit) || "";
    const points = (series && series.points) ? series.points.slice() : [];
    if (reading && reading.value != null) {
      points.push([reading.timestamp, reading.value]);
    }
    // dedupe / sort by timestamp (keep last 90)
    const seen = new Set();
    const clean = points.filter((p) => {
      if (p[0] == null || p[1] == null) return false;
      const k = String(p[0]);
      if (seen.has(k)) return false;
      seen.add(k); return true;
    }).sort((a, b) => String(a[0]).localeCompare(String(b[0]))).slice(-90);

    const base = baselineFor(st, key);
    const limits = limitsFor(st, key);
    const notes = [];
    if (base) {
      notes.push(`Banda histórica: p05 ${fmtNum(base.p05, 3)} – p95 ${fmtNum(base.p95, 3)} ${unit}` +
        ` (mediana ${fmtNum(base.p50, 3)}, n=${base.n})`);
    }
    limits.forEach((l) => {
      if (l.max != null) notes.push(`${l.norm} máx: ${fmtNum(l.max, 3)} ${l.unit || ""}`);
      if (l.min != null) notes.push(`${l.norm} mín: ${fmtNum(l.min, 3)} ${l.unit || ""}`);
    });
    if (series && series.source) notes.push(`Fuente de la serie: ${sourceLabel(series.source)}`);
    $("chartNote").textContent = notes.join(" · ") || "Sin línea base histórica para este parámetro.";

    const labels = clean.map((p) => String(p[0]).slice(0, 10));
    const data = clean.map((p) => Number(p[1]));
    const annotationLines = [];
    limits.forEach((l) => {
      if (l.max != null) annotationLines.push({ value: l.max, color: "#dc2626", label: `${l.norm} máx` });
      if (l.min != null) annotationLines.push({ value: l.min, color: "#dc2626", label: `${l.norm} mín` });
    });

    const limitPlugin = {
      id: "limitLines",
      afterDatasetsDraw(chart, args, opts) {
        const lines = chart.options.plugins.limitLines || [];
        if (!lines.length) return;
        const { ctx, chartArea, scales } = chart;
        const y = scales.y;
        ctx.save();
        lines.forEach((ln) => {
          const yp = y.getPixelForValue(ln.value);
          if (yp < chartArea.top || yp > chartArea.bottom) return;
          ctx.strokeStyle = ln.color; ctx.lineWidth = 1.2; ctx.setLineDash([7, 4]);
          ctx.beginPath(); ctx.moveTo(chartArea.left, yp); ctx.lineTo(chartArea.right, yp); ctx.stroke();
          ctx.setLineDash([]);
          ctx.fillStyle = ln.color; ctx.font = "10px sans-serif";
          ctx.fillText(ln.label, chartArea.left + 4, yp - 3);
        });
        ctx.restore();
      }
    };

    state.chart = new Chart(canvas, {
      type: "line",
      data: {
        labels,
        datasets: [{
          label: `${label} (${unit || "valor"})`,
          data,
          borderColor: SERIES_COLORS[0],
          backgroundColor: "rgba(11,107,203,0.10)",
          borderWidth: 2,
          pointRadius: data.length > 50 ? 0 : 2.5,
          pointHoverRadius: 4,
          tension: 0.25,
          spanGaps: true
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { display: false },
          baselineBand: { band: base ? {
            p05: base.p05, p25: base.p25 ?? base.p05, p50: base.p50,
            p75: base.p75 ?? base.p95, p95: base.p95
          } : null },
          limitLines: annotationLines,
          tooltip: {
            callbacks: {
              label: (ctx) => `${label}: ${fmtNum(ctx.parsed.y, 4)} ${unit || ""}`
            }
          }
        },
        scales: {
          x: { ticks: { maxTicksLimit: 7, font: { size: 10 } }, grid: { display: false } },
          y: {
            title: { display: !!unit, text: unit, font: { size: 11 } },
            ticks: { font: { size: 10 } }
          }
        }
      },
      plugins: [bandPlugin, limitPlugin]
    });
  }

  init();
})();