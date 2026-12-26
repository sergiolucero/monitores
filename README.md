# OpenWAQ Chile — Live Water &amp; Air Monitors

Monorepo for two zero-backend GitHub Pages dashboards over official Chilean open
data, plus the original DuckDB notebook that seeds the water baseline.

| Path | What it is |
|---|---|
| **`index.html`** | Landing hub with live mini-KPIs for both monitors |
| **`water_monitor/`** | GEMStat / DGA water monitor: Santiago default + 5 regions, Leaflet + Chart.js, two-tier live/validated data |
| **`air_monitor/`** | SINCA (MMA) national air monitor: 121 stations, 15 regions, hourly PM2.5/PM10/NO₂/SO₂/CO/O₃ with ICAP + WHO 24 h flags |
| **`OpenWAQ_Plan.md`** | Plan of record for the double-monitor repo, data contracts and workflows |
| **`GemStat_Plan.md`** | Detailed water-monitor plan, verified-source adaptations and caveats |
| **`SOURCES.md`** | Catalogue of open sources with endpoints, licences, freshness and API reachability |
| **`water_monitor/openaq_duckdb_santiago.ipynb`** | DuckDB pipelines over OpenAQ v3, SINCA, the curated Mapocho Nov–Dec 2026 record (Zenodo, CC-BY-4.0) and the DGA station catalogue |

Deployed layout: `/` → hub, `/water_monitor/` → water, `/air_monitor/` → air.

## Quickstart (local)

```bash
pip install -r requirements.txt

# Water: fetch live layers, rebuild static JSON, run threshold engine
cd water_monitor
python scripts/fetch_dga.py
python scripts/build_static_data.py
python scripts/check_alerts.py
cd ..

# Air: fetch SINCA national JSON
python air_monitor/scripts/fetch_air.py

# Serve the whole repo
python -m http.server 8000
# open http://localhost:8000/  (hub)
#      http://localhost:8000/water_monitor/
#      http://localhost:8000/air_monitor/
```

GitHub Actions: `update-water.yml` (hourly live job at `:15`, monthly baseline
job on the 1st at 04:30 UTC) and `update-air.yml` (hourly at `:25`). Each
workflow commits only its monitor's `data/` files.

## Water monitor

* **Live tier:** DGA Red Hidrométrica alerts, reservoir levels (keyless MOP
  ArcGIS) and 30-min water-quality sensors (pH, conductivity, turbidity).
* **Validated tier:** SMA 2026 enforcement lab record + DGA 2020–2025 network
  from the Zenodo Mapocho record, with DS 53/2013 (MP-1, MP-2, LA-1) and
  NCh 1333 irrigation limits.
* **Cities:** Santiago, Antofagasta, Valparaíso, La Serena/Coquimbo,
  Concepción, Puerto Montt. Outside Santiago the open data currently supports
  station catalogues + live hydrometric telemetry, not fresh lab chemistry.
* **Alerts:** limit exceedances, baseline anomalies (station/basin p05–p95 and
  mean ± 2σ), official hydrometric alerts; censored (`bajo_ld`) values are
  treated as reporting limits (watch, not alert).
* **GEMStat:** portal requires login. Put a manual CSV export at
  `water_monitor/data/raw/gemstat_chl.csv` and run
  `water_monitor/scripts/process_gemstat.py` to merge it into the baseline.

## Air monitor

* Keyless SINCA JSON: `https://sinca.mma.gob.cl/index.php/json/listadomapa2k19/`
* The browser fetches SINCA directly (CORS-enabled, so the map is live on every
  visit); `data/air.json` is the committed fallback. GitHub-hosted runners get
  HTTP 403 from SINCA (geo-block), so `update-air.yml` treats that as a warning
  and only commits when the fetch succeeds.
* Official ICAP bands from SINCA colour/label data + rolled 24 h WHO 2021
  guideline comparisons (PM2.5 15, PM10 45 µg/m³; NO₂ 25, SO₂ 40, O₃ 100 µg/m³;
  CO 4 mg/m³, shown in native SINCA units).
* Filter by all Chile, the six shared focus cities, or any of the 15 regions;
  station modal shows hourly series with guideline lines.

## Notebook (data baseline)

```bash
jupyter lab water_monitor/openaq_duckdb_santiago.ipynb   # then: Run All
```

Without an `OPENAQ_API_KEY` the OpenAQ cells skip cleanly; SINCA provides the
live air numbers. For keyless OpenAQ archive access put comma-separated
location IDs in `OPENAQ_LOCATION_IDS` (see `.env.example`).

The notebook writes inside `water_monitor/data/`:

* `santiago.duckdb` — `openaq_locations`, `openaq_all`, `sinca_air`,
  `sinca_24h`, `wq_sma_2026`, `wq_dga_2020_2025`, `wq_sensores_30min`,
  `wq_sensores_diario`, `wq_caudal_lluvia`, `wq_limites`, `wq_superaciones`,
  `wq_estaciones`, `wq_event_summary`, `dga_estaciones_rm`.
* `out/santiago_snapshot_<ts>.{csv,json}` and per-layer CSVs/figures.

`tools/build_notebook.py` regenerates the notebook from source cells,
`tools/test_openaq_path.py` smoke-tests the OpenAQ code path on mocked payloads.

## What the 2026-12-25 snapshot showed

* **Water:** event window 25 Nov – 20 Dec 2026, 9,364 lab results, 1,662
  exceedances filed; 28.8 % of 30-minute samples at Los Almendros below pH 6.5
  (min 4.23); copper peak 642 mg/L = **3,210× the NCh 1333 irrigation limit**
  (0.2 mg/L); 224 of 234 copper results above the limit.
* **Air:** 10 RM stations reporting to SINCA, mean PM2.5 (latest 24 h) 8.5 µg/m³,
  0 stations above the WHO 2021 24 h guideline (15 µg/m³).
* **Gap:** the curated discharge series stops in Aug 2026, so there is no flow
  record to normalise loads against; no open, machine-readable water-chemistry
  source is fresher than the 20 Dec 2026 enforcement record.

## Two things to remember about the water data

1. `bajo_ld = 1` → `valor` is the laboratory **reporting limit**, not a measured
   concentration. Medians sitting on a limit are upper bounds on censoring;
   ratios built from them are lower bounds.
2. `codigo` and `cod_parametro` have leading zeros — load them as text
   (the notebook does).
