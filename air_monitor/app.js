(function () {
  "use strict";

  const STATUS_COLORS = {
    alert: "#dc2626", watch: "#d97706", ok: "#16a34a",
    stale: "#64748b", nodata: "#cbd5e1"
  };
  const STATUS_LABEL = {
    alert: "Alert", watch: "Watch", ok: "OK",
    stale: "Stale", nodata: "No data"
  };
  const PARAM_ORDER = ["pm25", "pm10", "no2", "so2", "co", "o3"];
  const PARAM_COLORS = {
    pm25: "#0284c7", pm10: "#0f766e", no2: "#7c3aed",
    so2: "#be123c", co: "#b45309", o3: "#0369a1"
  };

  const state = {
    doc: null,
    filter: "all",
    tab: "stations",
    map: null,
    layer: null,
    markers: new Map(),
    chart: null,
    allStations: [],
    visible: []
  };

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  function fmtNum(v, digits = 1) {
    if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
    const n = Number(v);
    if (Math.abs(n) >= 100) return n.toFixed(Math.min(1, digits));
    return n.toFixed(digits);
  }
  function fmtTs(ts) { return ts ? String(ts).replace("T", " ").slice(0, 16) : "—"; }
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
      state.doc = await loadJSON("data/air.json");
      state.allStations = state.doc.stations || [];
      buildSelector();
      initMap();
      bindUI();
      renderAll();
    } catch (err) {
      showBanner(
        "Could not load data/air.json (" + err.message + "). " +
        "Serve the repo root with python -m http.server 8000 and open /air_monitor/."
      );
      $("syncInfo").textContent = "data load failed";
    }
  }

  function buildSelector() {
    const sel = $("regionSelect");
    const doc = state.doc;
    let html = `<option value="all">All Chile (${state.allStations.length} stations)</option>`;
    html += `<optgroup label="Focus cities">`;
    (doc.cities || []).forEach((c) => {
      html += `<option value="city:${esc(c.id)}">${esc(c.name)} (${c.stations})</option>`;
    });
    html += `</optgroup><optgroup label="All regions">`;
    (doc.regions || []).forEach((r) => {
      html += `<option value="region:${esc(r.id)}">${esc(r.name)} (${r.stations})</option>`;
    });
    html += `</optgroup>`;
    sel.innerHTML = html;
    sel.value = "all";
    sel.addEventListener("change", () => {
      state.filter = sel.value;
      renderAll();
    });
  }

  function initMap() {
    state.map = L.map("map", { zoomControl: true, scrollWheelZoom: true, minZoom: 4 });
    L.tileLayer("https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png", {
      attribution: "&copy; OpenStreetMap contributors &copy; CARTO",
      subdomains: "abcd", maxZoom: 19
    }).addTo(state.map);
    state.layer = L.layerGroup().addTo(state.map);
    state.map.fitBounds([[-56.0, -76.0], [-17.0, -66.0]], { padding: [12, 12] });
  }

  function filterStations() {
    const f = state.filter;
    const doc = state.doc;
    if (f === "all") return state.allStations.slice();
    if (f.startsWith("city:")) {
      const cid = f.slice(5);
      const c = (doc.cities || []).find((c) => c.id === cid);
      if (!c) return [];
      const needle = c.region_match.toLowerCase();
      return state.allStations.filter((s) => String(s.region || "").toLowerCase().includes(needle));
    }
    if (f.startsWith("region:")) {
      const rid = f.slice(7);
      const r = (doc.regions || []).find((r) => r.id === rid);
      if (!r) return [];
      return state.allStations.filter((s) => s.region === r.name);
    }
    return state.allStations.slice();
  }

  function renderAll() {
    state.visible = filterStations();
    updateFilterNote();
    updateKPIs();
    drawMap();
    renderTab();
  }

  function filterTitle() {
    const f = state.filter;
    if (f === "all") return "All Chile";
    if (f.startsWith("city:")) {
      const c = (state.doc.cities || []).find((c) => c.id === f.slice(5));
      return c ? c.name : f;
    }
    if (f.startsWith("region:")) {
      const r = (state.doc.regions || []).find((r) => r.id === f.slice(7));
      return r ? r.name : f;
    }
    return f;
  }

  function updateFilterNote() {
    const vis = state.visible;
    const alerts = vis.reduce((n, s) => n + (s.alerts || []).filter((a) => a.severity === "alert").length, 0);
    const watch = vis.reduce((n, s) => n + (s.alerts || []).filter((a) => a.severity === "watch").length, 0);
    const params = new Set();
    vis.forEach((s) => Object.keys(s.parameters || {}).forEach((p) => params.add(p)));
    $("cityNote").innerHTML =
      `<b>${esc(filterTitle())}</b> · ${vis.length} station${vis.length === 1 ? "" : "s"} reporting` +
      `<div class="chips">` +
      PARAM_ORDER.filter((p) => params.has(p)).map((p) =>
        `<span class="chip">${p.toUpperCase()}</span>`).join("") +
      `<span class="chip">${alerts} alert</span><span class="chip">${watch} watch</span></div>`;
    $("mapTitle").textContent = `${filterTitle()} — SINCA air quality`;
    $("mapSub").textContent =
      `${vis.length} stations · source: SINCA (MMA) · snapshot ${fmtTs(state.doc.generated_utc)} UTC`;
    $("syncInfo").innerHTML =
      `Snapshot: ${esc(fmtTs(state.doc.generated_utc))} UTC<br>` +
      `View: ${esc(filterTitle())}`;
  }

  function updateKPIs() {
    const vis = state.visible;
    const doc = state.doc;
    const k = doc.kpis || {};
    const isNational = state.filter === "all";

    $("kpiStations").textContent = vis.length;
    $("kpiStationsSub").textContent = isNational
      ? `${k.regions || 0} regions · ${k.stations_total || 0} national network`
      : `${k.stations_total || 0} stations nationally`;

    let worst = null;
    vis.forEach((s) => {
      if (s.worst_icap != null && (!worst || s.worst_icap > worst.worst_icap)) worst = s;
    });
    const worstIcap = isNational ? k.worst_icap : (worst ? worst.worst_icap : null);
    const worstName = isNational ? k.worst_icap_station : (worst ? worst.name : null);
    $("kpiIcap").textContent = worstIcap != null ? fmtNum(worstIcap, 0) : "—";
    $("kpiIcapSub").textContent = worstName ? `ICAP at ${worstName}` :
      (worstIcap != null ? "ICAP index" : "no ICAP reported");

    const pmMeans = vis.map((s) => (s.parameters && s.parameters.pm25 ? s.parameters.pm25.mean_24h : null))
      .filter((v) => v != null);
    const pmMean = isNational ? k.pm25_mean_24h
      : (pmMeans.length ? pmMeans.reduce((a, b) => a + b, 0) / pmMeans.length : null);
    $("kpiPm25").textContent = pmMean != null ? fmtNum(pmMean, 1) : "—";
    $("kpiPm25").style.color = pmMean != null && pmMean > 15 ? "var(--alert)" : "";
    $("kpiPm25Sub").textContent = `${pmMeans.length || k.pm25_stations || 0} stations · WHO 15 µg/m³`;

    const above = vis.filter((s) => {
      const all = [s.parameters.pm25, s.parameters.pm10, s.parameters.no2, s.parameters.so2, s.parameters.co, s.parameters.o3]
        .filter(Boolean);
      return all.some((p) => {
        const g = (doc.guidelines || {})[p.key];
        return g && p.mean_24h != null && p.mean_24h > g.limit;
      });
    }).length;
    $("kpiWho").textContent = isNational ? k.above_who_pm25 : above;
    $("kpiWho").style.color = (isNational ? k.above_who_pm25 : above) > 0 ? "var(--watch)" : "";
    $("kpiWhoSub").textContent = isNational
      ? `PM2.5 stations above WHO 24 h`
      : `stations above a WHO 24 h guideline`;

    let latest = null;
    vis.forEach((s) => { if (s.latest_ts && (!latest || s.latest_ts > latest)) latest = s.latest_ts; });
    $("kpiLatest").textContent = fmtTs(isNational ? k.latest_ts : latest || k.latest_ts);
    $("kpiLatestSub").textContent = `${k.active_alerts || 0} alerts · ${k.active_watch || 0} watch (national)`;
  }

  function drawMap() {
    state.layer.clearLayers();
    state.markers.clear();
    const vis = state.visible;
    vis.forEach((st) => {
      if (st.lat == null || st.lon == null) return;
      const status = statusClass(st.status);
      const icap = st.worst_icap || 0;
      const marker = L.circleMarker([st.lat, st.lon], {
        radius: status === "alert" ? 8 : status === "watch" ? 7 : 6,
        color: "#ffffff", weight: 1.5,
        fillColor: STATUS_COLORS[status], fillOpacity: 0.92
      });
      const pm = st.parameters && st.parameters.pm25;
      marker.bindTooltip(
        `<b>${esc(st.name)}</b><br>` +
        `${esc(st.comuna || "")} · ${esc(st.region || "")}<br>` +
        (icap ? `ICAP ${fmtNum(icap, 0)}${st.worst_param ? " (" + esc(st.worst_param.toUpperCase()) + ")" : ""}` : "No ICAP") +
        (pm ? `<br>PM2.5 24h: ${fmtNum(pm.mean_24h, 1)} µg/m³` : "") +
        `<br><span style="color:#64748b">Latest ${esc(fmtTs(st.latest_ts))}</span>`,
        { direction: "top", offset: [0, -6] }
      );
      marker.on("click", () => openStation(st));
      marker.addTo(state.layer);
      state.markers.set(String(st.id), { marker, station: st });
    });
    if (!vis.length) return;
    const pts = vis.filter((s) => s.lat != null && s.lon != null).map((s) => [s.lat, s.lon]);
    if (pts.length === 1) {
      state.map.setView(pts[0], 11, { animate: false });
    } else if (pts.length > 1) {
      const maxZoom = state.filter === "all" ? 5 : 11;
      state.map.fitBounds(L.latLngBounds(pts), { padding: [24, 24], maxZoom });
    }
  }

  function bindUI() {
    document.querySelectorAll(".tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.tab = btn.dataset.tab;
        $("stationFilters").style.display = state.tab === "stations" ? "flex" : "none";
        renderTab();
      });
    });
    $("stationSearch").addEventListener("input", renderStationsTab);
    $("statusFilter").addEventListener("change", renderStationsTab);
    $("modalClose").addEventListener("click", closeModal);
    $("stationModal").addEventListener("click", (e) => {
      if (e.target.id === "stationModal") closeModal();
    });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });
  }

  function renderTab() {
    if (state.tab === "stations") renderStationsTab();
    else if (state.tab === "exceed") renderExceedTab();
    else renderPollutantsTab();
  }

  function renderStationsTab() {
    const body = $("tabBody");
    const q = ($("stationSearch").value || "").toLowerCase();
    const sf = $("statusFilter").value;
    const list = state.visible.filter((s) => {
      if (sf && (s.status || "nodata") !== sf) return false;
      if (q && !(String(s.name) + " " + String(s.comuna) + " " + String(s.region)).toLowerCase().includes(q)) return false;
      return true;
    }).sort((a, b) => {
      const rank = { alert: 0, watch: 1, ok: 2, nodata: 3 };
      const d = (rank[a.status] ?? 4) - (rank[b.status] ?? 4);
      if (d !== 0) return d;
      return (b.worst_icap || -1) - (a.worst_icap || -1);
    });
    if (!list.length) {
      body.innerHTML = `<div class="empty">No stations match the filter.</div>`;
      return;
    }
    body.innerHTML = list.map((st) => {
      const status = statusClass(st.status);
      const pm = st.parameters && st.parameters.pm25;
      const wp = st.worst_param && st.parameters ? st.parameters[st.worst_param] : null;
      const bits = [];
      if (pm) bits.push(`PM2.5 24h ${fmtNum(pm.mean_24h, 1)} µg/m³`);
      if (wp && wp.key !== "pm25") bits.push(`${wp.label} ${fmtNum(wp.latest_value, 1)} ${wp.unit || ""}`);
      return `<div class="item" data-station="${esc(st.id)}">
        <i class="dot ${status}"></i>
        <div class="main">
          <div class="t1">${esc(st.name)}</div>
          <div class="t2">${esc(st.comuna || "")} · ${esc(st.region || "")}</div>
          <div class="t3">${esc(bits.join(" · ") || "No recent values")}</div>
        </div>
        ${st.worst_icap != null ? `<span class="badge${status === "alert" ? " alert" : ""}">ICAP ${fmtNum(st.worst_icap, 0)}</span>` : ""}
      </div>`;
    }).join("");
    body.querySelectorAll(".item").forEach((el) => {
      el.addEventListener("click", () => focusStation(el.dataset.station));
    });
  }

  function regionAlerts() {
    const ids = new Set(state.visible.map((s) => String(s.id)));
    return (state.doc.alerts || []).filter((a) => ids.has(String(a.station_id)));
  }

  function renderExceedTab() {
    const body = $("tabBody");
    const alerts = regionAlerts();
    if (!alerts.length) {
      body.innerHTML = `<div class="empty">No WHO average or SINCA ICAP flags in this view.</div>`;
      return;
    }
    body.innerHTML = alerts.map((a) => {
      const sev = a.severity === "watch" ? "watch" : "alert";
      const badge = a.times_limit ? `<span class="badge${sev === "alert" ? " alert" : ""}">×${fmtNum(a.times_limit, 1)}</span>` : "";
      return `<div class="item" data-station="${esc(a.station_id)}">
        <i class="dot ${sev}"></i>
        <div class="main">
          <div class="t1">${esc(a.station_name)}</div>
          <div class="t2">${esc(a.parameter)} = <b>${esc(fmtNum(a.value, 2))} ${esc(a.unit || "")}</b>` +
            (a.limit != null ? ` · WHO ${esc(fmtNum(a.limit, 1))}` : "") + `</div>
          <div class="t3">${esc(a.norm || a.kind)} · ${esc(fmtTs(a.timestamp))}</div>
        </div>
        ${badge}
      </div>`;
    }).join("");
    body.querySelectorAll(".item").forEach((el) => {
      el.addEventListener("click", () => focusStation(el.dataset.station));
    });
  }

  function renderPollutantsTab() {
    const body = $("tabBody");
    const vis = state.visible;
    const doc = state.doc;
    const cards = PARAM_ORDER.map((key) => {
      const params = vis.map((s) => s.parameters && s.parameters[key]).filter(Boolean);
      if (!params.length) return "";
      const g = (doc.guidelines || {})[key] || {};
      const means = params.map((p) => p.mean_24h).filter((v) => v != null);
      const latest = params.map((p) => p.latest_value).filter((v) => v != null);
      const meanAvg = means.length ? means.reduce((a, b) => a + b, 0) / means.length : null;
      const max24 = means.length ? Math.max(...means) : null;
      const above = g.limit != null ? means.filter((m) => m > g.limit).length : 0;
      const pct = (g.limit && meanAvg != null) ? Math.min(150, (meanAvg / g.limit) * 100) : 0;
      const unit = params[0].unit || g.unit || "";
      return `<div class="poll-card">
        <div class="ph"><i class="dot" style="background:${PARAM_COLORS[key] || "#0284c7"}"></i>
          ${esc((params[0].label || key))} <span class="tag">${params.length} stations</span></div>
        <div class="pv">Latest mean ${fmtNum(latest.length ? latest.reduce((a, b) => a + b, 0) / latest.length : null, 1)} ${esc(unit)}
          · 24 h mean ${fmtNum(meanAvg, 1)} ${esc(unit)} · worst 24 h ${fmtNum(max24, 1)} ${esc(unit)}<br>
          WHO guideline: ${g.limit != null ? esc(fmtNum(g.limit, 1)) + " " + esc(g.unit || unit) : "—"}
          · <b style="color:${above ? "var(--alert)" : "var(--ok)"}">${above} station${above === 1 ? "" : "s"} above</b></div>
        <div class="bar"><i style="width:${Math.round(pct)}%;background:${pct > 100 ? "var(--alert)" : PARAM_COLORS[key] || "var(--brand)"}"></i></div>
      </div>`;
    }).filter(Boolean).join("");
    body.innerHTML = cards || `<div class="empty">No pollutant summaries for this view.</div>`;
  }

  function focusStation(stationId) {
    const st = state.allStations.find((s) => String(s.id) === String(stationId));
    if (!st) return;
    const m = state.markers.get(String(st.id));
    if (m) {
      state.map.setView([st.lat, st.lon], Math.max(state.map.getZoom(), 12), { animate: true });
      m.marker.openTooltip();
    }
    openStation(st);
  }

  function closeModal() {
    $("stationModal").classList.remove("open");
    if (state.chart) { state.chart.destroy(); state.chart = null; }
  }

  const limitPlugin = {
    id: "limitLine",
    afterDatasetsDraw(chart) {
      const opts = chart.options.plugins.limitLine || {};
      if (opts.value == null) return;
      const { ctx, chartArea, scales } = chart;
      const y = scales.y;
      const yp = y.getPixelForValue(opts.value);
      if (yp < chartArea.top || yp > chartArea.bottom) return;
      ctx.save();
      ctx.strokeStyle = "#dc2626"; ctx.lineWidth = 1.2; ctx.setLineDash([7, 4]);
      ctx.beginPath(); ctx.moveTo(chartArea.left, yp); ctx.lineTo(chartArea.right, yp); ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = "#dc2626"; ctx.font = "10px sans-serif";
      const label = opts.label || "WHO guideline";
      const w = ctx.measureText(label).width;
      ctx.fillRect(chartArea.left + 4, yp - 13, w + 8, 13);
      ctx.fillStyle = "#fff";
      ctx.fillText(label, chartArea.left + 8, yp - 3);
      ctx.restore();
    }
  };

  function openStation(st) {
    const status = statusClass(st.status);
    $("modalTitle").textContent = st.name;
    $("modalMeta").innerHTML =
      `${pillHtml(status)} <span class="tag">ID ${esc(String(st.id))}</span><br>` +
      `${esc(st.comuna || "")} · ${esc(st.region || "")} · ${esc(st.network || "")}<br>` +
      `Latest reading: ${esc(fmtTs(st.latest_ts))}` +
      (st.worst_icap != null ? ` · worst ICAP ${esc(fmtNum(st.worst_icap, 0))}` : "");

    const params = st.parameters || {};
    const keys = PARAM_ORDER.filter((k) => params[k]);
    const activeKey = keys[0] || "";
    const options = keys.map((k) =>
      `<option value="${esc(k)}"${k === activeKey ? " selected" : ""}>${esc(params[k].label)}</option>`).join("");

    const rows = keys.map((k) => {
      const p = params[k];
      const stt = p.icap != null ? (p.icap >= 150 ? "alert" : p.icap >= 100 ? "watch" : "ok")
        : ((p.mean_24h != null && (state.doc.guidelines[k] || {}).limit != null &&
            p.mean_24h > state.doc.guidelines[k].limit) ? "watch" : "ok");
      const band = p.icap != null ? `ICAP ${fmtNum(p.icap, 0)}${p.icap_band ? " · " + p.icap_band : ""}` : "—";
      return `<tr>
        <td><b>${esc(p.label)}</b></td>
        <td><b>${esc(fmtNum(p.latest_value, 2))}</b> ${esc(p.unit || "")}</td>
        <td>${esc(fmtNum(p.mean_24h, 2))} ${esc(p.unit || "")}</td>
        <td>${esc(band)}</td>
        <td><span class="tag ${stt}">${esc(STATUS_LABEL[stt])}</span></td>
        <td>${esc(fmtTs(p.latest_ts))}</td>
      </tr>`;
    }).join("");

    const alertsHtml = (st.alerts || []).length ? (st.alerts || []).map((a) => `
      <div class="a ${a.severity === "watch" ? "watch" : ""}">
        <b>${esc(a.severity === "watch" ? "Watch" : "Alert")}</b> · ${esc(a.parameter)} ${esc(fmtNum(a.value, 2))} ${esc(a.unit || "")}
        ${a.times_limit ? `<b> ×${fmtNum(a.times_limit, 1)}</b>` : ""}
        <div style="opacity:.75">${esc(a.norm || a.kind)}</div>
      </div>`).join("") : `<div class="empty" style="padding:6px">No guideline or ICAP flags.</div>`;

    $("modalBody").innerHTML = `
      <div class="detail-grid">
        <div class="card">
          <h3>Hourly series vs guideline
            <select id="paramSelect" aria-label="Choose pollutant">${options}</select>
          </h3>
          <div class="chart-wrap"><canvas id="stationChart"></canvas></div>
          <div id="chartNote" style="font-size:11px;color:#64748b;margin-top:6px"></div>
        </div>
        <div class="card">
          <h3>Flags</h3>
          <div class="alert-box">${alertsHtml}</div>
        </div>
      </div>
      <div class="card">
        <h3>Latest values by pollutant (${keys.length})</h3>
        <table class="readings">
          <thead><tr><th>Pollutant</th><th>Latest</th><th>24 h mean</th><th>SINCA index</th><th>Status</th><th>Timestamp</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>`;

    $("stationModal").classList.add("open");
    const draw = () => drawChart(params, $("paramSelect").value);
    $("paramSelect").addEventListener("change", draw);
    draw();
  }

  function drawChart(params, key) {
    if (state.chart) { state.chart.destroy(); state.chart = null; }
    const canvas = $("stationChart");
    if (!canvas) return;
    const p = params[key];
    if (!p) return;
    const g = (state.doc.guidelines || {})[key] || {};
    const series = (p.series || []).slice(-48);
    const labels = series.map((pt) => String(pt[0]).slice(5, 16));
    const data = series.map((pt) => Number(pt[1]));
    const numeric = data.filter((v) => !Number.isNaN(v));
    const mean = numeric.length ? numeric.reduce((a, b) => a + b, 0) / numeric.length : null;
    $("chartNote").textContent =
      `${p.label} (${p.unit || ""}) · ${series.length} hourly points · latest ${fmtTs(p.latest_ts)}` +
      (mean != null ? ` · mean ${fmtNum(mean, 2)}` : "") +
      (g.limit != null ? ` · ${g.label}` : "");

    state.chart = new Chart(canvas, {
      type: "line",
      data: {
        labels,
        datasets: [{
          label: `${p.label} (${p.unit || ""})`,
          data,
          borderColor: PARAM_COLORS[key] || "#0284c7",
          backgroundColor: "rgba(2,132,199,0.08)",
          borderWidth: 2,
          pointRadius: 0,
          pointHoverRadius: 4,
          tension: 0.25,
          spanGaps: true
        }]
      },
      options: {
        responsive: true, maintainAspectRatio: false, animation: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { display: false },
          limitLine: g.limit != null ? {
            value: g.limit,
            label: `WHO ${fmtNum(g.limit, g.limit < 10 ? 1 : 0)} ${g.unit || p.unit || ""}`
          } : {},
          tooltip: {
            callbacks: {
              label: (ctx) => `${p.label}: ${fmtNum(ctx.parsed.y, 2)} ${p.unit || ""}`
            }
          }
        },
        scales: {
          x: { ticks: { maxTicksLimit: 7, font: { size: 10 } }, grid: { display: false } },
          y: {
            title: { display: true, text: p.unit || "", font: { size: 11 } },
            ticks: { font: { size: 10 } },
            suggestedMin: 0
          }
        }
      },
      plugins: [limitPlugin]
    });
  }

  init();
})();
