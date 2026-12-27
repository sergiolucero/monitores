# OpenWAQ Chile — Plan del monorepositorio de doble monitor

```text
github.com/sergiolucero/monitores
├── .github/
│   └── workflows/
│       ├── update-water.yml      # Cada hora (+ trabajo mensual de línea base), solo toca water_monitor/data/
│       └── update-air.yml        # Cada hora (+ contraste OpenAQ), solo toca air_monitor/data/
├── index.html                    # Página de inicio que enlaza ambos monitores
├── water_monitor/
│   ├── index.html                # Monitor de Agua GEMStat / DGA
│   ├── app.js
│   ├── data/                     # JSON confirmados automáticamente
│   └── scripts/
│       └── fetch_dga.py + build_static_data.py + check_alerts.py + process_gemstat.py
└── air_monitor/
    ├── index.html                # Monitor de Aire (SINCA) + contraste OpenAQ
    ├── app.js
    ├── data/                     # air.json + openaq.json confirmados automáticamente
    └── scripts/
        ├── fetch_air.py          # SINCA -> air.json
        └── fetch_openaq.py       # OpenAQ v3 (opcional) -> openaq.json
```

> **Estado: estructura y ambos monitores implementados y publicados.** El trabajo
> de agua se movió a `water_monitor/`; el monitor de aire, la página de inicio y
> los flujos separados se construyeron según este plan. El sitio está desplegado
> en `https://sergiolucero.github.io/monitores/`. Este archivo es el plan de
> registro del repositorio de doble monitor.

---

## 1. Objetivo

Un repositorio de GitHub, un despliegue de GitHub Pages, **dos monitores en vivo
independientes** que comparten una página de inicio:

| Monitor | Alcance | Fuentes principales | Refresco |
| :--- | :--- | :--- | :--- |
| **Agua** (`water_monitor/`) | Santiago (Maipo–Mapocho) por defecto + selector de 6 regiones: telemetría hidrométrica/embalses DGA en vivo, sensores de calidad de agua cada 30 min, registro de laboratorio de fiscalización SMA 2026, línea base DGA 2020–2025, umbrales DS 53/2013 + NCh 1333 | ArcGIS DGA (sin clave), registro curado Zenodo `10.5281/zenodo.25573961` (CC-BY-4.0), exportación CSV opcional de GEMStat | en vivo cada hora; línea base mensual |
| **Aire** (`air_monitor/`) | Todo Chile vía red SINCA (121 estaciones, 15 regiones) + las seis ciudades de estudio: Santiago, Antofagasta, Valparaíso, La Serena/Coquimbo, Concepción, Puerto Montt | JSON SINCA (MMA) sin clave `listadomapa2k19`; **contraste opcional OpenAQ v3** (requiere `OPENAQ_API_KEY` gratuita) | cada hora; navegador consulta SINCA en vivo; OpenAQ opcional |

Ambos son sin backend: GitHub Actions obtiene y confirma archivos JSON estáticos
pequeños; GitHub Pages sirve solo HTML/JS/JSON.

---

## 2. Estructura del repositorio (implementada)

```text
monitores/
├── .github/workflows/
│   ├── update-water.yml          # cron :15 cada hora (en vivo) + 04:30 día 1 (línea base)
│   └── update-air.yml            # cron :25 cada hora (SINCA + contraste OpenAQ)
├── index.html                    # Inicio: mini-KPI en vivo de ambos monitores
├── water_monitor/
│   ├── index.html                # Interfaz Leaflet + Chart.js (CSS inline)
│   ├── app.js                    # Lógica de interfaz, bandas y líneas de límite
│   ├── openaq_duckdb_santiago.ipynb  # Cuaderno de fuentes (construcción DuckDB)
│   ├── data/
│   │   ├── cities.json           # 6 ciudades de estudio, bbox, parámetros focales
│   │   ├── standards.json        # Límites DS 53/2013 y NCh 1333
│   │   ├── stations_geo.json     # Todas las estaciones como GeoJSON con estado
│   │   ├── alerts.json           # Feed de alertas entre ciudades + resumen KPI
│   │   ├── latest/<city>.json    # Instantáneas de estaciones por ciudad
│   │   ├── history/              # baseline_stats, recent_exceedances, gemstat opcional
│   │   ├── stations/             # Cachés del catálogo de estaciones de calidad DGA
│   │   ├── live/                 # Alertas hidrométricas DGA, embalses + fetch_meta
│   │   └── cache|raw|*.duckdb    # Datos locales de trabajo ignorados por git
│   └── scripts/
│       ├── common.py             # rutas, HTTP/ArcGIS, alias de parámetros
│       ├── fetch_dga.py          # catálogo DGA + ALERTAS + ESTACION_EMBALSE
│       ├── build_static_data.py  # DuckDB + JSON en vivo -> JSON público
│       ├── check_alerts.py       # límites, anomalías, estados de estación/ciudad
│       └── process_gemstat.py    # importación manual opcional de CSV GEMStat
├── air_monitor/
│   ├── index.html
│   ├── app.js                    # consulta SINCA en vivo en el navegador + capa OpenAQ
│   ├── data/
│   │   ├── air.json              # Instantánea SINCA confirmada (~330 KB)
│   │   └── openaq.json           # Contraste OpenAQ (o estado not_configured)
│   └── scripts/
│       ├── fetch_air.py          # JSON SINCA -> air.json normalizado
│       └── fetch_openaq.py       # API v3 OpenAQ (opcional) -> openaq.json
├── GemStat_Plan.md               # Plan detallado del monitor de agua y advertencias
├── SOURCES.md                    # Catálogo de fuentes verificadas
├── README.md
└── requirements.txt
```

---

## 3. Separación de flujos y reglas de seguridad

* **`update-water.yml`**
  * Trabajo `live` (cron `15 * * * *` o ejecución manual con `baseline=false`):
    instala solo `requests`, ejecuta `fetch_dga.py` → `build_static_data.py` →
    `check_alerts.py` dentro de `water_monitor/`, y confirma solo
    `water_monitor/data/{latest,live,stations,stations_geo.json,alerts.json,history/recent_exceedances.json}`.
    Cuando `santiago.duckdb` no existe en el runner, `build_static_data.py`
    conserva las lecturas/series validadas confirmadas y refresca solo la capa
    en vivo hidrométrica/embalses.
  * Trabajo `baseline` (cron `30 4 1 * *` o ejecución manual con `baseline=true`):
    instala `requirements.txt`, reejecuta el cuaderno de Zenodo/DuckDB
    (`water_monitor/openaq_duckdb_santiago.ipynb`, las salidas se resuelven dentro
    de `water_monitor/data/`), ejecuta `process_gemstat.py || true`, luego
    descarga, construcción y alertas, y confirma los archivos de línea base.
* **`update-air.yml`**
  * cron cada hora `25 * * * *`, instala solo `requests`; ejecuta
    `air_monitor/scripts/fetch_air.py` y `air_monitor/scripts/fetch_openaq.py`
    (con `OPENAQ_API_KEY` desde secretos), y confirma
    `air_monitor/data/air.json` y `air_monitor/data/openaq.json`.
  * Ante fallo de descarga, `fetch_air.py` termina con código distinto de cero y
    **deja intacto el JSON confirmado anterior**, para que Pages nunca publique una
    instantánea rota.
  * **Nota de geobloqueo:** SINCA devuelve HTTP 403 a los runners de GitHub (IP de
    centro de datos fuera de Chile). El flujo trata ese fallo como advertencia en
    vez de error rojo; por eso el tablero de aire consulta el JSON de SINCA
    **en vivo en el navegador del visitante** (SINCA envía
    `Access-Control-Allow-Origin: *`) y usa como respaldo la instantánea
    confirmada `data/air.json`, que CI refresca oportunamente cuando su salida a
    Internet lo permite.
  * **Contraste OpenAQ:** `fetch_openaq.py` es opcional y nunca rompe el flujo:
    sin `OPENAQ_API_KEY` publica estado `not_configured` (o conserva la
    instantánea previa). OpenAQ es un agregador abierto independiente y **solo de
    aire**; el tablero lo muestra como puntos morados discontinuos y en la pestaña
    **OpenAQ**, comparando con la estación SINCA más cercana.

Ambos flujos usan `permissions: contents: write`, commits del bot y
`git diff --staged --quiet || git commit`, de modo que las ejecuciones sin cambios
no generan ruido. Cada flujo tiene su propio grupo de concurrencia y toca solo la
carpeta `data/` de su monitor, así los dos ciclos nunca chocan.

---

## 4. Contratos de datos

### Agua (`water_monitor/data/latest/<city>.json`)

```jsonc
{
  "generated_utc": "2026-12-26T01:17:00Z",
  "city": { "id": "santiago", "name": "Santiago", "bbox": [...], "focus": [...] },
  "kpis": {
    "basin_status": "alert",       // alert | watch | ok | stale | nodata
    "active_alerts": 47, "active_watch": 8,
    "stations_total": 268, "stations_live": 9, "stations_lab": 17,
    "last_reading_ts": "...", "reference_ts": "...", "active_window_start": "..."
  },
  "stations": [{
    "id": "05722002", "name": "Río Mapocho en Los Almendros",
    "lat": -33.5, "lon": -70.7, "source": "DGA + SMA", "type": "río",
    "basin": "...", "ds53_area": "MP-1", "status": "alert",
    "latest_ts": "...", "has": { "lab": true, "sensor": true, "flow": true },
    "readings": [{ "parameter": "Cobre Total", "parameter_key": "cobre total",
                   "value": 0.49, "unit": "mg/L", "timestamp": "...",
                   "source": "gemstat_validated", "status": "alert",
                   "censored": false, "stale": false, "historical": false }],
    "series": { "ph": { "label": "pH", "unit": "pH", "source": "live_dga",
                        "points": [["2026-12-22T11:44", 7.37]] } },
    "alerts": [{ "severity": "alert", "parameter": "Cobre Total",
                 "value": 0.492, "limit": 0.2, "times_limit": 2.46,
                 "norm": "NCh 1333 (riego)", "kind": "regulatory", "timestamp": "..." }]
  }]
}
```

### Aire (`air_monitor/data/air.json`)

```jsonc
{
  "generated_utc": "2026-12-26T01:22:00Z",
  "source": "SINCA (MMA Chile) – calidad del aire oficial en tiempo real",
  "kpis": {
    "stations_total": 121, "stations_reporting": 121, "regions": 15,
    "worst_icap": 66.0, "worst_icap_station": "Tres Marias",
    "pm25_mean_24h": 6.3, "pm25_stations": 86,
    "above_who_pm25": 5, "active_alerts": 2, "active_watch": 12,
    "latest_ts": "2026-12-25 23:00"
  },
  "guidelines": { "pm25": { "limit": 15.0, "unit": "µg/m³", "label": "Guía OMS 2021 24 h 15 µg/m³" }, ... },
  "regions": [{ "id": "region-metropolitana-de-santiago", "name": "Región Metropolitana de Santiago", "stations": 10 }],
  "cities": [{ "id": "santiago", "name": "Santiago", "region_match": "Metropolitana", "stations": 10, "status": "ok" }],
  "stations": [{
    "id": "117", "name": "Alto Hospicio", "comuna": "Alto Hospicio",
    "region": "Región de Tarapacá", "network": "Red MMA",
    "lat": -20.29, "lon": -70.10, "status": "ok",
    "worst_icap": 0.0, "worst_param": "pm25", "latest_ts": "...",
    "parameters": {
      "pm25": { "label": "PM2.5", "unit": "µg/m³", "latest_value": 6.0,
                "latest_ts": "...", "icap": 12.0, "icap_band": "Bueno",
                "level_color": "#2eae00", "mean_24h": 8.6, "n_hours": 24,
                "min_24h": 3.0, "max_24h": 16.0,
                "series": [["2026-12-25 00:00", 6.0]] }
    },
    "alerts": [{ "severity": "watch", "parameter": "PM2.5", "value": 30.79,
                 "limit": 15.0, "times_limit": 2.05, "kind": "who_24h",
                 "norm": "Guía OMS 2021 24 h 15 µg/m³", "timestamp": "..." }]
  }],
  "alerts": [ /* aplanadas, ordenadas por severidad */ ]
}
```

### Contraste OpenAQ (`air_monitor/data/openaq.json`)

```jsonc
{
  "generated_utc": "2026-12-26T04:36:00+00:00",
  "source": "OpenAQ v3",
  "source_url": "https://openaq.org/",
  "status": "ok",                 // ok | empty | not_configured | error
  "message": "Instantánea de contraste OpenAQ",
  "stations_total": 12,
  "stations": [{
    "id": 1234, "name": "Estación OpenAQ", "locality": "...", "country": "CL",
    "lat": -33.45, "lon": -70.66, "city": "Santiago",
    "distance_km": 2.3, "latest_ts": "2026-12-26T03:00:00",
    "sensors": [{ "sensor_id": 5678, "parameter": "pm25", "label": "PM2.5",
                  "unit": "µg/m³", "value": 12.3, "ts": "2026-12-26T03:00:00" }]
  }],
  "errors": 0
}
```

---

## 5. Convenciones compartidas

* **Ruta en vivo del aire:** el navegador interpreta el feed de SINCA con el
  mismo algoritmo de normalización que `fetch_air.py` (bandas ICAP, promedios de
  24 h, marcas OMS), por lo que las instantáneas en vivo y confirmadas comparten
  esquema.
* **Contraste OpenAQ:** capa independiente y opcional (solo aire). Se dibuja en
  morado discontinuo y se lista en la pestaña OpenAQ con la estación SINCA más
  cercana; sin clave se muestra cómo activarla.
* **Solo hospedaje estático:** cada descarga es relativa (`data/...` dentro de
  cada monitor, `water_monitor/data/...` en la página de inicio), así el
  repositorio funciona bajo cualquier ruta de Pages
  (`https://<usuario>.github.io/monitores/`) y en local con
  `python -m http.server 8000`.
* **Vocabulario de estado** compartido por ambas interfaces:
  `alert` (#dc2626) > `watch` (#d97706) > `ok` (#16a34a) > `stale` (#64748b) >
  `nodata` (#cbd5e1). Las etiquetas visibles están en español: Alerta,
  Vigilancia, OK, Desactualizado, Sin datos / Solo catálogo.
* **Interfaz:** todo el texto visible, documentación y mensajes de scripts están
  en español; Leaflet 1.9.4 + mapa claro Esri (World Light Gray, sin clave) + Chart.js 4.4.1 vía CDN; pila de
  fuentes del sistema; CSS inline en cada `index.html`; lógica en `app.js`; sin
  paso de compilación ni framework.
* **Procedencia:** cada instantánea lleva `generated_utc` y etiquetas de fuente;
  el pie de la página de inicio enlaza fuentes oficiales y licencias.
* **URLs desplegadas:**
  `/` → inicio · `/water_monitor/` → agua · `/air_monitor/` → aire.

---

## 6. Página de inicio (`index.html`)

Consulta tres archivos estáticos en paralelo
(`water_monitor/data/latest/santiago.json`, `water_monitor/data/alerts.json`,
`air_monitor/data/air.json`) y muestra una tarjeta en vivo por monitor con tres
mini-KPI (agua: estado de cuenca / alertas activas / estaciones; aire:
estaciones / peor ICAP / promedio PM2.5 24 h), hora de instantánea y una
explicación de tres pasos del flujo. Los fallos degradan con un aviso para servir
por HTTP.

---

## 7. Hoja de ruta / próximos pasos

- [x] Reestructurar el trabajo de agua bajo `water_monitor/` con `app.js` extraído.
- [x] Construir el monitor de aire SINCA (`fetch_air.py`, `data/air.json`,
      `index.html`, `app.js`) y su consulta en vivo desde el navegador.
- [x] Página de inicio + flujos separados (`update-water.yml`, `update-air.yml`).
- [x] Crear el repositorio `github.com/sergiolucero/monitores`, publicar en Pages
      (rama `main`, raíz) y verificar los flujos.
- [x] Traducir todo el repositorio al español y agregar OpenAQ como fuente de
      contraste opcional (`fetch_openaq.py`, `data/openaq.json`, pestaña y capa).
- [ ] Opcional: activar `OPENAQ_API_KEY` en los secretos del repositorio para
      poblar el contraste OpenAQ.
- [ ] Opcional: comprobación simple de CI (guarda de esquema/tamaño JSON,
      `node --check`).
- [ ] Opcional: notificaciones de alertas (webhook/Issue) desde `check_alerts.py`
      y `fetch_air.py`; agregar `air_monitor/data/air_history.jsonl` o archivo
      rodante si se quieren tendencias más largas.
- [ ] Opcional: estilos compartidos en `assets/` cuando aparezca un tercer monitor.

### Desarrollo local

```bash
pip install -r requirements.txt

# Agua
cd water_monitor
python scripts/fetch_dga.py
python scripts/build_static_data.py
python scripts/check_alerts.py
cd ..

# Aire
python air_monitor/scripts/fetch_air.py
python air_monitor/scripts/fetch_openaq.py   # opcional

# Servir todo
python -m http.server 8000   # / → inicio, /water_monitor/, /air_monitor/
```
