/* OpenWAQ · buscador de ciudades (top 100 de Chile) para reenfocar mapas Leaflet.
 * Uso: window.OpenWAQ.addCitySearch(map) después de crear el mapa.
 * Carga cities.json desde la raíz del sitio. */
(function () {
  const script = document.currentScript;
  const BASE = script && script.src ? script.src.replace(/[^/]*$/, "") : "./";
  const CSS = `
    .owq-city-search {
      background: #fff;
      border-radius: 9px;
      padding: 7px 8px 6px;
      box-shadow: 0 1px 6px rgba(15, 23, 42, .28);
      font: 12px/1.3 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
      color: #0f172a;
      width: 224px;
    }
    .owq-cs-title { font-weight: 700; font-size: 11.5px; margin-bottom: 4px; color: #334155; }
    .owq-cs-row { display: flex; gap: 4px; }
    .owq-cs-input {
      min-width: 0; flex: 1; border: 1px solid #cbd5e1; border-radius: 6px;
      padding: 4px 6px; font: inherit; color: #0f172a; background: #fff;
    }
    .owq-cs-input:focus { outline: 2px solid #93c5fd; outline-offset: 1px; border-color: #0284c7; }
    .owq-cs-btn {
      border: 0; border-radius: 6px; background: #0284c7; color: #fff;
      font: inherit; font-weight: 700; padding: 4px 8px; cursor: pointer;
    }
    .owq-cs-btn:hover { background: #0369a1; }
    .owq-cs-status { margin-top: 4px; color: #64748b; font-size: 10.5px; min-height: 13px; }
    .owq-cs-status.err { color: #b91c1c; }
    @media (max-width: 640px) { .owq-city-search { width: 190px; } }
  `;

  function injectCss() {
    if (document.getElementById("owq-city-search-css")) return;
    const st = document.createElement("style");
    st.id = "owq-city-search-css";
    st.textContent = CSS;
    document.head.appendChild(st);
  }

  function norm(s) {
    return String(s || "")
      .normalize("NFD").replace(/[\u0300-\u036f]/g, "")
      .replace(/[^a-zA-Z0-9]+/g, " ")
      .trim().toLowerCase();
  }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  }

  let citiesPromise = null;
  function loadCities() {
    if (!citiesPromise) {
      citiesPromise = fetch(BASE + "cities.json", { cache: "no-store" })
        .then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then((d) => (Array.isArray(d.cities) ? d.cities : []));
    }
    return citiesPromise;
  }

  function addCitySearch(map, opts) {
    if (!map || typeof L === "undefined") return null;
    injectCss();
    const position = (opts && opts.position) || "topleft";
    let cities = [];
    let marker = null;

    function findCity(raw) {
      const q = norm(raw);
      if (!q) return null;
      const exact = cities.filter((c) => norm(c.name) === q);
      if (exact.length) return exact[0];
      const comuna = cities.filter((c) => norm(c.comuna) === q);
      if (comuna.length) return comuna.sort((a, b) => (a.rank || 999) - (b.rank || 999))[0];
      const partial = cities.filter((c) => norm(c.name).includes(q) || norm(c.comuna).includes(q));
      if (partial.length) return partial.sort((a, b) => (a.rank || 999) - (b.rank || 999))[0];
      return null;
    }

    function goTo(raw, input, status) {
      const c = findCity(raw);
      if (!c) {
        if (status) {
          status.textContent = raw ? "Ciudad no encontrada en el top 100" : "Escribe o elige una ciudad";
          status.classList.toggle("err", !!raw);
        }
        return;
      }
      if (status) {
        status.classList.remove("err");
        status.textContent = `${c.name} · ${c.region}`;
      }
      const zoom = Number(c.zoom) || (map.getZoom() < 11 ? 11 : map.getZoom());
      if (marker) map.removeLayer(marker);
      marker = L.circleMarker([c.lat, c.lon], {
        radius: 9, color: "#ffffff", weight: 2.5,
        fillColor: "#0284c7", fillOpacity: 1,
      }).addTo(map).bindPopup(
        `<b>${esc(c.name)}</b><br>` +
        `${esc(c.comuna !== c.name ? c.comuna + " · " : "")}${esc(c.region)}<br>` +
        `<span style="color:#64748b">${new Intl.NumberFormat("es-CL").format(c.population || 0)} hab. (Censo 2017)</span>`
      );
      if (typeof map.flyTo === "function") map.flyTo([c.lat, c.lon], zoom, { duration: 0.8 });
      else map.setView([c.lat, c.lon], zoom);
      marker.openPopup();
    }

    const CitySearch = L.Control.extend({
      options: { position },
      onAdd: function () {
        const div = L.DomUtil.create("div", "owq-city-search");
        div.innerHTML =
          `<div class="owq-cs-title">🔎 Buscar ciudad</div>` +
          `<div class="owq-cs-row">` +
          `<input class="owq-cs-input" list="owq-cities-list" placeholder="Ej: Temuco, Arica…" aria-label="Buscar ciudad de Chile">` +
          `<button class="owq-cs-btn" type="button">Ir</button></div>` +
          `<div class="owq-cs-status">Cargando ciudades…</div>`;
        L.DomEvent.disableClickPropagation(div);
        L.DomEvent.disableScrollPropagation(div);
        const input = div.querySelector(".owq-cs-input");
        const btn = div.querySelector(".owq-cs-btn");
        const status = div.querySelector(".owq-cs-status");
        const run = () => goTo(input.value, input, status);
        btn.addEventListener("click", run);
        input.addEventListener("change", run);
        input.addEventListener("keydown", (e) => {
          if (e.key === "Enter") { e.preventDefault(); run(); }
        });
        loadCities().then((list) => {
          cities = list || [];
          let dl = document.getElementById("owq-cities-list");
          if (!dl) {
            dl = document.createElement("datalist");
            dl.id = "owq-cities-list";
            document.body.appendChild(dl);
          }
          dl.innerHTML = cities.map((c) =>
            `<option value="${esc(c.name)}">${esc(c.comuna !== c.name ? c.comuna + " · " : "")}${esc(c.region)} · ${new Intl.NumberFormat("es-CL").format(c.population || 0)} hab.</option>`
          ).join("");
          status.textContent = `${cities.length} ciudades · Censo 2017`;
        }).catch(() => {
          status.textContent = "No se pudo cargar cities.json";
          status.classList.add("err");
        });
        return div;
      },
    });
    const control = new CitySearch().addTo(map);
    return control;
  }

  window.OpenWAQ = Object.assign(window.OpenWAQ || {}, { addCitySearch });
})();
