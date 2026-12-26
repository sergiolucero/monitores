# OpenWAQ Chile — Double Monitor Monorepo Plan

```text
github.com/sergiolucero/monitors
├── .github/
│   └── workflows/
│       ├── update-water.yml      # Hourly (+ monthly baseline job), only touches water_monitor/data/
│       └── update-air.yml        # Hourly, only touches air_monitor/data/
├── index.html                    # Landing hub linking to both monitors
├── water_monitor/
│   ├── index.html                # GEMStat / DGA Water Monitor
│   ├── app.js
│   ├── data/                     # Auto-committed JSONs
│   └── scripts/
│       └── fetch_water.py        # implemented as fetch_dga.py + build_static_data.py + check_alerts.py
└── air_monitor/
    ├── index.html                # Air Quality Monitor (SINCA)
    ├── app.js
    ├── data/                     # Auto-committed JSONs
    └── scripts/
        └── fetch_air.py
```

> **Status: structure + both monitors implemented.** The existing water work
> was moved into `water_monitor/`; the air monitor, landing hub and split
> workflows were built to the plan below. This file remains the plan of record
> for the double-monitor repository.

---

## 1. Goal

One GitHub repository, one GitHub Pages deployment, **two independent live
monitors** sharing a landing hub:

| Monitor | Scope | Primary sources | Refresh |
| :--- | :--- | :--- | :--- |
| **Water** (`water_monitor/`) | Santiago (Maipo–Mapocho) by default + 6-region selector: live DGA hydrometric/embalse telemetry, 30-min water-quality sensors, SMA 2026 enforcement lab record, DGA 2020–2025 baseline, DS 53/2013 + NCh 1333 thresholds | DGA ArcGIS (keyless), Zenodo curated record `10.5281/zenodo.25573961` (CC-BY-4.0), optional GEMStat CSV export | hourly live; monthly baseline |
| **Air** (`air_monitor/`) | All Chile via SINCA network (121 stations, 15 regions) + the six shared focus cities: Santiago, Antofagasta, Valparaíso, La Serena/Coquimbo, Concepción, Puerto Montt | SINCA (MMA) keyless JSON `listadomapa2k19` | hourly |

Both are zero-backend: GitHub Actions fetches and commits small static JSON
files; GitHub Pages serves HTML/JS/JSON only.

---

## 2. Repository Layout (as implemented)

```text
monitors/
├── .github/workflows/
│   ├── update-water.yml          # cron :15 hourly (live) + 04:30 on 1st (baseline job)
│   └── update-air.yml            # cron :25 hourly
├── index.html                    # Landing hub: live mini-KPIs for both monitors
├── water_monitor/
│   ├── index.html                # Leaflet + Chart.js UI (CSS inline)
│   ├── app.js                    # UI logic, chart bands & limit lines
│   ├── openaq_duckdb_santiago.ipynb  # Data-source notebook (DuckDB build)
│   ├── data/
│   │   ├── cities.json           # 6 focus cities, bbox, focus parameters
│   │   ├── standards.json        # DS 53/2013 & NCh 1333 limits
│   │   ├── stations_geo.json     # All stations as status-tagged GeoJSON
│   │   ├── alerts.json           # Cross-city alert feed + KPI summary
│   │   ├── latest/<city>.json    # Per-city station snapshots
│   │   ├── history/              # baseline_stats, recent_exceedances, optional gemstat
│   │   ├── stations/             # DGA quality-station catalogue caches
│   │   ├── live/                 # DGA hydrometric alerts & reservoirs + fetch_meta
│   │   └── cache|raw|*.duckdb    # gitignored local working data
│   └── scripts/
│       ├── common.py             # paths, HTTP/ArcGIS, parameter aliases
│       ├── fetch_dga.py          # DGA catalogue + ALERTAS + ESTACION_EMBALSE
│       ├── build_static_data.py  # DuckDB + live JSON -> public JSON
│       ├── check_alerts.py       # limits, anomalies, station/city statuses
│       └── process_gemstat.py    # optional manual GEMStat CSV import
├── air_monitor/
│   ├── index.html
│   ├── app.js
│   ├── data/
│   │   └── air.json              # Auto-committed SINCA snapshot (~330 KB)
│   └── scripts/
│       └── fetch_air.py          # SINCA JSON -> normalized air.json
├── GemStat_Plan.md               # Detailed water-monitor plan & caveats
├── SOURCES.md                    # Verified source catalogue
├── README.md
└── requirements.txt
```

---

## 3. Workflow Split & Safety Rules

* **`update-water.yml`**
  * `live` job (cron `15 * * * *` or manual run with `baseline=false`):
    installs only `requests`, runs `fetch_dga.py` → `build_static_data.py` →
    `check_alerts.py` inside `water_monitor/`, commits only
    `water_monitor/data/{latest,live,stations,stations_geo.json,alerts.json,history/recent_exceedances.json}`.
    When `santiago.duckdb` is absent on the runner, `build_static_data.py`
    preserves committed validated readings/series and refreshes only the live
    hydrometric/embalse layer.
  * `baseline` job (cron `30 4 1 * *` or manual run with `baseline=true`):
    installs `requirements.txt`, re-executes the Zenodo/DuckDB notebook
    (`water_monitor/openaq_duckdb_santiago.ipynb`, outputs resolve inside
    `water_monitor/data/`), runs `process_gemstat.py || true`, then fetch,
    build and alerts, and commits refreshed baseline/history files.
* **`update-air.yml`**
  * hourly cron `25 * * * *`, installs only `requests`, runs
    `air_monitor/scripts/fetch_air.py`, commits `air_monitor/data/air.json`.
  * On fetch failure the script exits non-zero and **leaves the previous
    committed JSON untouched**, so Pages never publishes a broken snapshot.
  * **Geo-block note:** SINCA returns HTTP 403 to GitHub-hosted runners
    (non-Chilean datacenter IPs). The workflow treats that failure as a
    warning instead of red; the air dashboard therefore fetches the SINCA JSON
    **live in the visitor's browser** (SINCA sends
    `Access-Control-Allow-Origin: *`) and falls back to the committed
    `data/air.json` snapshot, which CI refreshes opportunistically whenever its
    egress is allowed.

Both workflows use `permissions: contents: write`, bot commits and
`git diff --staged --quiet || git commit` so no-op runs produce no churn. Each
workflow has its own concurrency group and touches only its monitor's data
directory, so the two loops never conflict.

---

## 4. Data Contracts

### Water (`water_monitor/data/latest/<city>.json`)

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
    "lat": -33.5, "lon": -70.7, "source": "DGA + SMA", "type": "river",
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
                 "norm": "NCh 1333 (riego)", "kind": "limit", "timestamp": "..." }]
  }]
}
```

### Air (`air_monitor/data/air.json`)

```jsonc
{
  "generated_utc": "2026-12-26T01:22:00Z",
  "source": "SINCA (MMA Chile) – official real-time air quality",
  "kpis": {
    "stations_total": 121, "stations_reporting": 121, "regions": 15,
    "worst_icap": 66.0, "worst_icap_station": "Tres Marias",
    "pm25_mean_24h": 6.3, "pm25_stations": 86,
    "above_who_pm25": 5, "active_alerts": 2, "active_watch": 12,
    "latest_ts": "2026-12-25 23:00"
  },
  "guidelines": { "pm25": { "limit": 15.0, "unit": "µg/m³", "label": "WHO 2021 24h AQG 15 µg/m³" }, ... },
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
                 "norm": "WHO 2021 24h AQG 15 µg/m³", "timestamp": "..." }]
  }],
  "alerts": [ /* flattened, severity-sorted */ ]
}
```

---

## 5. Shared Conventions

* **Air live path:** the browser parses the SINCA feed with the same
  normalisation algorithm as `fetch_air.py` (ICAP bands, 24 h means, WHO flags),
  so live and committed snapshots are schema-identical.
* **Static hosting only:** every fetch is relative (`data/...` inside each
  monitor, `water_monitor/data/...` on the hub), so the repo works under any
  Pages path (`https://<user>.github.io/monitors/`) and locally via
  `python -m http.server 8000`.
* **Status vocabulary** shared by both UIs:
  `alert` (#dc2626) > `watch` (#d97706) > `ok` (#16a34a) > `stale` (#64748b) >
  `nodata` (#cbd5e1).
* **Frontend stack:** Leaflet 1.9.4 + CARTO light basemap + Chart.js 4.4.1 via
  CDN; system font stack; CSS inline in each `index.html`; logic in `app.js`;
  no build step, no framework.
* **Provenance:** every snapshot carries `generated_utc` and source labels;
  the hub footer links official sources and licences.
* **URLs after deploy:**
  `/` → landing hub · `/water_monitor/` → water dashboard ·
  `/air_monitor/` → air dashboard.

---

## 6. Landing Hub (`index.html`)

Fetches three static files in parallel
(`water_monitor/data/latest/santiago.json`, `water_monitor/data/alerts.json`,
`air_monitor/data/air.json`) and shows one live card per monitor with three
mini-KPIs (water: basin status / active alerts / stations; air: stations /
worst ICAP / PM2.5 24 h mean), snapshot timestamp, and a three-step
explanation of the pipeline. Failures degrade gracefully with a hint to serve
over HTTP.

---

## 7. Roadmap / Next Steps

- [x] Restructure the water work under `water_monitor/` with `app.js` extracted.
- [x] Build the SINCA air monitor (`fetch_air.py`, `data/air.json`,
      `index.html`, `app.js`).
- [x] Landing hub + split workflows (`update-water.yml`, `update-air.yml`).
- [ ] Create the GitHub repository, enable Pages (branch `main`, root):
      `gh repo create sergiolucero/monitors --public --source . --push` then
      Settings → Pages → Deploy from branch `main` / (root).
- [ ] Optional: add a simple CI check (JSON schema/size guard, `node --check`).
- [ ] Optional: push alert notifications (webhook/Issue) from `check_alerts.py`
      and `fetch_air.py`; add `air_monitor/data/air_history.jsonl` or rolling
      snapshot archive if longer trends are wanted.
- [ ] Optional: shared `assets/` styles once a third monitor appears.

### Local development

```bash
pip install -r requirements.txt

# Water
cd water_monitor
python scripts/fetch_dga.py
python scripts/build_static_data.py
python scripts/check_alerts.py
cd ..

# Air
python air_monitor/scripts/fetch_air.py

# Serve everything
python -m http.server 8000   # / → hub, /water_monitor/, /air_monitor/
```
