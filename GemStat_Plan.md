# GEMStat Chile Live Water Monitor — Implementation Plan (GitHub Pages)

Self-updating, zero-backend live water monitoring dashboard for Chile hosted on
**GitHub Pages**, defaulting to **Santiago (Maipo–Mapocho Basin)** with dynamic
switching to other Chilean cities.

> **Status: implemented (Phase 1) and hardened against the verified source
> reality in `SOURCES.md`.** See §8 for what changed from the original draft.

---

## 1. Architecture Overview (Serverless via GitHub Actions)

GitHub Pages only serves static files, so a traditional database/backend is
replaced by an automated **GitHub Actions data pipeline** plus a pure-static
frontend.

### Two-Tier Data Model (as implemented)

1. **Real-Time Tier (Live Operational Data)**
   * **DGA Red Hidrométrica / ALERTAS** (MOP ArcGIS, keyless) — latest flow /
     level value and official alert flag per station, nationwide.
   * **DGA ESTACION_EMBALSE** (MOP ArcGIS, keyless) — latest reservoir level,
     volume and fill percentage.
   * **DGA 30-minute water-quality sensors** at *Río Mapocho en Los Almendros*
     and *Río San Francisco antes Estero Yerba Loca* (pH, conductivity,
     turbidity), shipped in the curated Mapocho record — newest open
     chemistry available.
2. **Baseline / Compliance Tier (Validated Data)**
   * **SMA 2026 enforcement laboratory record** (30,459 determinations, 17
     points, Jan–Dec 2026) and **DGA national network 2020–2025**, curated in
     the Zenodo record `10.5281/zenodo.25573961` (CC-BY-4.0).
   * **DGA Estaciones de Calidad de Aguas** ArcGIS catalogue — station
     metadata for all six target regions (143 RM + 524 other regions).
   * **GEMStat** (`gemstat.org`, country `CHL`): the Data Portal requires a
     login (no anonymous API). The pipeline ships `water_monitor/scripts/process_gemstat.py`
     which ingests a manual CSV export (`water_monitor/data/raw/gemstat_chl.csv`) when
     present; until then the validated DGA/SMA record is the baseline.

### Automated Self-Feeding Loop

1. **Hourly** workflow (`update-water.yml`): fetches DGA catalogue +
   hydrometric alerts + reservoirs, rebuilds `water_monitor/data/latest/<city>.json`
   (preserving the committed validated lab/sensor layers), runs the threshold
   engine, commits the updated JSON, and GitHub Pages serves it to the
   dashboard.
2. **Monthly** workflow (`update-water.yml` (monthly baseline job)): re-executes the notebook
   (refreshes the Zenodo Mapocho record and DuckDB), optionally processes a
   GEMStat CSV export, rebuilds the baseline percentiles and recomputes all
   station statuses.

---

## 2. Repository Structure (actual)

```text
monitors/                          # double-monitor repo (see OpenWAQ_Plan.md)
├── .github/
│   └── workflows/
│       ├── update-water.yml       # Hourly live + monthly validated baseline jobs
│       └── update-air.yml         # Hourly SINCA air monitor
├── index.html                     # Landing hub -> water_monitor/ + air_monitor/
├── water_monitor/
│   ├── index.html                 # Water frontend (Leaflet + Chart.js; CSS inline)
│   ├── app.js                     # Frontend logic
│   ├── openaq_duckdb_santiago.ipynb  # Data-source notebook (DuckDB build)
│   ├── data/
│   │   ├── cities.json            # City -> basin / bbox / focus registry
│   │   ├── standards.json         # DS 53/2013 & NCh 1333 limit table
│   │   ├── stations_geo.json      # GeoJSON of all stations (status-tagged)
│   │   ├── latest/                # santiago, antofagasta, valparaiso, la_serena,
│   │   │                          # concepcion, puerto_montt .json
│   │   ├── history/
│   │   │   ├── baseline_stats.json      # Percentile bands (basin + per station)
│   │   │   ├── recent_exceedances.json  # SMA/DGA filed exceedance log (recent)
│   │   │   └── gemstat_baseline.json    # Optional, from process_gemstat.py
│   │   ├── stations/<city>_stations.json  # DGA quality-station catalogue caches
│   │   ├── live/                  # DGA hydrometric alerts & reservoirs
│   │   └── alerts.json            # Cross-city alert feed + KPI summary
│   └── scripts/
│       ├── common.py              # HTTP/ArcGIS/JSON/parameter helpers
│       ├── fetch_dga.py           # DGA catalogue + hydrometric + embalse
│       ├── build_static_data.py   # DuckDB + live JSON -> public JSON
│       ├── check_alerts.py        # NCh/DS53 limits + 2σ baseline anomalies
│       └── process_gemstat.py     # Optional GEMStat CSV export processor
├── air_monitor/                   # separate SINCA air monitor (OpenWAQ_Plan.md)
├── GemStat_Plan.md                # This water-monitor plan
├── OpenWAQ_Plan.md                # Double-monitor repository plan
├── SOURCES.md                     # Verified source catalogue (start here)
└── README.md
```

---

## 3. Data Pipeline & Threshold Engine

### Ingestion & Normalization (`water_monitor/scripts/build_static_data.py`)

* **Source Tagging:** every reading carries `parameter`, `parameter_key`,
  `unit`, `value`, `timestamp`, and `source` (`live_dga`,
  `live_dga_hidrometrica`, `gemstat_validated`), plus `source_detail`,
  `censored` (`bajo_ld`) and `historical` flags where relevant.
* **Size Management:** `santiago.json` ≈ 0.5 MB; all other cities < 130 KB.
  Each station keeps at most 24 latest readings and up to 8 chart series
  (≤ 60 points each, rolling window in `build_static_data.py`).
* **Preservation:** if `water_monitor/data/santiago.duckdb` is absent (hourly CI runner),
  `build_static_data.py` keeps the committed validated readings/series and only
  refreshes the live hydrometric/embalse layer.

### Alerting & Threshold Engine (`water_monitor/scripts/check_alerts.py`)

Incoming latest readings are evaluated against three benchmarks:

1. **Regulatory Limits:** Chilean **DS 53/2013** (per station area MP-1,
   MP-2, LA-1) and **NCh 1333** irrigation thresholds from `wq_limites`.
2. **Historical Anomalies:** station-level (fallback basin-level) DGA
   2020–2025 percentiles/mean±2σ; flags outside p05..p95 as `watch`.
3. **Official Hydrometric Alerts:** DGA ALERTAS layer alert flags
   (`mod_alerta`/`mod_indale`) as live `alert`s.

Severity model: `alert` (red) > `watch` (amber) > `ok` (green) >
`stale` (>30 days behind city reference time) > `nodata` (catalogue only).
Censored lab values (`bajo_ld = 1`) are treated as reporting limits: a censored
value above a limit becomes `watch`, never a confirmed `alert`.

---

## 4. Phase 1: Santiago Rollout (Default View)

Default view is **Santiago (Maipo–Mapocho Basin)** with 268 stations
(143 DGA catalogue + 17 SMA enforcement points + hydrometric/reservoir
stations, deduplicated).

* **Upper Basin:** Río Molina, Estero Yerba Loca, Río San Francisco (pH,
  conductivity, turbidity, dissolved oxygen, metals).
* **Urban & Agricultural Corridor:** Mapocho at Los Almendros (30-min sensor),
  Mapocho after Zanjón de la Aguada, Estero Lampa, Canal Colina.
* **Dashboard Components:**
  * **Live KPI Strip:** Basin Status, Active Alerts, Watch/Anomalies,
    Stations Reporting (live vs validated lab), Latest Reading Timestamp.
  * **Interactive Map:** Leaflet with status-coloured markers (alert / watch /
    ok / stale / catalogue-only), tooltips and click-through details.
  * **Side Panel Tabs:** Alerts feed, filterable Station list, Event log of
    recently filed SMA/DGA exceedances.
  * **Station Detail Modal:** latest readings table (source, censoring,
    status tags), parameter selector, Chart.js trend with historical band
    (p05–p95, p25–p75, median) and regulatory limit lines.

---

## 5. Multi-City Expansion Model

The frontend is driven by `water_monitor/data/cities.json`. The **City Selector** loads the
corresponding `water_monitor/data/latest/<city>.json`, pans the map to the city bbox and
updates KPIs, alerts and station lists.

| City / Region | Primary Basin(s) | Key Monitoring Focus | Data depth today |
| :--- | :--- | :--- | :--- |
| **Santiago (RM)** *(Default)* | Río Maipo / Río Mapocho | Snowmelt flow, urban runoff, turbidity, heavy metals (Cu, Mn, As) | Live hydrometric + 30-min sensors + 2026 lab + 2020–25 baseline |
| **Antofagasta (II)** | Río Loa / Salar de Atacama | Salinity, conductivity, arsenic, boron, groundwater depletion | DGA catalogue + live hydrometric |
| **Valparaíso / Viña del Mar (V)** | Río Aconcagua / Marga-Marga | Megadrought deficit, agricultural nitrates, estuary health | DGA catalogue + live hydrometric |
| **La Serena / Coquimbo (IV)** | Río Elqui / Río Limarí | Reservoir volume, irrigation salinity, drought | DGA catalogue + live hydrometric + reservoirs |
| **Concepción (VIII)** | Río Biobío / Río Itata | Industrial discharge, water temperature, dissolved oxygen | DGA catalogue + live hydrometric |
| **Puerto Montt / Osorno (X)** | Río Bueno / Lago Llanquihue | Eutrophication, lake transparency, biological indicators | DGA catalogue (no hydrometric station in bbox in this snapshot) |

*Honest limitation:* outside Santiago there is no verified, keyless,
machine-readable **chemistry** feed fresher than annual reporting (SISS,
Aguas Andinas, DGA BNA and SAT are blocked to scripted clients — see
`SOURCES.md`). Those cities therefore expose the DGA catalogue plus live
hydrometric/embalse telemetry. Adding stations' lab chemistry later only
requires a new `water_monitor/scripts/fetch_*.py` writing the same reading schema
(optionally via **GRQA v1.4** on Zenodo, which includes GEMStat Chilean data).

---

## 6. GitHub Actions Workflows (implemented)

* `.github/workflows/update-water.yml` (`live` job) — hourly cron `'15 * * * *'`,
  manual `workflow_dispatch`, `contents: write`, concurrency-guarded:
  installs `requests` only, runs `fetch_dga.py` → `build_static_data.py` →
  `check_alerts.py`, commits `water_monitor/data/latest/`, `water_monitor/data/live/`, `water_monitor/data/stations/`,
  `water_monitor/data/stations_geo.json`, `water_monitor/data/alerts.json`,
  `water_monitor/data/history/recent_exceedances.json`.
* `.github/workflows/update-water.yml` (`baseline` job) — monthly cron `'30 4 1 * *'`:
  installs `requirements.txt`, re-executes the notebook (Zenodo + DuckDB,
  OpenAQ optional via secret), runs `process_gemstat.py` (skips if no CSV),
  `fetch_dga.py`, `build_static_data.py`, `check_alerts.py`, and commits the
  refreshed baseline + station metadata.

---

## 7. Implementation Roadmap

1. **Week 1 – Repo & Baseline Data: ✅** Pages-ready static layout, city
   registry, DGA catalogue for 6 regions, baseline percentiles
   (`water_monitor/data/history/baseline_stats.json`), standards table.
2. **Week 2 – Automated Ingestion: ✅** `water_monitor/scripts/fetch_dga.py` +
   `update-water.yml`; hourly refresh of live hydrometric/embalse readings
   while preserving validated layers.
3. **Week 3 – Static Frontend Dashboard: ✅** `water_monitor/index.html` + `app.js` with Leaflet +
   Chart.js, default Santiago, City Selector, KPI strip, station modal with
   historical band + limit lines.
4. **Week 4 – Multi-City Rollout & Alerts: ✅ (data-limited)** all six cities
   registered and served; threshold engine + alerts feed + event log
   implemented. Optional next step: Slack/Discord webhook or GitHub Issue on
   `active_alerts > 0` (extend the commit step with a notification action).

### Next steps (optional)

* Add `GEMSTAT_CSV` repository secret / scheduled import to populate
  `gemstat_baseline.json` from the logged-in GEMStat export.
* Add a webhook notification step for new `alert`-severity items.
* Ingest GRQA v1.4 (Zenodo `10.5281/zenodo.15335450`) for regional chemistry
  baselines outside Santiago.
* Persist a rolling history (append-only `water_monitor/data/history/<city>_readings.jsonl`
  or partitioned JSON) so live sparklines extend beyond the 30-day Zenodo
  sensor window.

---

## 8. Changes vs. the Original Draft (source feasibility)

| Original assumption | Verified reality (`SOURCES.md`, 2026-12-25) | Adaptation |
| :--- | :--- | :--- |
| GEMStat API sync (CHL, 2,100+ stations) | Site reachable, data portal requires **login** | Optional CSV processor + DGA/SMA validated baseline |
| Hourly DGA live fetches from Hidrolínea / BNA | BNA and SAT sub-paths return **403** to scripts | Use verified **Red Hidrométrica / ALERTAS** and **ESTACION_EMBALSE** ArcGIS layers for live flow/level/reservoir telemetry |
| Live water chemistry hourly | No keyless source fresher than 2026-12-20 lab record; 30-min sensors run to 2026-12-22 | Live tier = hydrometric + 30-min sensor daily series; validated tier refreshed monthly |
| Supply mix KPI (surface vs groundwater %) | Not available in open data | Replaced with Stations Reporting (live vs validated lab vs total) |
| Single `check_alerts.py` thresholds | NCh 409 drinking water not applicable to ambient river stations | Use **DS 53/2013** (by area) + **NCh 1333** irrigation limits from the curated record |

### Data caveats (carried from the curated record)

1. `bajo_ld = 1` → `valor` is the laboratory **reporting limit**, not a
   measured concentration (medians on the limit are upper bounds).
2. `codigo` / `cod_parametro` have leading zeros — handled as text throughout.
3. Attribution: Mapocho 2026 curated record by Galbán-Malagón, Pozo,
   Pérez-Matus, Chiang, Bahamonde, Rodríguez-Jorquera (2026), CC-BY-4.0,
   Zenodo `10.5281/zenodo.25573961`; DGA layers cite Dirección General de
   Aguas, MOP.

### Local development

```bash
pip install -r requirements.txt
cd water_monitor
python scripts/fetch_dga.py            # refresh DGA caches (network)
python scripts/build_static_data.py    # build data/*.json
python scripts/check_alerts.py         # thresholds + statuses
cd ..
python -m http.server 8000             # open http://localhost:8000/water_monitor/
```
