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
    hydrology: null,
    hydroReady: false,
    waterHistory: null,
    historyReady: false,
    historyChart: null,
    historyRange: "3M",
    historyStation: "__all__",
    historyData: null,
    map: null,
    layer: null,
    geoCache: {},
    geoGroups: null,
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
  const WATER_QUALITY_MAX_AGE_DAYS = 5;
  const WATER_HYDRO_MAX_AGE_DAYS = 2;
  function parseDataTs(ts) {
    if (!ts) return NaN;
    const s = String(ts).trim();
    if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return new Date(s + "T12:00:00Z").getTime();
    const iso = s.replace(" ", "T");
    if (/[zZ]$|[+-]\d{2}:?\d{2}$/.test(iso)) return new Date(iso).getTime();
    if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(iso)) {
      // Los registros sin zona horaria de los CSV/JSON están en hora local chilena.
      return new Date(iso + "-03:00").getTime();
    }
    return new Date(s).getTime();
  }
  function ageDays(ts) {
    const ms = parseDataTs(ts);
    if (!Number.isFinite(ms)) return null;
    return (Date.now() - ms) / 86400000;
  }
  function fmtAge(days) {
    if (days == null || !Number.isFinite(days)) return "sin fecha";
    if (Math.abs(days) < 1) {
      return `${(days * 24).toLocaleString("es-CL", { maximumFractionDigits: 1 })} h`;
    }
    return `${days.toLocaleString("es-CL", { maximumFractionDigits: 1 })} días`;
  }
  function waterFreshness(doc) {
    const k = (doc && doc.kpis) || {};
    const ref = k.reference_ts || null;
    const refAge = ageDays(ref);
    const hydroRef = k.last_reading_ts || null;
    const hydroAge = ageDays(hydroRef);
    return {
      ref, refAge,
      qualityFresh: refAge != null && refAge <= WATER_QUALITY_MAX_AGE_DAYS,
      hydroRef, hydroAge,
      hydroFresh: hydroAge != null && hydroAge <= WATER_HYDRO_MAX_AGE_DAYS,
      activeWindowStart: k.active_window_start || null
    };
  }
  function waterAlertActiveNow(a, ctx) {
    if (!a || a.stale || a.severity === "ok") return false;
    if (a.kind === "hydrometric_alert") {
      const age = ageDays(a.timestamp);
      return age == null || age <= WATER_HYDRO_MAX_AGE_DAYS;
    }
    if (!ctx || !ctx.qualityFresh) return false;
    const t = parseDataTs(a.timestamp);
    const win = parseDataTs(ctx.activeWindowStart);
    if (Number.isFinite(t) && Number.isFinite(win)) return t >= win;
    return true;
  }
  function pctExcessOf(a) {
    if (a && a.pct_over_limit != null && Number.isFinite(Number(a.pct_over_limit))) {
      return Number(a.pct_over_limit);
    }
    if (!a || a.value == null || a.limit == null) return null;
    const v = Number(a.value), l = Number(a.limit);
    if (!Number.isFinite(v) || !Number.isFinite(l) || l === 0) return null;
    const isMin = a.limit_type === "min" || a.limit_type === "baseline_low";
    return (isMin ? (l - v) : (v - l)) / Math.abs(l) * 100;
  }
  function pctExcessText(a) {
    const p = pctExcessOf(a);
    if (p == null || !Number.isFinite(p)) return "";
    const abs = Math.abs(p);
    const digits = abs >= 1000 ? 0 : abs >= 10 ? 1 : 2;
    const n = abs.toLocaleString("es-CL", {
      minimumFractionDigits: digits, maximumFractionDigits: digits
    });
    const isMin = a.limit_type === "min" || a.limit_type === "baseline_low";
    return `${p >= 0 ? "+" : "-"}${n}% ${isMin ? "bajo el mínimo" : "sobre el límite"}`;
  }
  function pctExcessSuffix(a) {
    const t = pctExcessText(a);
    return t ? ` · <span class="pct-excess">${esc(t)}</span><br>` : "";
  }
  function fmtTs(ts) {
    if (!ts) return "—";
    return String(ts).replace("T", " ").slice(0, 16);
  }
  // Timestamps con zona horaria (Z / ±hh:mm) se convierten a hora de Chile;
  // los registros de laboratorio sin zona ya están en hora local chilena.
  function fmtReadingTs(ts) {
    if (!ts) return "—";
    const s = String(ts);
    if (/[zZ]$|[+-]\d{2}:?\d{2}$/.test(s)) return fmtChile(s) + " (Chile)";
    return fmtTs(s);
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
      const [registry, geo, baseline, standards, alertsGlobal, recent, hydrology, waterHistory] = await Promise.all([
        loadJSON("data/cities.json"),
        loadJSON("data/stations_geo.json"),
        loadJSON("data/history/baseline_stats.json").catch(() => ({ parameters: {}, by_station: {} })),
        loadJSON("data/standards.json").catch(() => ({ limits: [] })),
        loadJSON("data/alerts.json").catch(() => ({ cities: {} })),
        loadJSON("data/history/recent_exceedances.json").catch(() => ({ items: [] })),
        loadJSON("data/hydrology.json").catch(() => null),
        loadJSON("data/history/water_quality_history.json").catch(() => null)
      ]);
      state.registry = registry;
      state.geo = geo;
      state.baseline = baseline;
      state.standards = standards;
      state.alertsGlobal = alertsGlobal;
      state.recentExceedances = recent;
      state.hydrology = hydrology;
      state.waterHistory = waterHistory;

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
    state.geoGroups = {
      cuenca: L.layerGroup(),
      subcuenca: L.layerGroup(),
      subsubcuenca: L.layerGroup(),
      river: L.layerGroup()
    };
    if ($("layerSubcuenca").checked) state.geoGroups.subcuenca.addTo(state.map);
    if ($("layerRivers").checked) state.geoGroups.river.addTo(state.map);
    state.layer = L.layerGroup().addTo(state.map);
    const controls = [
      ["layerCuenca", "cuenca"],
      ["layerSubcuenca", "subcuenca"],
      ["layerSubsubcuenca", "subsubcuenca"],
      ["layerRivers", "river"]
    ];
    controls.forEach(([id, key]) => {
      const cb = $(id);
      if (!cb) return;
      cb.addEventListener("change", () => {
        const grp = state.geoGroups && state.geoGroups[key];
        if (!grp) return;
        if (cb.checked) grp.addTo(state.map);
        else state.map.removeLayer(grp);
        sendGeoToBack();
      });
    });
  }

  function sendGeoToBack() {
    if (!state.geoGroups) return;
    Object.values(state.geoGroups).forEach((grp) => {
      grp.eachLayer((lyr) => {
        if (lyr.eachLayer) {
          lyr.eachLayer((sub) => { if (sub.bringToBack) sub.bringToBack(); });
        }
        if (lyr.bringToBack) lyr.bringToBack();
      });
    });
  }

  async function loadCityGeo(cityId) {
    if (!state.geoCache[cityId]) {
      state.geoCache[cityId] = Promise.all([
        loadJSON(`data/geo/${cityId}_basins.geojson`).catch(() => null),
        loadJSON(`data/geo/${cityId}_rivers.geojson`).catch(() => null)
      ]);
    }
    return state.geoCache[cityId];
  }

  async function renderGeo(cityId) {
    if (!state.geoGroups) return;
    Object.values(state.geoGroups).forEach((g) => g.clearLayers());
    const note = $("geoNote");
    note.textContent = "Cargando cuencas y ríos…";
    const pair = await loadCityGeo(cityId);
    if (!state.currentCity || state.currentCity.id !== cityId) return;
    const [basins, rivers] = pair;
    if (!basins && !rivers) {
      note.textContent = "Sin capas geográficas para esta ciudad";
      return;
    }
    const styles = {
      cuenca: { color: "#1d4ed8", weight: 1.6, opacity: 0.75, fillColor: "#3b82f6", fillOpacity: 0.04, dashArray: "5 3" },
      subcuenca: { color: "#0b6bcb", weight: 1.4, opacity: 0.8, fillColor: "#0ea5e9", fillOpacity: 0.07 },
      subsubcuenca: { color: "#64748b", weight: 1, opacity: 0.65, fillColor: "#94a3b8", fillOpacity: 0.05, dashArray: "2 3" }
    };
    const levelLabel = { cuenca: "Cuenca", subcuenca: "Subcuenca", subsubcuenca: "Subsubcuenca" };
    if (basins && basins.features && basins.features.length) {
      const byLevel = { cuenca: [], subcuenca: [], subsubcuenca: [] };
      basins.features.forEach((f) => {
        const lv = f.properties && f.properties.level;
        if (byLevel[lv]) byLevel[lv].push(f);
      });
      Object.keys(byLevel).forEach((lv) => {
        const feats = byLevel[lv];
        if (!feats.length) return;
        L.geoJSON({ type: "FeatureCollection", features: feats }, {
          style: () => styles[lv],
          onEachFeature: (f, lyr) => {
            const p = f.properties || {};
            const tip = `<b>${esc(p.name || p.code || levelLabel[lv])}</b><br>` +
              `${levelLabel[lv]} · código ${esc(p.code || "—")}` +
              (p.area_km2 ? `<br>${fmtNum(p.area_km2, 0)} km²` : "");
            lyr.bindTooltip(tip, { sticky: true });
            lyr.on("click", () => {
              if (lyr.getBounds && lyr.getBounds().isValid()) {
                state.map.fitBounds(lyr.getBounds(), { padding: [20, 20], maxZoom: 12 });
              }
            });
          }
        }).addTo(state.geoGroups[lv]);
      });
    }
    if (rivers && rivers.features && rivers.features.length) {
      L.geoJSON(rivers, {
        style: () => ({ color: "#0284c7", weight: 2, opacity: 0.75 }),
        onEachFeature: (f, lyr) => {
          const name = f.properties && f.properties.name;
          if (name) lyr.bindTooltip(esc(name), { sticky: true });
        }
      }).addTo(state.geoGroups.river);
    }
    const nb = basins && basins.features ? basins.features.length : 0;
    const nr = rivers && rivers.features ? rivers.features.length : 0;
    note.textContent = `DGA: ${nb} polígonos · OSM: ${nr} ríos · © OpenStreetMap (ODbL)`;
    sendGeoToBack();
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
    renderWaterHistory(city);
    renderHydrology(city);
    renderGeo(cityId);
    $("stationSearch").value = "";
    $("statusFilter").value = "";
  }

  function updateKPIs(city, doc) {
    const k = doc.kpis || {};
    const fresh = waterFreshness(doc);
    const activeNow = (doc.alerts || []).filter((a) => waterAlertActiveNow(a, fresh));
    const nAlert = activeNow.filter((a) => a.severity === "alert").length;
    const nWatch = activeNow.filter((a) => a.severity === "watch").length;
    let status;
    if (nAlert > 0) status = "alert";
    else if (nWatch > 0) status = "watch";
    else if (!fresh.qualityFresh) status = "stale";
    else if (k.basin_status) status = k.basin_status;
    else if ((k.stations_by_status || {}).ok > 0) status = "ok";
    else status = "nodata";
    $("kpiStatus").innerHTML = pillHtml(status);
    $("kpiStatusSub").textContent =
      `${k.stations_total || 0} estaciones en ${city.name}` +
      (!fresh.qualityFresh ? ` · datos de calidad ${fmtAge(fresh.refAge)} (fuera de vigencia)` : "");
    $("kpiAlerts").textContent = nAlert;
    $("kpiAlerts").style.color = nAlert > 0 ? "var(--alert)" :
      (fresh.qualityFresh ? "var(--ink)" : "var(--muted)");
    $("kpiAlertsSub").textContent = !fresh.qualityFresh
      ? `Datos de calidad ${fmtAge(fresh.refAge)}: ${k.total_flags ?? activeNow.length} marcas no cuentan como activas`
      : `${k.total_flags ?? 0} marcas dentro de la ventana de vigencia`;
    $("kpiWatch").textContent = nWatch;
    $("kpiWatch").style.color = nWatch > 0 ? "var(--watch)" :
      (fresh.qualityFresh ? "var(--ink)" : "var(--muted)");
    $("kpiWatchSub").textContent = fresh.qualityFresh
      ? "anomalías de línea base y cercanas al límite"
      : "anomalías de calidad fuera de vigencia";
    $("kpiStations").textContent = k.stations_live ?? 0;
    $("kpiStationsSub").textContent =
      `${k.stations_lab ?? 0} laboratorio validado · ${k.stations_total ?? 0} en total`;
    $("kpiLatest").textContent = fmtReadingTs(k.last_reading_ts || doc.generated_utc);
    $("kpiLatestSub").textContent = fresh.qualityFresh
      ? "instantánea estática · refresco en update-water.yml (cada hora a los :15 UTC)"
      : `lectura más reciente · calidad al ${fmtTs(fresh.ref)} (hace ${fmtAge(fresh.refAge)})`;
    $("syncInfo").innerHTML =
      `Última actualización de datos: ${esc(fmtChile(doc.generated_utc))} (hora de Chile)<br>` +
      `Ciudad: ${esc(city.name)}`;

    // Avisos visibles: instantánea estática antigua y/o registro de calidad fuera de vigencia.
    const genMs = doc.generated_utc ? new Date(doc.generated_utc).getTime() : NaN;
    const ageH = Number.isNaN(genMs) ? null : (Date.now() - genMs) / 3600000;
    const banners = [];
    if (ageH != null && ageH > 2.5) {
      banners.push(
        `Datos desactualizados: la instantánea se generó hace ${ageH.toFixed(1)} h ` +
        `(${fmtChile(doc.generated_utc)} hora de Chile). ` +
        `El refresco está definido en .github/workflows/update-water.yml ` +
        `(cron «15 * * * *», cada hora a los :15 UTC) y ejecuta ` +
        `scripts/fetch_dga.py → scripts/build_static_data.py → scripts/check_alerts.py. ` +
        `Revisa la pestaña Actions del repositorio o ejecuta el flujo manualmente; ` +
        `si estás viendo una copia local, actualiza con «git pull».`
      );
    }
    if (!fresh.qualityFresh) {
      banners.push(
        `Datos de calidad desactualizados: la última lectura de laboratorio/sensor es del ` +
        `${fmtTs(fresh.ref)} (hace ${fmtAge(fresh.refAge)}, más de ${WATER_QUALITY_MAX_AGE_DAYS} días). ` +
        `Las alertas de calidad no se cuentan como activas; solo siguen vigentes las alertas hidrométricas recientes.`
      );
    }
    showBanner(banners.join(" "));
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
        (st.latest_ts ? `Última: ${esc(fmtReadingTs(st.latest_ts))}` : "Sin lectura en vivo"),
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
    const fresh = waterFreshness(doc);
    const allAlerts = doc.alerts || [];
    const alerts = allAlerts.filter((a) => waterAlertActiveNow(a, fresh));
    const hidden = allAlerts.filter((a) =>
      !a.stale && a.severity !== "ok" && !waterAlertActiveNow(a, fresh));
    const note = hidden.length
      ? `<div class="empty" style="padding:6px 8px 10px;text-align:left">` +
        (fresh.qualityFresh
          ? `Se ocultaron ${hidden.length} marcas fuera de la ventana activa.`
          : `Se ocultaron ${hidden.length} marcas de calidad: los datos de calidad tienen ${esc(fmtAge(fresh.refAge))} (más de ${WATER_QUALITY_MAX_AGE_DAYS} días).`) +
        `</div>`
      : "";
    if (!alerts.length) {
      body.innerHTML = `<div class="empty">Sin alertas activas con datos vigentes en esta ciudad.</div>` + note;
      return;
    }
    body.innerHTML = note + alerts.map((a) => {
      const sev = a.severity === "watch" ? "watch" : "alert";
      const badge = a.times_limit ? `<span class="badge">×${fmtNum(a.times_limit, 1)}</span>` : "";
      const pct = pctExcessSuffix(a);
      const detail = esc(a.norm || KIND_LABEL[a.kind] || a.kind) +
        (a.limit != null ? " límite " + esc(fmtNum(a.limit, 3)) : "");
      return `<div class="item" data-station="${esc(a.station_id)}">
        <i class="dot ${sev}"></i>
        <div class="main">
          <div class="t1">${esc(a.station_name)}</div>
          <div class="t2">${esc(a.parameter)} = <b>${esc(fmtNum(a.value, 3))} ${esc(a.unit || "")}</b>${pct}${pct ? "" : " · "}${detail}</div>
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
      const pct = pctExcessSuffix(it);
      const detail = `${esc(it.norm || "")} límite ${esc(fmtNum(it.limit, 3))}`;
      return `<div class="item" data-station="${esc(it.station)}">
        <i class="dot alert"></i>
        <div class="main">
          <div class="t1">${esc(it.station)}</div>
          <div class="t2">${esc(it.parameter)} = <b>${esc(fmtNum(it.value, 3))} ${esc(it.unit || "")}</b>${pct}${pct ? "" : " · "}${detail}</div>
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
      `Última lectura: ${esc(fmtReadingTs(st.latest_ts))}` +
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
            <td>${esc(fmtReadingTs(r.timestamp))}</td>
            <td><span class="tag ${statusClass(stt)}${stale}">${esc(STATUS_LABEL[stt] || stt)}</span></td>
          </tr>`;
        }).join("")}</tbody>
      </table>` : `<div class="empty">Sin lecturas para esta estación en el nivel de datos actual.</div>`;

    const alertsHtml = (st.alerts || []).length ? (st.alerts || []).map((a) => `
      <div class="a ${a.severity === "watch" ? "watch" : ""}${a.stale ? " stale" : ""}">
        <b>${esc(a.severity === "watch" ? "Vigilancia" : "Alerta")}</b> · ${esc(a.message || "")}
        ${a.times_limit ? `<b> ×${fmtNum(a.times_limit, 1)}</b>` : ""}${pctExcessSuffix(a)}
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


  // ---------------------------------------------------------------------------
  // Evolución histórica de calidad de agua (1M / 3M / 1A)
  // ---------------------------------------------------------------------------
  const HIST_RANGE_DAYS = { "1M": 30, "3M": 90, "1A": 365 };
  const HIST_PRIORITY = [
    "cobre total", "manganeso total", "manganeso disuelto", "cobre disuelto",
    "arsenico total", "arsenico disuelto", "hierro total", "zinc total",
    "plomo total", "cadmio total", "aluminio total", "ph", "sulfato",
    "conductividad especifica", "oxigeno disuelto", "turbiedad"
  ];

  function renderWaterHistory(city) {
    const wrap = $("historySection");
    if (!wrap) return;
    const h = state.waterHistory;
    if (!h || !h.series || !h.series.length) { wrap.style.display = "none"; return; }
    wrap.style.display = "";
    const isSantiago = city.id === "santiago";
    $("histBody").style.display = isSantiago ? "" : "none";
    $("histOther").style.display = isSantiago ? "none" : "block";
    if (!isSantiago) {
      $("histOther").innerHTML =
        `La evolución histórica de calidad de agua está disponible para la cuenca ` +
        `<b>Maipo–Mapocho (Santiago)</b>. Ciudad seleccionada: <b>${esc(city.name)}</b>.`;
      $("histStamp").textContent = "Solo Santiago";
      $("histStamp").className = "pill nodata";
      return;
    }
    $("histOther").style.display = "none";
    if (!state.historyReady) { initHistoryUI(h); state.historyReady = true; }
    const cov = h.coverage || {};
    $("histStamp").textContent =
      `Datos hasta ${cov.end || "—"} · ${(h.parameters || []).length} parámetros · ${(h.stations || []).length} estaciones`;
    $("histStamp").className = "pill ok";
    updateWaterHistory();
  }

  function initHistoryUI(h) {
    const params = (h.parameters || []).filter((p) => (p.n_points || 0) >= 5);
    const priority = HIST_PRIORITY.map((k) => params.find((p) => p.key === k)).filter(Boolean);
    const priorityKeys = new Set(priority.map((p) => p.key));
    const others = params.filter((p) => !priorityKeys.has(p.key))
      .sort((a, b) => (a.label || a.key).localeCompare(b.label || b.key, "es"));
    const optHtml = (p) => `<option value="${esc(p.key)}">${esc(p.label || p.key)} (${p.n_points})</option>`;
    $("histParam").innerHTML =
      `<optgroup label="Metales y parámetros clave">${priority.map(optHtml).join("")}</optgroup>` +
      (others.length ? `<optgroup label="Otros parámetros">${others.map(optHtml).join("")}</optgroup>` : "");
    const preferred = ["cobre total", "manganeso total", "ph"].find((k) => params.some((p) => p.key === k));
    if (preferred) $("histParam").value = preferred;
    $("histParam").addEventListener("change", () => {
      state.historyStation = "__all__";
      fillHistoryStations();
      updateWaterHistory();
    });
    $("histStation").addEventListener("change", () => {
      state.historyStation = $("histStation").value;
      updateWaterHistory();
    });
    document.querySelectorAll("#historySection .range-btns button").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.historyRange = btn.dataset.range;
        document.querySelectorAll("#historySection .range-btns button").forEach((b) =>
          b.classList.toggle("active", b === btn));
        updateWaterHistory();
      });
    });
    $("histCsv").addEventListener("click", downloadHistoryCsv);
    fillHistoryStations();
  }

  function historySeriesFor(paramKey, stationId) {
    const h = state.waterHistory;
    if (!h) return [];
    return (h.series || []).filter((s) =>
      s.param_key === paramKey && (stationId === "__all__" || s.station_id === stationId));
  }

  function fillHistoryStations() {
    const h = state.waterHistory;
    const paramKey = $("histParam").value;
    const sel = $("histStation");
    const stationMap = new Map((h.stations || []).map((s) => [s.id, s]));
    const counts = new Map();
    historySeriesFor(paramKey, "__all__").forEach((s) => {
      counts.set(s.station_id, (counts.get(s.station_id) || 0) + s.points.length);
    });
    const ids = Array.from(counts.keys()).sort((a, b) => counts.get(b) - counts.get(a));
    let html = `<option value="__all__">Cuenca Maipo–Mapocho · mediana de estaciones</option>`;
    ids.forEach((sid) => {
      const st = stationMap.get(sid) || { id: sid, name: sid };
      const n = counts.get(sid);
      html += `<option value="${esc(sid)}">${esc(st.name)}${st.source ? " · " + esc(st.source) : ""} (${n})</option>`;
    });
    sel.innerHTML = html;
    if (state.historyStation !== "__all__" && !ids.includes(state.historyStation)) {
      state.historyStation = "__all__";
    }
    sel.value = state.historyStation || "__all__";
  }

  function historyMedian(arr) {
    if (!arr.length) return null;
    const s = arr.slice().sort((a, b) => a - b);
    const mid = Math.floor(s.length / 2);
    return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2;
  }

  function historyCutoff(refDateStr, rangeKey) {
    const ref = new Date(refDateStr + "T00:00:00Z");
    const days = HIST_RANGE_DAYS[rangeKey] || 90;
    return new Date(ref.getTime() - days * 86400000);
  }

  function historyBuildData() {
    const h = state.waterHistory;
    const paramKey = $("histParam").value;
    const stationId = $("histStation").value || "__all__";
    const rangeKey = state.historyRange || "3M";
    const param = (h.parameters || []).find((p) => p.key === paramKey);
    const ref = (h.coverage && h.coverage.end) || "2026-12-22";
    const cutoff = historyCutoff(ref, rangeKey);
    const cutoffStr = cutoff.toISOString().slice(0, 10);
    const series = historySeriesFor(paramKey, stationId);
    const stationMap = new Map((h.stations || []).map((s) => [s.id, s]));
    const sources = new Set();
    let censored = 0;
    const rows = [];
    series.forEach((s) => {
      sources.add(s.source_label || s.source);
      s.points.forEach((pt) => {
        const ts = String(pt[0]);
        const d = ts.slice(0, 10);
        if (d < cutoffStr) return;
        const val = Number(pt[1]);
        if (!Number.isFinite(val)) return;
        if (pt[2]) censored += 1;
        rows.push({ ts, date: d, val, sid: s.station_id, source: s.source, censored: !!pt[2] });
      });
    });
    rows.sort((a, b) => a.ts.localeCompare(b.ts));
    let points = [];
    let mode = "station";
    if (stationId === "__all__") {
      mode = "all";
      const byDate = new Map();
      rows.forEach((r) => {
        if (!byDate.has(r.date)) byDate.set(r.date, []);
        byDate.get(r.date).push(r.val);
      });
      points = Array.from(byDate.entries()).sort((a, b) => a[0].localeCompare(b[0]))
        .map(([d, vals]) => ({ label: d, value: historyMedian(vals), n: vals.length }));
    } else {
      points = rows.map((r) => ({
        label: r.ts.slice(0, 10), ts: r.ts, value: r.val, n: 1, censored: r.censored
      }));
    }
    const limits = [];
    const plimits = (param && param.limits) || [];
    const nch = plimits.find((l) => /NCh/i.test(l.norm || "") && l.max != null);
    if (nch) limits.push({ value: nch.max, color: "#dc2626", label: `${nch.norm} máx` });
    if (stationId !== "__all__") {
      const st = stationMap.get(stationId);
      const area = st && st.area_ds53;
      const ds = plimits.find((l) => /DS 53/i.test(l.norm || "") && l.max != null && (!area || l.area === area));
      if (ds && ds.max != null && ds.max !== (nch && nch.max)) {
        limits.push({ value: ds.max, color: "#b45309", label: `${ds.norm} ${ds.area || ""} máx`.trim() });
      }
    }
    return {
      param, paramKey, stationId, rangeKey, cutoff: cutoffStr, ref,
      points, rows, sources: Array.from(sources), censored, limits, mode
    };
  }

  function updateWaterHistory() {
    const h = state.waterHistory;
    if (!h || !$("historyChart")) return;
    const d = historyBuildData();
    state.historyData = d;
    const label = (d.param && d.param.label) || d.paramKey || "";
    const unit = (d.param && d.param.unit) || "";
    const vals = d.points.map((p) => p.value).filter((v) => Number.isFinite(v));
    const min = vals.length ? Math.min(...vals) : null;
    const max = vals.length ? Math.max(...vals) : null;
    const med = vals.length ? historyMedian(vals) : null;
    const nStations = d.mode === "all" ? new Set(d.rows.map((r) => r.sid)).size : (d.points.length ? 1 : 0);
    const nOver = d.limits.length ? vals.filter((v) => v > d.limits[0].value).length : 0;
    $("histStats").innerHTML =
      `<div class="hist-stat"><span class="k">Puntos</span><b>${d.points.length}</b><small>${d.mode === "all" ? nStations + " estaciones" : "serie estación"}</small></div>` +
      `<div class="hist-stat"><span class="k">Mínimo</span><b>${min == null ? "—" : fmtNum(min, 4)}</b><small>${esc(unit)}</small></div>` +
      `<div class="hist-stat"><span class="k">Mediana</span><b>${med == null ? "—" : fmtNum(med, 4)}</b><small>${esc(unit)}</small></div>` +
      `<div class="hist-stat"><span class="k">Máximo</span><b>${max == null ? "—" : fmtNum(max, 4)}</b><small>${esc(unit)}</small></div>` +
      `<div class="hist-stat"><span class="k">Sobre límite</span><b>${nOver}</b><small>${d.limits.length ? esc(d.limits[0].label) : "sin límite"}</small></div>`;

    const noteBits = [
      `Rango ${d.rangeKey}: ${d.cutoff} → ${d.ref} (fecha de referencia = última fecha del registro)`,
      `Fuente(s): ${d.sources.length ? d.sources.map(esc).join(" · ") : "sin datos en el rango"}`,
    ];
    if (d.mode === "all") noteBits.push("Vista de cuenca: mediana de las estaciones con muestreo en cada fecha");
    if (d.censored) noteBits.push(`${d.censored} punto(s) censurado(s) = límite de reporte`);
    if (d.limits.length) noteBits.push("Límites: " + d.limits.map((l) => `${l.label} ${fmtNum(l.value, 3)} ${unit}`).join(" · "));
    $("histNote").textContent = noteBits.join(" · ");

    if (state.historyChart) { state.historyChart.destroy(); state.historyChart = null; }
    const canvas = $("historyChart");
    if (!canvas) return;
    const limitPlugin = {
      id: "historyLimitLines",
      afterDatasetsDraw(chart, args, opts) {
        const lines = chart.options.plugins.historyLimitLines || [];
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
    const tooMany = d.points.length > 120;
    state.historyChart = new Chart(canvas, {
      type: "line",
      data: {
        labels: d.points.map((p) => p.label),
        datasets: [{
          label: `${label} (${unit || "valor"})`,
          data: d.points.map((p) => p.value),
          borderColor: "#0b6bcb",
          backgroundColor: "rgba(11,107,203,0.10)",
          borderWidth: 2,
          pointRadius: tooMany ? 0 : 2.5,
          pointHoverRadius: 4,
          tension: 0.2,
          spanGaps: true,
          fill: true
        }]
      },
      options: {
        responsive: true, maintainAspectRatio: false, animation: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { display: false },
          historyLimitLines: d.limits,
          tooltip: {
            callbacks: {
              label: (ctx) => `${label}: ${fmtNum(ctx.parsed.y, 4)} ${unit || ""}`,
              afterLabel: (ctx) => {
                const p = d.points[ctx.dataIndex];
                return p && p.n > 1 ? `Estaciones en la mediana: ${p.n}` : "";
              }
            }
          }
        },
        scales: {
          x: { ticks: { maxTicksLimit: 10, font: { size: 10 } }, grid: { display: false } },
          y: { title: { display: !!unit, text: unit, font: { size: 11 } }, ticks: { font: { size: 10 } } }
        }
      },
      plugins: [limitPlugin]
    });
  }

  function downloadHistoryCsv() {
    const d = state.historyData;
    if (!d || !d.points.length) return;
    const label = (d.param && d.param.label) || d.paramKey;
    const unit = (d.param && d.param.unit) || "";
    const lines = ["parametro,estacion,fecha,valor,unidad,n_estaciones_en_mediana"];
    d.points.forEach((p) => {
      const station = d.stationId === "__all__" ? "mediana_cuenca" : d.stationId;
      lines.push([
        `"${String(label).replace(/"/g, '""')}"`,
        `"${String(station).replace(/"/g, '""')}"`,
        p.ts || p.label, p.value,
        `"${String(unit).replace(/"/g, '""')}"`, p.n || 1
      ].join(","));
    });
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `historico_${d.paramKey.replace(/\s+/g, "_")}_${d.rangeKey}.csv`;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  // ---------------------------------------------------------------------------
  // Hidrología de cuencas y escenarios de derrame (cuenca Maipo-Mapocho)
  // ---------------------------------------------------------------------------
  const HYDRO_SCENARIO_LABEL = {
    p10: "estiaje (p10)", p50: "mediana histórica (p50)", p90: "creciente (p90)"
  };
  const HYDRO_SINUOSITY_NOTE = "v ≈ 0,35·Q^0,4 m/s";

  function renderHydrology(city) {
    const wrap = $("hydroSection");
    if (!wrap) return;
    const h = state.hydrology;
    if (!h || !h.chain || !h.chain.length) { wrap.style.display = "none"; return; }
    wrap.style.display = "";
    const isSantiago = city.id === "santiago";
    $("hydroBody").style.display = isSantiago ? "" : "none";
    $("hydroOther").style.display = isSantiago ? "none" : "block";
    if (!isSantiago) {
      $("hydroOther").innerHTML =
        `El módulo de hidrología y escenarios de derrame está disponible para la cuenca ` +
        `<b>Maipo–Mapocho (Santiago)</b>. Ciudad seleccionada: <b>${esc(city.name)}</b>.`;
      $("hydroStamp").textContent = "Solo Santiago";
      $("hydroStamp").className = "pill nodata";
      return;
    }
    $("hydroOther").style.display = "none";
    if (!state.hydroReady) { initHydroUI(h); state.hydroReady = true; }
    $("hydroStamp").textContent =
      `Cuenca ${h.basin} · actualizado ${fmtChile(h.generated_utc)} (Chile)`;
    $("hydroStamp").className = "pill ok";
    updateSpillSim();
  }

  function initHydroUI(h) {
    const originSel = $("spillOrigin");
    originSel.innerHTML = h.chain.map((n) =>
      `<option value="${esc(n.id)}">${esc(n.short)} — ${n.km} km · ${n.flow_estimated ? "caudal est." : "caudal medido"}</option>`
    ).join("");
    const defaultOrigin = h.chain.some((n) => n.id === "ALM") ? "ALM" : h.chain[0].id;
    originSel.value = defaultOrigin;

    const subSel = $("spillSubstance");
    subSel.innerHTML = h.substances.map((s) =>
      `<option value="${esc(s.key)}">${esc(s.label)} · límite ${s.limit} mg/L (${esc(s.norm)})</option>`
    ).join("");
    subSel.value = h.substances[0].key;
    $("spillLimit").value = h.substances[0].limit;

    $("spillMass").value = h.substances[0].default_mass_kg ?? 100;
    $("spillDuration").value = 24;

    renderHydroProfile(h);
    renderHydroStations(h);
    $("hydroNotes").innerHTML = (h.notes || []).map((n) => `• ${esc(n)}`).join("<br>") +
      `<br>• Fuentes: ${(h.sources || []).map(esc).join(" · ")}`;

    subSel.addEventListener("change", () => {
      const s = h.substances.find((x) => x.key === subSel.value);
      if (!s) return;
      $("spillLimit").value = s.limit;
      if (s.default_mass_kg != null && !$("spillMass").dataset.touched) {
        $("spillMass").value = s.default_mass_kg;
      }
      updateSpillSim();
    });
    $("spillMass").addEventListener("input", () => { $("spillMass").dataset.touched = "1"; });
    ["spillOrigin", "spillMass", "spillDuration", "spillScenario", "spillLimit"]
      .forEach((id) => {
        const el = $(id);
        el.addEventListener("input", updateSpillSim);
        el.addEventListener("change", updateSpillSim);
      });
  }

  function renderHydroProfile(h) {
    const chain = h.chain;
    const W = 900, H = 280, padL = 52, padR = 18, padT = 22, padB = 40;
    const maxKm = Math.max(...chain.map((n) => n.km), 1);
    const elevs = chain.map((n, i) => n.elev_m != null ? n.elev_m : (chain[i - 1]?.elev_m ?? 0));
    const minE = Math.min(...elevs), maxE = Math.max(...elevs);
    const loE = Math.floor((minE - 100) / 200) * 200;
    const hiE = Math.ceil((maxE + 100) / 200) * 200;
    const x = (km) => padL + (km / maxKm) * (W - padL - padR);
    const y = (e) => padT + (1 - (e - loE) / Math.max(1, hiE - loE)) * (H - padT - padB);
    const pts = chain.map((n, i) => [x(n.km), y(elevs[i])]);
    const line = pts.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + "," + p[1].toFixed(1)).join(" ");
    const area = line + ` L${x(maxKm).toFixed(1)},${(H - padB).toFixed(1)} L${x(0).toFixed(1)},${(H - padB).toFixed(1)} Z`;

    let ticks = "";
    for (let e = loE; e <= hiE; e += 200) {
      ticks += `<line x1="${padL}" y1="${y(e).toFixed(1)}" x2="${W - padR}" y2="${y(e).toFixed(1)}" stroke="#eef2f7" />` +
        `<text x="${padL - 6}" y="${(y(e) + 3).toFixed(1)}" text-anchor="end" font-size="9.5" fill="#94a3b8">${e}</text>`;
    }
    let xTicks = "";
    const stepKm = maxKm > 80 ? 20 : 10;
    for (let km = 0; km <= maxKm; km += stepKm) {
      xTicks += `<text x="${x(km).toFixed(1)}" y="${H - padB + 16}" text-anchor="middle" font-size="9.5" fill="#94a3b8">${km} km</text>`;
    }
    const iLht = chain.findIndex((n) => n.id === "LHT");
    const iZan = chain.findIndex((n) => n.id === "ZAN");
    let urban = "";
    if (iLht >= 0 && iZan > iLht) {
      const x1 = x(chain[iLht].km), x2 = x(chain[iZan].km);
      urban = `<rect x="${x1.toFixed(1)}" y="${padT}" width="${(x2 - x1).toFixed(1)}" height="${(H - padT - padB).toFixed(1)}" fill="rgba(11,107,203,0.07)" />` +
        `<text x="${((x1 + x2) / 2).toFixed(1)}" y="${padT + 12}" text-anchor="middle" font-size="9.5" fill="#0b6bcb" font-weight="700">Santiago urbano (aprox.)</text>`;
    }
    const nodes = chain.map((n, i) => {
      const [px, py] = pts[i];
      return `<g class="node" data-node="${esc(n.id)}">` +
        `<circle cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" r="9" fill="#0b6bcb" stroke="#fff" stroke-width="2" />` +
        `<text x="${px.toFixed(1)}" y="${(py + 3.2).toFixed(1)}" text-anchor="middle" font-size="9" font-weight="800" fill="#fff">${i + 1}</text>` +
        `<title>${esc(n.label)} · ${n.km} km · ${elevs[i]} m · caudal p50 ${n.p50} m³/s (${n.flow_estimated ? "estimado" : "medido"})</title>` +
        `</g>`;
    }).join("");
    $("hydroProfile").innerHTML =
      `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Perfil longitudinal de estaciones de la cuenca Maipo-Mapocho">` +
      ticks + urban +
      `<path d="${area}" fill="rgba(11,107,203,0.10)" />` +
      `<path d="${line}" fill="none" stroke="#0b6bcb" stroke-width="2.2" stroke-linejoin="round" />` +
      nodes + xTicks +
      `<text x="${padL}" y="${H - 6}" font-size="9.5" fill="#94a3b8">Aguas arriba</text>` +
      `<text x="${W - padR}" y="${H - 6}" text-anchor="end" font-size="9.5" fill="#94a3b8">Aguas abajo (hacia Río Maipo)</text>` +
      `</svg>`;

    $("hydroLegend").innerHTML = chain.map((n, i) =>
      `<button type="button" data-node="${esc(n.id)}">${i + 1} · ${esc(n.short)}</button>`
    ).join("");
    const choose = (id) => {
      $("spillOrigin").value = id;
      syncHydroOriginButtons();
      updateSpillSim();
    };
    $("hydroProfile").querySelectorAll(".node").forEach((el) =>
      el.addEventListener("click", () => choose(el.dataset.node)));
    $("hydroLegend").querySelectorAll("button").forEach((el) =>
      el.addEventListener("click", () => choose(el.dataset.node)));
    syncHydroOriginButtons();
  }

  function syncHydroOriginButtons() {
    const cur = $("spillOrigin").value;
    document.querySelectorAll("#hydroLegend button").forEach((b) =>
      b.classList.toggle("active", b.dataset.node === cur));
  }

  function sparklineSvg(pts) {
    const vals = (pts || []).map((p) => Number(p[1])).filter((v) => !Number.isNaN(v));
    if (vals.length < 2) return `<span style="color:#94a3b8">—</span>`;
    const w = 72, h = 18, min = Math.min(...vals), max = Math.max(...vals);
    const span = max - min || 1;
    const d = vals.map((v, i) =>
      `${((i / (vals.length - 1)) * w).toFixed(1)},${(h - 2 - ((v - min) / span) * (h - 4)).toFixed(1)}`
    ).join(" ");
    return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true">` +
      `<polyline points="${d}" fill="none" stroke="#0b6bcb" stroke-width="1.4" /></svg>`;
  }

  function renderHydroStations(h) {
    const rows = (h.stations || []).map((s) => `<tr>
      <td>${esc(s.name)}<div style="font-size:10px;color:#94a3b8">${esc(s.id)}</div></td>
      <td>${s.elev_m != null ? Math.round(s.elev_m) : "—"}</td>
      <td>${fmtNum(s.p10, 2)} / <b>${fmtNum(s.p50, 2)}</b> / ${fmtNum(s.p90, 2)}</td>
      <td>${s.rain30 != null ? fmtNum(s.rain30, 1) : "—"}</td>
      <td>${esc(s.last_date || "—")}</td>
      <td>${sparklineSvg(s.spark)}</td>
    </tr>`).join("");
    $("hydroStations").innerHTML =
      `<thead><tr><th>Estación de caudal</th><th>Elev. m</th>` +
      `<th>Caudal p10 / p50 / p90 (m³/s)</th><th>Lluvia 30 d (mm)</th>` +
      `<th>Última</th><th>Serie 60 d</th></tr></thead><tbody>${rows}</tbody>`;
  }

  function updateSpillSim() {
    const h = state.hydrology;
    if (!h || !h.chain) return;
    syncHydroOriginButtons();
    const originId = $("spillOrigin").value;
    const originIdx = Math.max(0, h.chain.findIndex((n) => n.id === originId));
    const subKey = $("spillSubstance").value;
    const sub = (h.substances || []).find((s) => s.key === subKey) || h.substances[0];
    const scenario = $("spillScenario").value;
    const massKg = parseFloat($("spillMass").value) || 0;
    const durH = parseFloat($("spillDuration").value) || 0;
    const limit = parseFloat($("spillLimit").value) || sub.limit;
    if (massKg <= 0 || durH <= 0) {
      $("spillSummary").textContent = "Ingresa masa y duración positivas para simular el derrame.";
      $("spillTable").innerHTML = "";
      return;
    }
    const rows = [];
    let travelH = 0;
    let prevNode = null, prevQ = null;
    h.chain.slice(originIdx).forEach((node) => {
      const Q = node[scenario] ?? node.p50;
      if (Q == null || Q <= 0) return;
      if (prevNode) {
        const distKm = Math.max(0, node.km - prevNode.km);
        const qAvg = (prevQ + Q) / 2;
        const v = 0.35 * Math.pow(qAvg, 0.4); // m/s (aprox.)
        const kmh = Math.max(0.2, v * 3.6);
        travelH += distKm / kmh;
      }
      const cAdded = massKg / (3.6 * Q * durH); // mg/L
      const ratio = cAdded / limit;
      const sev = ratio >= 1 ? "alert" : ratio >= 0.5 ? "watch" : "ok";
      rows.push({ node, Q, travelH, cAdded, ratio, sev });
      prevNode = node; prevQ = Q;
    });
    const o = h.chain[originIdx];
    const Qo = o[scenario] ?? o.p50;
    $("spillSummary").innerHTML =
      `Derrame de <b>${fmtNum(massKg, 1)} kg</b> de <b>${esc(sub.label)}</b> durante ` +
      `<b>${fmtNum(durH, 1)} h</b> en <b>${esc(o.label)}</b> · escenario ` +
      `<b>${esc(HYDRO_SCENARIO_LABEL[scenario] || scenario)}</b> · caudal en el punto ` +
      `<b>${fmtNum(Qo, 2)} m³/s</b> ${o.flow_estimated ? "(estimado)" : "(histórico DGA)"} · ` +
      `límite <b>${fmtNum(limit, 3)} mg/L</b> (${esc(sub.norm)}).`;

    $("spillTable").innerHTML =
      `<thead><tr><th>Estación / nodo</th><th>km</th><th>Q (m³/s)</th>` +
      `<th>Llegada (h)</th><th>C añadida (mg/L)</th><th>×límite</th><th>Nivel</th></tr></thead><tbody>` +
      rows.map((r) => {
        const label = `${esc(r.node.short)}${r.node.flow_estimated ? " <span style='color:#94a3b8'>(est.)</span>" : ""}`;
        const pill = r.sev === "alert" ? "Alerta" : r.sev === "watch" ? "Vigilancia" : "Bajo";
        return `<tr class="${r.sev === "alert" ? "row-alert" : ""}">
          <td>${label}</td>
          <td>${fmtNum(r.node.km, 1)}</td>
          <td>${fmtNum(r.Q, 2)}</td>
          <td>${r.travelH < 0.1 ? "0" : fmtNum(r.travelH, 1)}</td>
          <td><b>${fmtNum(r.cAdded, 3)}</b></td>
          <td>${r.ratio >= 0.01 ? "×" + fmtNum(r.ratio, 2) : "<0,01"}</td>
          <td><span class="hydro-pill ${r.sev}">${pill}</span></td>
        </tr>`;
      }).join("") + `</tbody>`;

    $("spillNote").innerHTML =
      `Fórmula: C añadida (mg/L) = M(kg) / (3,6 × Q(m³/s) × duración(h)). ` +
      `Tiempo de viaje acumulado con ${HYDRO_SINUOSITY_NOTE} y distancia aproximada (línea recta × 1,3). ` +
      `No incluye decaimiento, adsorción, sedimentación ni concentración basal; el tramo urbano ` +
      `«Santiago centro» es un punto aproximado.`;
  }

  init();
})();