/* Tablero Cosechas — impacto de la minería en la inocuidad de cosechas (Valle Central). */
const nf = new Intl.NumberFormat('es-CL', { maximumFractionDigits: 0 });
const nf1 = new Intl.NumberFormat('es-CL', { maximumFractionDigits: 1 });
const nf2 = new Intl.NumberFormat('es-CL', { maximumFractionDigits: 2 });

const state = { cultivos: null, agua: null, normativa: null, cuencas: null, red: null, humedales: null };
let map, layers = {}, comunaLayer = null;
const CUENCA_NOMBRE = {
  '054': 'Río Aconcagua',
  '057': 'Río Maipo-Mapocho',
  '060': 'Río Rapel (Cachapoal)',
};
const HORTALIZA_ICON = {
  cebolla: '🧅', zapallo: '🎃', tomate: '🍅', ajo: '🧄', choclo: '🌽',
  lechuga: '🥬', brocoli: '🥦', melon: '🍈', sandia: '🍉', poroto_gra: '🫘',
  coliflor: '🥦', haba: '🫛', repollo: '🥬', betarraga: '🫜', zanahoria: '🥕',
  papa: '🥔', pimiento: '🫑', pepino: '🥒', berenjena: '🍆', alcachofa: '🌿',
  espinaca: '🥬', apio: '🥬', acelga: '🥬', arveja: '🫛', quinoa: '🌾',
};
function iconoHortaliza(k) {
  const key = String(k || '').toLowerCase().replace(/\s+/g, '_');
  return HORTALIZA_ICON[key] || HORTALIZA_ICON[key.split('_')[0]] || '🌱';
}

const HUM_FILES = {
  '054': 'data/humedales_054.geojson',
  '057': 'data/humedales_057.geojson',
  '060': 'data/humedales_060.geojson',
};
const HUM_COLOR = {
  'Artificiales': '#0891b2',
  'Continentales': '#0d9488',
  'Marinos y Costeros': '#38bdf8',
  'Sin clasificar': '#94a3b8',
};

/* ---------- utilidades ---------- */
function colorEscala(t) {
  // t ∈ [0,1] -> amarillo (#fef08a) → naranjo (#fb923c) → rojo (#b91c1c)
  t = Math.max(0, Math.min(1, t));
  const stops = [
    [254, 240, 138], [251, 146, 60], [185, 28, 28],
  ];
  const seg = t < 0.5 ? 0 : 1;
  const u = t < 0.5 ? t / 0.5 : (t - 0.5) / 0.5;
  const a = stops[seg], b = stops[seg + 1];
  const c = a.map((v, i) => Math.round(v + (b[i] - v) * u));
  return `rgb(${c[0]},${c[1]},${c[2]})`;
}

function pointInPolygon(lon, lat, ring) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const xi = ring[i][0], yi = ring[i][1], xj = ring[j][0], yj = ring[j][1];
    const hit = ((yi > lat) !== (yj > lat)) &&
      (lon < (xj - xi) * (lat - yi) / (yj - yi + 1e-12) + xi);
    if (hit) inside = !inside;
  }
  return inside;
}

function cuencaDe(lon, lat) {
  if (!state.cuencas || lon == null || lat == null) return null;
  for (const ft of state.cuencas.features) {
    if (ft.properties.level !== 'cuenca') continue;
    const g = ft.geometry;
    const polys = g.type === 'Polygon' ? [g.coordinates] : g.coordinates;
    for (const poly of polys) {
      if (poly[0] && pointInPolygon(lon, lat, poly[0])) return ft.properties;
    }
  }
  return null;
}

function getCuencaCode(comuna) {
  const c = cuencaDe(comuna.lon, comuna.lat);
  return c ? c.code : null;
}

/* ---------- carga de datos ---------- */
async function loadJSON(url) {
  const r = await fetch(url, { cache: 'no-store' });
  if (!r.ok) throw new Error(`${url}: ${r.status}`);
  return r.json();
}

/* ---------- mapa ---------- */
function initMap() {
  map = L.map('map', { preferCanvas: true, zoomControl: true })
    .setView([-33.55, -70.95], 8);
  if (window.OpenWAQ) window.OpenWAQ.addCitySearch(map);
  L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}', {
    maxZoom: 19,
    maxNativeZoom: 16,
    attribution: 'Tiles &copy; Esri &mdash; Esri, HERE, Garmin, &copy; OpenStreetMap contributors',
  }).addTo(map);
  L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}', {
    maxZoom: 19,
    maxNativeZoom: 16,
    attribution: '',
  }).addTo(map);
  L.control.scale({ imperial: false }).addTo(map);
}

function buildCuencas() {
  const group = L.layerGroup();
  L.geoJSON(state.cuencas, {
    style: (ft) => ({
      color: ft.properties.level === 'cuenca' ? '#0f766e' : '#94a3b8',
      weight: ft.properties.level === 'cuenca' ? 2 : 1,
      dashArray: ft.properties.level === 'cuenca' ? null : '4 4',
      fillOpacity: 0.03,
      fillColor: '#0f766e',
    }),
    onEachFeature: (ft, layer) => {
      const p = ft.properties;
      layer.bindTooltip(
        `<b>${p.name}</b><br>${p.level} · ${p.code} · ${nf.format(p.area_km2)} km²`, { sticky: true });
    },
  }).addTo(group);
  layers.cuencas = group;
  group.addTo(map);
}

function buildComunas() {
  const comunas = state.cultivos.comunas;
  const maxR = Math.max(...comunas.map(c => c.riesgo_ponderado_ha || 0));
  const group = L.layerGroup();
  for (const com of comunas) {
    if (!com.rings || !com.rings.length) continue;
    const t = Math.sqrt((com.riesgo_ponderado_ha || 0) / maxR);
    const poly = L.polygon(com.rings.map(r => r.map(p => [p[1], p[0]])), {
      color: '#475569', weight: 0.6, opacity: 0.55,
      fillColor: colorEscala(t), fillOpacity: 0.55,
    });
    poly.bindTooltip(
      `<b>${com.comuna}</b> (${com.region})<br>` +
      `Hortalizas ${nf.format(com.ha_hortalizas)} ha · riesgo alto ${nf.format(com.ha_alto)} ha ` +
      `(${nf.format((com.share_alto || 0) * 100)}%)` +
      (com.ha_riego ? `<br>Bajo riego ${nf.format(com.ha_riego)} ha` : ''),
      { sticky: true });
    poly.on('click', () => {
      showComunaDetail(com);
      setTab('cultivos');
    });
    poly.addTo(group);
  }
  layers.comunas = group;
  comunaLayer = group;
  group.addTo(map);
}

function buildEstaciones() {
  // Catálogo DGA (puntos pequeños)
  const catGroup = L.layerGroup();
  const cat = state.agua.catalogo_dga || [];
  const catCanvas = L.canvas({ padding: 0.5 });
  for (const s of cat) {
    if (s.lat == null || s.lon == null) continue;
    L.circleMarker([s.lat, s.lon], {
      renderer: catCanvas, radius: 3, color: '#334155', weight: 0.6,
      fillColor: '#64748b', fillOpacity: 0.65,
    }).bindTooltip(
      `<b>${s.nombre}</b><br>${s.cuenca} · ${s.comuna || ''}<br>` +
      `${s.tipo || ''} · ${s.cod_bna || ''}`, { sticky: true }).addTo(catGroup);
  }
  // Red DGA 2020-2025 con resumen NCh 1333
  for (const s of (state.agua.red_dga_2020_2025 || [])) {
    if (s.lat == null || s.lon == null) continue;
    L.circleMarker([s.lat, s.lon], {
      radius: 6, color: '#fff', weight: 1.5,
      fillColor: s.supera_nch ? '#f59e0b' : '#0ea5e9', fillOpacity: 0.9,
    }).bindTooltip(
      `<b>${s.nombre}</b><br>DGA 2020–2025 · ${s.n_muestras} muestras<br>` +
      `Máx. ratio NCh 1333: <b>${nf1.format(s.max_ratio)}×</b> (${s.peor_parametro || '—'})` +
      (s.supera_nch ? '<br><span style="color:#b45309">Supera NCh 1333</span>' : ''),
      { sticky: true }).addTo(catGroup);
  }
  layers.dga = catGroup;
  catGroup.addTo(map);

  // Superaciones SMA 2026 (ventana reciente)
  const evGroup = L.layerGroup();
  for (const s of (state.agua.superaciones_por_estacion || [])) {
    if (s.lat == null || s.lon == null) continue;
    const r = 6 + 3.4 * Math.log10(Math.max(1, s.max_times_limit));
    L.circleMarker([s.lat, s.lon], {
      radius: Math.min(26, r), color: '#7f1d1d', weight: 1.4,
      fillColor: '#dc2626', fillOpacity: 0.62,
    }).bindPopup(
      `<b>${s.station}</b><br>Fuente: ${s.source}<br>` +
      `Superaciones (14–20 dic 2026): <b>${s.n_excedencias}</b><br>` +
      `Peor: ${s.peor_parametro} = ${nf2.format(s.peor_valor)} mg/L ` +
      `(límite ${s.peor_limite} mg/L) → <b>${nf.format(s.max_times_limit)}×</b><br>` +
      `Fecha: ${(s.peor_fecha || '').replace('T', ' ')}`).addTo(evGroup);
  }
  layers.evento = evGroup;
  evGroup.addTo(map);
}

function loadRedRiego() {
  if (state.red) { layers.red.addTo(map); return; }
  const btn = document.getElementById('chkRed');
  if (btn) btn.disabled = true;
  const group = L.layerGroup();
  const canvas = L.canvas({ padding: 0.4 });
  loadJSON('data/red_riego.json').then((red) => {
    state.red = red;
    const lineGroup = L.layerGroup();
    for (const c of red.canales) {
      if (!c.c || c.c.length < 2) continue;
      L.polyline(c.c.map(p => [p[1], p[0]]), {
        renderer: canvas, color: '#2563eb', weight: 1, opacity: 0.55,
      }).bindTooltip(c.n || 'Canal de riego', { sticky: true }).addTo(lineGroup);
    }
    lineGroup.addTo(group);
    const bocCanvas = L.canvas({ padding: 0.4 });
    for (const b of red.bocatomas) {
      L.circleMarker([b[1], b[0]], {
        renderer: bocCanvas, radius: 2.5, color: '#1d4ed8', weight: 0.4,
        fillColor: '#3b82f6', fillOpacity: 0.8,
      }).bindTooltip(`Bocatoma: ${b[2] || '—'} (${b[3] || ''})`, { sticky: true }).addTo(group);
    }
    layers.red = group;
    group.addTo(map);
    if (btn) btn.disabled = false;
  }).catch((err) => {
    console.error(err);
    if (btn) { btn.checked = false; btn.disabled = false; }
  });
}

/* ---------- Humedales (capa opcional) ---------- */
function loadHumedalesCuenca(code, checkbox) {
  const key = `hum_${code}`;
  if (!checkbox.checked) {
    if (layers[key]) map.removeLayer(layers[key]);
    return;
  }
  if (layers[key]) {
    layers[key].addTo(map);
    return;
  }
  checkbox.disabled = true;
  loadJSON(HUM_FILES[code]).then((fc) => {
    const group = L.layerGroup();
    L.geoJSON(fc, {
      style: (ft) => {
        const tipo = (ft.properties || {}).t || 'Sin clasificar';
        return {
          color: '#0f766e', weight: 0.35, opacity: 0.45,
          fillColor: HUM_COLOR[tipo] || '#94a3b8', fillOpacity: 0.5,
        };
      },
      onEachFeature: (ft, layer) => {
        const p = ft.properties || {};
        layer.bindTooltip(
          `<b>${p.n || 'Humedal'}</b><br>${p.t || 'Sin clasificar'} · ${nf1.format(p.ha || 0)} ha` +
          (p.s ? `<br>${p.s}` : '') +
          (p.cod ? `<br>Código ${p.cod}` : ''),
          { sticky: true });
      },
    }).addTo(group);
    layers[key] = group;
    if (checkbox.checked) group.addTo(map);
    checkbox.disabled = false;
  }).catch((err) => {
    console.error(err);
    checkbox.checked = false;
    checkbox.disabled = false;
  });
}

function loadHumedalesUrbanos(checkbox) {
  if (!checkbox.checked) {
    if (layers.hum_urbanos) map.removeLayer(layers.hum_urbanos);
    return;
  }
  if (layers.hum_urbanos) {
    layers.hum_urbanos.addTo(map);
    return;
  }
  checkbox.disabled = true;
  loadJSON('data/humedales_urbanos.geojson').then((fc) => {
    const group = L.layerGroup();
    L.geoJSON(fc, {
      style: () => ({
        color: '#6d28d9', weight: 1.1, opacity: 0.8,
        fillColor: '#7c3aed', fillOpacity: 0.3,
      }),
      onEachFeature: (ft, layer) => {
        const p = ft.properties || {};
        layer.bindTooltip(
          `<b>${p.n || 'Humedal urbano'}</b><br>${p.com || ''} · ${nf1.format(p.ha || 0)} ha` +
          (p.res ? `<br>${p.res}` : ''),
          { sticky: true });
      },
    }).addTo(group);
    layers.hum_urbanos = group;
    if (checkbox.checked) group.addTo(map);
    checkbox.disabled = false;
  }).catch((err) => {
    console.error(err);
    checkbox.checked = false;
    checkbox.disabled = false;
  });
}

/* ---------- KPIs ---------- */
function fillKPIs() {
  const r = state.cultivos.resumen;
  const total = r.ha_hortalizas || 0;
  document.getElementById('kpiHa').textContent = `${nf.format(total)} ha`;
  document.getElementById('kpiHaSub').textContent =
    `Censo Agropecuario 2021 · ${r.comunas} comunas`;
  document.getElementById('kpiAlto').textContent = `${nf.format(r.ha_alto)} ha`;
  document.getElementById('kpiAltoSub').textContent =
    `${nf.format(total ? r.ha_alto / total * 100 : 0)}% del total · hoja/raíz/bulbo`;
  document.getElementById('kpiComunas').textContent = nf.format(r.comunas);
  document.getElementById('kpiEst').textContent =
    nf.format((state.agua.catalogo_dga || []).length);
  const peor = (state.agua.superaciones_por_estacion || [])[0];
  if (peor) {
    document.getElementById('kpiMax').textContent = `${nf.format(peor.max_times_limit)}×`;
    document.getElementById('kpiMaxSub').textContent =
      `${peor.peor_parametro} · ${peor.station.slice(0, 34)}`;
  }
  const hum = state.humedales;
  if (hum && hum.total) {
    document.getElementById('kpiHum').textContent = `${nf.format(hum.total.area_ha)} ha`;
    document.getElementById('kpiHumSub').textContent =
      `${nf.format(hum.total.n)} polígonos · ${hum.by_basin.length} cuencas`;
  }
  const g = state.cultivos.generated_utc || '';
  document.getElementById('syncInfo').innerHTML =
    `Actualizado ${g.slice(0, 10)}<br>cultivos ${state.cultivos.year} · agua ${(state.agua.ventana_superaciones || {}).fin || ''}`;
}

/* ---------- pestañas ---------- */
let activeTab = 'cultivos';
function setTab(name) {
  activeTab = name;
  document.querySelectorAll('.tab').forEach(b =>
    b.classList.toggle('active', b.dataset.tab === name));
  renderTab();
}

function renderTab() {
  const body = document.getElementById('tabBody');
  if (activeTab === 'cultivos') return renderCultivos(body);
  if (activeTab === 'agua') return renderAgua(body);
  if (activeTab === 'humedales') return renderHumedales(body);
  if (activeTab === 'normativa') return renderNormativa(body);
  return renderMetodo(body);
}

function showComunaDetail(com) {
  const cu = cuencaDe(com.lon, com.lat);
  const box = document.getElementById('comunaDetail');
  if (!box) return;
  box.style.display = 'block';
  const top = (com.top_especies || []).map(e =>
    `${e.especie} (${nf1.format(e.ha)} ha)`).join(' · ');
  box.innerHTML = `
    <h4>${com.comuna} · ${com.region}</h4>
    <div class="kv">
      <span>Cuenca</span><span>${cu ? cu.name : 'Fuera de las 3 cuencas (costera)'}</span>
      <span>Hortalizas 2021</span><span>${nf.format(com.ha_hortalizas)} ha</span>
      <span>Riesgo alto (hoja/raíz/bulbo)</span><span>${nf.format(com.ha_alto)} ha (${nf.format((com.share_alto || 0) * 100)}%)</span>
      <span>Riesgo medio / bajo</span><span>${nf.format(com.ha_medio)} / ${nf.format(com.ha_bajo)} ha</span>
      <span>Riesgo ponderado</span><span>${nf1.format(com.riesgo_ponderado_ha)} ha-eq</span>
      <span>Superficie bajo riego 2021</span><span>${com.ha_riego != null ? nf.format(com.ha_riego) + ' ha' : '—'}</span>
    </div>
    <p class="note" style="margin-top:6px">Principales especies: ${top || '—'}</p>`;
  if (com.lat != null) map.setView([com.lat, com.lon], Math.max(map.getZoom(), 10));
}

function renderCultivos(body) {
  const d = state.cultivos;
  const comunas = d.comunas.slice();
  const rows = comunas.map(c => {
    const cu = cuencaDe(c.lon, c.lat);
    return { ...c, cuenca: cu ? cu.name : 'Costera (fuera)' };
  });
  const topEsp = Object.entries(d.especies_totales_ha || {}).slice(0, 12);
  const maxEsp = topEsp.length ? topEsp[0][1] : 1;

  body.innerHTML = `
    <div class="detail" id="comunaDetail"></div>
    <h3>Resumen</h3>
    <p>El Catastro Hortícola 2021 registra <b>${nf.format(d.resumen.ha_hortalizas)} ha</b>
    en ${d.resumen.comunas} comunas de Valparaíso, Metropolitana y O'Higgins.
    <b>${nf.format(d.resumen.ha_alto)} ha</b> corresponden a especies de hoja, raíz o bulbo
    (mayor probabilidad de acumular metales y contacto con suelo/agua de riego).</p>
    <h3>Especies con más superficie (ha, 3 regiones)</h3>
    ${topEsp.map(([k, v]) => `
      <div class="bar-row">
        <span class="lbl" title="${k}">${k.replace(/_/g, ' ')}</span>
        <span class="track"><span class="fill" style="width:${(v / maxEsp * 100).toFixed(1)}%"></span></span>
        <span class="ico" aria-hidden="true">${iconoHortaliza(k)}</span>
        <span class="val">${nf.format(v)} ha</span>
      </div>`).join('')}
    <h3>Comunas priorizadas por riesgo hortícola</h3>
    <table class="data">
      <thead><tr>
        <th>Comuna</th><th>Región</th><th>Cuenca</th>
        <th class="num">Hort. ha</th><th class="num">Alto ha</th>
        <th class="num">% alto</th><th class="num">Riego ha</th>
      </tr></thead>
      <tbody>
      ${rows.map((c, i) => `
        <tr class="clickable" data-i="${i}">
          <td><b>${c.comuna}</b></td><td>${c.region}</td><td>${c.cuenca}</td>
          <td class="num">${nf.format(c.ha_hortalizas)}</td>
          <td class="num">${nf.format(c.ha_alto)}</td>
          <td class="num"><span class="pill ${c.share_alto >= 0.6 ? 'alto' : c.share_alto >= 0.3 ? 'medio' : 'bajo'}">${nf.format((c.share_alto || 0) * 100)}%</span></td>
          <td class="num">${c.ha_riego != null ? nf.format(c.ha_riego) : '—'}</td>
        </tr>`).join('')}
      </tbody>
    </table>
    <p class="note" style="margin-top:8px">Clic en una comuna para ubicarla en el mapa.
    La superficie es municipal (censo), no de predios individuales; úsese como priorización,
    no como diagnóstico predial.</p>`;
  body.querySelectorAll('tr.clickable').forEach(tr => {
    tr.addEventListener('click', () => {
      const c = rows[Number(tr.dataset.i)];
      showComunaDetail(c);
    });
  });
}

function renderAgua(body) {
  const d = state.agua;
  const ev = d.superaciones_por_estacion || [];
  const par = d.superaciones_por_parametro || [];
  const red = d.red_dga_2020_2025 || [];
  const catByCuenca = {};
  for (const s of (d.catalogo_dga || [])) {
    catByCuenca[s.cuenca] = (catByCuenca[s.cuenca] || 0) + 1;
  }
  body.innerHTML = `
    <h3>Ventana de superaciones ${d.ventana_superaciones.inicio || ''} → ${d.ventana_superaciones.fin || ''}</h3>
    <p>${nf.format(d.ventana_superaciones.n_items)} resultados de laboratorio sobre el límite
    NCh 1333 en <b>${ev.length} estaciones</b> (registro de fiscalización SMA 2026 del episodio
    Los Bronces / Estero San Francisco–Mapocho y red DGA).</p>
    <h3>Estaciones con mayores excedencias</h3>
    <table class="data">
      <thead><tr><th>Estación</th><th>Fuente</th><th>Parámetro</th>
        <th class="num">Valor (mg/L)</th><th class="num">Veces límite</th><th class="num">N</th></tr></thead>
      <tbody>${ev.map(s => `
        <tr>
          <td>${s.station}</td><td>${s.source || ''}</td>
          <td>${s.peor_parametro || '—'}</td>
          <td class="num">${s.peor_valor != null ? nf2.format(s.peor_valor) : '—'}</td>
          <td class="num"><span class="pill ${s.max_times_limit >= 10 ? 'alert' : 'medio'}">${nf.format(s.max_times_limit)}×</span></td>
          <td class="num">${s.n_excedencias}</td>
        </tr>`).join('')}</tbody>
    </table>
    <h3>Superaciones por parámetro</h3>
    <table class="data">
      <thead><tr><th>Parámetro</th><th class="num">N.º superaciones</th><th class="num">Máx. veces límite</th></tr></thead>
      <tbody>${par.map(p => `
        <tr><td>${p.parametro}</td><td class="num">${p.n}</td>
        <td class="num">${nf.format(p.max_times)}×</td></tr>`).join('')}</tbody>
    </table>
    <h3>Red DGA 2020–2025 (muestreo nacional)</h3>
    <table class="data">
      <thead><tr><th>Estación</th><th class="num">Muestras</th><th>Peor parámetro</th>
        <th class="num">Máx. ratio NCh 1333</th><th>Estado</th></tr></thead>
      <tbody>${red.map(s => `
        <tr>
          <td>${s.nombre}</td><td class="num">${s.n_muestras}</td>
          <td>${s.peor_parametro || '—'}</td>
          <td class="num">${nf1.format(s.max_ratio)}×</td>
          <td>${s.supera_nch ? '<span class="pill alert">supera</span>' : '<span class="pill ok">bajo límite</span>'}</td>
        </tr>`).join('')}</tbody>
    </table>
    <h3>Catálogo DGA disponible por cuenca</h3>
    <table class="data"><tbody>
      ${Object.entries(catByCuenca).map(([k, v]) =>
        `<tr><td>${k}</td><td class="num">${v} estaciones</td></tr>`).join('')}
    </tbody></table>
    <p class="note" style="margin-top:8px">La química de laboratorio abierta y reciente se concentra
    en la cuenca del Maipo–Mapocho (episodio 2026 y serie DGA 2020–2025). Para Aconcagua y Cachapoal
    hoy solo existe catálogo de estaciones; no hay resultados químicos abiertos descargables por script.</p>`;
}

function renderHumedales(body) {
  const d = state.humedales;
  if (!d || !d.total) {
    body.innerHTML = '<p class="note">No hay datos de humedales disponibles.</p>';
    return;
  }
  const t = d.total;
  const fmtHa = (v) => `${v >= 100 ? nf.format(v) : nf1.format(v || 0)} ha`;
  const typeMax = Math.max(...(d.by_type || []).map(x => x.area_ha || 0), 1);
  const topMax = Math.max(
    ...(d.by_basin || []).flatMap(b => (b.top || []).map(x => x.area_ha || 0)), 1);
  const typesHtml = (d.by_type || []).map(x => `
    <div class="bar-row">
      <span class="lbl" title="${x.tipo}">${x.tipo}</span>
      <span class="track"><span class="fill" style="width:${((x.area_ha || 0) / typeMax * 100).toFixed(1)}%;background:${x.color}"></span></span>
      <span class="val">${fmtHa(x.area_ha || 0)}</span>
    </div>`).join('');
  const basinTopHtml = (d.by_basin || []).map(b => `
    <h4 style="margin:12px 0 4px;font-size:12.5px;color:var(--brand-dark)">${b.cuenca}</h4>
    ${(b.top || []).slice(0, 6).map(x => `
      <div class="bar-row">
        <span class="lbl" title="${x.nombre}">${x.nombre}</span>
        <span class="track"><span class="fill" style="width:${((x.area_ha || 0) / topMax * 100).toFixed(1)}%"></span></span>
        <span class="val">${fmtHa(x.area_ha || 0)}</span>
      </div>`).join('')}
  `).join('');
  const urbanTop = ((d.urbanos_declarados || {}).top || []).slice(0, 12);
  const urbanRows = urbanTop.map(u => `
    <tr>
      <td>${u.nombre}</td>
      <td>${u.cuenca}</td>
      <td>${u.comuna || '—'}</td>
      <td class="num">${fmtHa(u.ha || 0)}</td>
      <td>${u.resolucion || '—'}</td>
    </tr>`).join('');

  body.innerHTML = `
    <h3>Inventario Nacional de Humedales (MMA) · 3 cuencas</h3>
    <p>El inventario oficial registra <b>${nf.format(t.n)} polígonos</b> de humedales en
    Aconcagua, Maipo-Mapocho y Cachapoal, con una superficie total de
    <b>${nf.format(t.area_ha)} ha</b> (${nf1.format(t.area_km2)} km²). La capa es de polígonos
    y entrega el campo <code>HECTAREAS</code>; por eso la estadística es de superficie total
    (no de longitud de cauce).</p>
    <p class="note">${nf.format(t.sin_info_n)} polígonos (${nf.format(t.sin_info_area_ha)} ha)
    aparecen como “Sin Información” en la fuente; ${nf.format(t.named_area_ha)} ha tienen un
    sistema nombrado. ${nf.format(t.urban_area_ha)} ha están dentro de límite urbano según el
    inventario.</p>
    <h3>Superficie por cuenca</h3>
    <table class="data">
      <thead><tr><th>Cuenca</th><th class="num">Polígonos</th><th class="num">Superficie ha</th>
        <th class="num">% de la cuenca</th><th class="num">Urbanos declarados</th></tr></thead>
      <tbody>
      ${(d.by_basin || []).map(b => `
        <tr>
          <td><b>${b.cuenca}</b>${b.basin_area_km2 ? `<br><span class="note">${nf.format(b.basin_area_km2)} km² de cuenca</span>` : ''}</td>
          <td class="num">${nf.format(b.n)}</td>
          <td class="num">${nf.format(b.area_ha)}</td>
          <td class="num">${nf1.format(b.area_pct_basin)}%</td>
          <td class="num">${(b.urbanos_declarados || {}).n || 0} · ${fmtHa((b.urbanos_declarados || {}).area_ha || 0)}</td>
        </tr>`).join('')}
      </tbody>
    </table>
    <h3>Superficie por tipo de humedal</h3>
    ${typesHtml}
    <h3>Principales sistemas por cuenca (ha)</h3>
    ${basinTopHtml}
    <h3>Humedales urbanos declarados (${nf.format((d.urbanos_declarados || {}).n || 0)})</h3>
    <p>${nf.format((d.urbanos_declarados || {}).area_ha || 0)} ha declaradas en las tres cuencas
    según la capa MMA de Humedales Urbanos Declarados.</p>
    <table class="data">
      <thead><tr><th>Humedal urbano</th><th>Cuenca</th><th>Comuna</th>
        <th class="num">Superficie</th><th>Resolución</th></tr></thead>
      <tbody>${urbanRows || '<tr><td colspan="5">Sin registros</td></tr>'}</tbody>
    </table>
    <p class="note" style="margin-top:8px">Activa en el mapa las capas opcionales
    <b>Humedales Aconcagua</b>, <b>Humedales Maipo-Mapocho</b>, <b>Humedales Cachapoal</b>
    y <b>Urbanos declarados</b> para desplegar sus polígonos. Los archivos por cuenca se cargan
    de forma diferida. Fuente: MMA, Inventario Nacional de Humedales (SIMBIO_HUMEDALES).</p>`;
}

function renderNormativa(body) {
  const d = state.normativa;
  const nch = d.agua_riego.limits || [];
  const ali = d.alimentos_chile.limits || [];
  const intl = d.referencia_internacional.limits || [];
  body.innerHTML = `
    <h3>Agua de riego — NCh 1333</h3>
    <table class="data">
      <thead><tr><th>Parámetro</th><th>Unidad</th><th class="num">Mín.</th><th class="num">Máx.</th></tr></thead>
      <tbody>${nch.map(l => `
        <tr><td>${l.parameter}</td><td>${l.unit}</td>
          <td class="num">${l.min != null ? nf2.format(l.min) : '—'}</td>
          <td class="num">${l.max != null ? nf2.format(l.max) : '—'}</td></tr>`).join('')}
      </tbody>
    </table>
    <h3>Alimentos — DS 977/96, Art. 160</h3>
    <p>El reglamento <b>no fija límites específicos para hortalizas frescas</b> en cadmio,
    plomo ni arsénico; solo aplican valores generales de “Otros productos” y algunos alimentos
    procesados. Es un vacío regulatorio relevante.</p>
    <table class="data">
      <thead><tr><th>Parámetro</th><th>Alimento</th><th class="num">Máx. mg/kg</th></tr></thead>
      <tbody>${ali.map(l => `
        <tr><td>${l.parameter}</td><td>${l.food}</td>
          <td class="num">${nf2.format(l.max)}</td></tr>`).join('')}
      </tbody>
    </table>
    <h3>Referencia internacional — Codex / UE</h3>
    <table class="data">
      <thead><tr><th>Parámetro</th><th>Grupo</th><th class="num">Codex (mg/kg)</th><th class="num">UE (mg/kg)</th></tr></thead>
      <tbody>${intl.map(l => `
        <tr><td>${l.parameter}</td><td>${l.group}</td>
          <td class="num">${l.codex != null ? nf2.format(l.codex) : '—'}</td>
          <td class="num">${l.ue != null ? nf2.format(l.ue) : '—'}</td></tr>`).join('')}
      </tbody>
    </table>
    <p class="note" style="margin-top:8px">Cadmio y plomo en hortalizas frescas (mg/kg peso fresco):
    hoja 0,2–0,3; raíz/tubérculo 0,1; fruto 0,05–0,1. El manganeso no tiene límite máximo en
    Codex/UE. Ver detalle y fuentes en <code>docs/normativa.md</code>.</p>`;
}

function renderMetodo(body) {
  body.innerHTML = `
    <h3>Metodología (Fases 1–4 del plan)</h3>
    <ul>
      <li><b>Fase 1 · Normativa:</b> NCh 1333 (riego) y DS 977/96 Art. 160 (alimentos, texto
        consolidado BCN) + Codex/UE como referencia.</li>
      <li><b>Fase 2 · Datos:</b> catastro hortícola 2021 CIREN/ODEPA por comuna, superficie bajo
        riego 2021, catálogo DGA de estaciones de calidad, canales y bocatomas CIREN, Inventario
        Nacional de Humedales MMA/SIMBIO y superaciones NCh 1333 del registro SMA 2026 / DGA 2020–2025.</li>
      <li><b>Fase 3 · Vulnerabilidad:</b> clasificación de especies por parte cosechada:
        hoja/raíz/bulbo (alto, peso 1,0), hongos/especias (medio, 0,5), fruto/vaina/grano
        (bajo, 0,15). El riesgo ponderado = Σ ha × peso.</li>
      <li><b>Fase 4 · Cruce:</b> mapa de comunas hortícolas, cuencas, canales/bocatomas y
        estaciones con superaciones; el panel permite priorizar comunas por superficie de
        riesgo alto y su cuenca.</li>
    </ul>
    <h3>Limitaciones</h3>
    <ul>
      <li>El catastro 2021 entrega <b>hectáreas por comuna</b>, no polígonos de predios: el cruce
        espacial es a nivel comunal (centroide/polígono municipal), no predial.</li>
      <li>19 comunas costeras de las tres regiones (p. ej. Casablanca, Puchuncaví, Petorca, Lolol)
        quedan fuera de las cuencas 054/057/060 y se muestran como “Costera (fuera)”; representan
        ~4% de la superficie hortícola regional.</li>
      <li>No hay monitoreo de metales en hortalizas ni de suelo a nivel predial en fuentes abiertas.</li>
      <li>La química de agua abierta reciente es densa solo para el episodio Maipo–Mapocho 2026;
        el catálogo DGA cubre las tres cuencas pero sin descarga química abierta por script.</li>
      <li>Las superaciones usan NCh 1333 de riego como umbral; no equivalen directamente a
        concentración en el cultivo (falta factor de bioconcentración por suelo/especie).</li>
      <li>Los valores censurados (<code>bajo_ld = 1</code>) son límites de reporte, no mediciones.</li>
      <li>Los humedales provienen del Inventario Nacional de Humedales (MMA) y se filtran por
        centroide dentro de las cuencas 054/057/060. El campo disponible es superficie
        (<code>HECTAREAS</code>), no longitud; la fuente incluye polígonos “Sin Información”
        y la geometría se simplifica (~100 m) para la web.</li>
    </ul>
    <h3>Reproducir</h3>
    <p class="note">
      <code>python cosechas/scripts/build_normativa.py</code><br>
      <code>python cosechas/scripts/fetch_cultivos.py</code><br>
      <code>python cosechas/scripts/fetch_agua.py</code><br>
      <code>python cosechas/scripts/fetch_infraestructura.py</code><br>
      <code>python cosechas/scripts/fetch_humedales.py</code><br>
      <code>python cosechas/scripts/build_graficos.py</code><br>
      Luego <code>python -m http.server 8000</code> y abrir <code>/cosechas/</code>.
    </p>
    <h3>Fuentes</h3>
    <p class="note">CIREN/ODEPA (Censo Agropecuario 2021); DGA/MOP (estaciones de calidad y cuencas);
    MMA/SIMBIO (Inventario Nacional de Humedales y Humedales Urbanos Declarados);
    SMA/Zenodo 10.5281/zenodo.25573961 (CC-BY-4.0, Galbán-Malagón et al. 2026);
    BCN Ley Chile idNorma=71271; NCh 1333.</p>`;
}

/* ---------- inicialización ---------- */
async function init() {
  initMap();
  try {
    const [normativa, cultivos, agua, cuencas, humedales] = await Promise.all([
      loadJSON('data/normativa.json'),
      loadJSON('data/cultivos.json'),
      loadJSON('data/estaciones_agua.json'),
      loadJSON('data/cuencas.geojson'),
      loadJSON('data/humedales.json'),
    ]);
    state.normativa = normativa;
    state.cultivos = cultivos;
    state.agua = agua;
    state.cuencas = cuencas;
    state.humedales = humedales;

    buildCuencas();
    buildComunas();
    buildEstaciones();
    fillKPIs();
    renderTab();

    document.querySelectorAll('.tab').forEach(b =>
      b.addEventListener('click', () => setTab(b.dataset.tab)));
    document.getElementById('chkComunas').addEventListener('change', e => {
      e.target.checked ? layers.comunas.addTo(map) : map.removeLayer(layers.comunas);
    });
    document.getElementById('chkCuencas').addEventListener('change', e => {
      e.target.checked ? layers.cuencas.addTo(map) : map.removeLayer(layers.cuencas);
    });
    document.getElementById('chkEvento').addEventListener('change', e => {
      e.target.checked ? layers.evento.addTo(map) : map.removeLayer(layers.evento);
    });
    document.getElementById('chkDga').addEventListener('change', e => {
      e.target.checked ? layers.dga.addTo(map) : map.removeLayer(layers.dga);
    });
    document.getElementById('chkRed').addEventListener('change', e => {
      if (e.target.checked) loadRedRiego();
      else if (layers.red) map.removeLayer(layers.red);
    });
    ['054', '057', '060'].forEach(code => {
      const el = document.getElementById('chkHum' + code);
      if (el) el.addEventListener('change', e => loadHumedalesCuenca(code, e.target));
    });
    const chkUrb = document.getElementById('chkHumUrbanos');
    if (chkUrb) chkUrb.addEventListener('change', e => loadHumedalesUrbanos(e.target));

    // Ajustar vista a las comunas hortícolas
    const pts = state.cultivos.comunas
      .filter(c => c.lat != null)
      .map(c => [c.lat, c.lon]);
    if (pts.length) map.fitBounds(L.latLngBounds(pts), { padding: [20, 20] });
  } catch (err) {
    console.error(err);
    document.getElementById('syncInfo').textContent = 'error cargando datos';
    document.getElementById('tabBody').innerHTML =
      `<p>No se pudieron cargar los datos (${err.message}). Sirve el repositorio con
      <code>python -m http.server 8000</code> y abre <code>/cosechas/</code>.</p>`;
  }
}

init();
