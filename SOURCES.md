# Open water-quality sources to contrast Santiago de Chile (checked 2026-12-25)

Short version: **OpenAQ is air only** (no water parameters). For the Mapocho /
Maipo basin the one place with dense recent water chemistry is the curated
enforcement record on Zenodo (item 1). Everything else is either station
metadata, annual/regulatory reporting, or national-network data with a
multi-month lag.

Legend for **Status**: `verified` = I fetched it successfully from this machine
on 2026-12-25; `blocked` = server refused/timed out from a scripted client
(often fine in a browser); `login` = needs free registration.

---

## 1. What is happening in Santiago *right now* (Nov–Dec 2026)

| # | Source | What it gives you | Access | Freshness | Status |
|---|---|---|---|---|---|
| 1 | **Mapocho River 2026 curated record** — Zenodo `10.5281/zenodo.25573961`, CC-BY-4.0 | 30,459 lab determinations, 17 points, 9 Jan–20 Dec 2026 (SMA enforcement sampling around the Los Bronces acid/metal discharge into Estero San Francisco → upper Mapocho); DGA national-network record 2020–2025 (4,963 det.); 30-min pH/conductivity/turbidity sensors 2024–2026 (2 stations); daily discharge + rainfall; DS 53/2013 & NCh 1333 limits; pre-computed exceedances; curation log | Direct download, no key: `https://zenodo.org/api/records/25573961/files/mapocho_datos_y_codigo.zip/content` (10.2 MB; README documents 6 caveats, incl. `bajo_ld` = value is the reporting limit, not a measurement) | to 20 Dec 2026 | **verified** (200, 10.2 MB) |
| 2 | **SMA – Sistema de Seguimiento Ambiental (SSA)** | Primary source behind item 1: RCA compliance reports (self-monitoring lab results) for regulated facilities, including water | Web app `https://ssa.sma.gob.cl` (200, SPA). API `https://api-ssa.sma.gob.cl/api/v1/` is behind ClaveÚnica/Keycloak → no anonymous API; scrape via UI or SNIFA document search, or request data | as filed by operator | web app verified / API **login** |
| 3 | **DGA – Estaciones de Calidad de Aguas** (ArcGIS FeatureServer, owner `DGA_SITMinisterial`) | National water-quality station catalogue: `COD_BNA`, name, comuna, basin/sub-basin, lat/lon, station type, parameter list. 143 stations in Región Metropolitana | Keyless REST: `https://services3.arcgis.com/aSoEm9TBK2shtWjP/arcgis/rest/services/Estaciones_de_Calidad_de_Aguas/FeatureServer/0/query?where=COD_REG='13'&outFields=*&f=json` | catalogue, refreshed periodically | **verified** (143 RM stations) |
| 4 | **DGA – BNA (Banco Nacional de Aguas) consultas** | Historical/current DGA station measurements (the "national network record"), the official long series behind the 2020–2025 part of item 1 | Form app `https://snia.mop.gob.cl/BNAConsultas/reportes` (linked from `https://dga.mop.gob.cl/estadisticas-estaciones-dga/`). JSF/RichFaces + ViewState → scripted GET returns **403**, drive a browser or export manually | station-dependent | root page 200, sub-paths **blocked** to scripts |
| 5 | **DGA – Red hidrométrica / ALERTAS (MOP IDE)** | Station + hydro-meteorological alert layers via MOP's ArcGIS server (flow/level, not concentrations) | `https://rest-sit.mop.gob.cl/arcgis/rest/services/DGA?f=json` (folders: `Red_Hidrometrica`, `ALERTAS`, `ESTACION_EMBALSE`, …) | near real-time alerts | **verified** |
| 6 | **DGA – SAT informes hidrométricos** | Daily/periodic hydrological reports for the basin | `https://snia.mop.gob.cl/sat/site/informes/mapas/mapas.xhtml` | daily | **blocked** to scripts |
| 7 | **SISS – SIPAC (calidad de agua potable)** | Drinking-water quality compliance by commune/utility (Santiago: Aguas Andinas) — the "what came out of the tap" side | `https://sipac.siss.gob.cl` (did not resolve from here). Also `https://www.siss.gob.cl` | annual/semester reports | **blocked** |
| 8 | **Aguas Andinas** (Santiago water utility) | Per-commune potable water quality reports (PDF) | `https://www.aguasandinas.cl` — 403 to scripted clients | periodic | **blocked** (browser) |
| 9 | **RETC – Registro de Emisiones y Transferencias de Contaminantes (MMA)** | Facility-reported annual water pollutant releases/transfers (metals, etc.) — useful to attribute loads upstream | `https://retc.mma.gob.cl` | annual | **verified** (portal 200) |
| 10 | **datos.gob.cl (CKAN, national open-data portal)** | Chilean open datasets incl. DGA/SISS/SMA water tables; CKAN API if reachable | `https://datos.gob.cl/api/3/action/package_search?q=calidad+agua` | varies | **blocked** from this network (000) |
| 11 | **SINIA (MMA)** | Environmental information system, water-quality summaries | `https://snia.mma.gob.cl` | varies | **blocked** from this network |
| 12 | **SINCA (MMA) – air, not water** | Official real-time air quality, 10 RM stations, hourly PM2.5/PM10/NO2/SO2/CO/O3 — keyless and genuinely "right now" | `https://sinca.mma.gob.cl/index.php/json/listadomapa2k19/` (1.4 MB JSON, 121 stations, 10 in RM) | hourly, ~1 d lag on some stations | **verified** |

## 2. Regional / global open water-quality archives

| # | Source | What it gives you | Access | Status |
|---|---|---|---|---|
| 13 | **GRQA v1.4 – Global River Water Quality Archive** (`10.5281/zenodo.15335450`, CC-BY-4.0, 2025-05-04) | Harmonised global river chemistry built from WQP, GEMStat, EEA, … incl. Chilean stations | Zenodo API, no key: `https://zenodo.org/api/records/15335450` — `GRQA_data_v1.4.zip` 1.2 GB, `GRQA_meta_v1.4.zip` 45 MB, `GRQA_data_catalog_v1.4.pdf` | **verified** (API 200) |
| 14 | **GEMStat (UNEP GEMS/Water)** | Global station chemistry incl. Chilean DGA stations | `https://gemstat.org/data/` — Data Portal + custom data request; registration required | **verified** (site 200), data **login** |
| 15 | **Water Quality Portal (USGS + EPA)** | US benchmark: results, stations, activities; fully scriptable, no key | `https://www.waterqualitydata.us/data/Result/search?siteid=...&mimeType=csv&zip=no` (CL filter returns header only — US-only dataset) | **verified** |
| 16 | **USGS NWIS / Water Services** | US gauges + legacy water data; `waterdata.usgs.gov` blocks scripted clients | `https://waterservices.usgs.gov/nwis/site/?format=rdb&sites=01646500` | **verified** |
| 17 | **EEA Waterbase / Water Data (EU)** | EU river/groundwater chemistry + quality | `https://water.europa.eu/freshwater/data-and-maps`, `https://discodata.eea.europa.eu` | 503 during check |
| 18 | **WHO/UNICEF JMP + SDG 6.3.2** | Country-level drinking-water/sanitation and ambient-water-quality indicators (Chile benchmarks) | `https://washdata.org`, UN SDG database API | not probed |
| 19 | **Open coverage audit**: "Global blind spots in open-archive river water-quality monitoring" (`10.5281/zenodo.18464091`, CC-BY-4.0) | Quantifies where open archives have no river monitoring — good framing for why item 1 exists | Zenodo API | **verified** |

## 3. Air: OpenAQ (what the notebook is built around)

OpenAQ v3 is **air only** (pm1, pm25, pm10, bc, no, no2, nox, o3, so2, co) —
it cannot tell you anything about river chemistry. Use it for the "same city,
same hour" contrast.

| Access path | Notes | Status |
|---|---|---|
| **v3 API** `https://api.openaq.org/v3/` | Needs a **free** API key (`X-API-Key` header), instant signup at `https://explore.openaq.org/register`. Endpoints used here: `/locations?coordinates=lat,lon&radius=25000`, `/sensors/{id}/measurements?datetime_from=&datetime_to=`, `/locations/{id}/latest`. Limits ≈ 60 req/min, 2000 req/h | **401 without key**, verified |
| **S3 open archive** `https://openaq-data-archive.s3.amazonaws.com/records/csv.gz/locationid=<ID>/year=<Y>/month=<M>/location-<ID>-<YMMDD>.csv.gz` | Keyless, historical, one gzipped CSV per location-day. Columns: `location_id, sensors_id, location, datetime, lat, lon, parameter, units, value`. Needs known location IDs (get them from the API or from an `explore.openaq.org/locations/<id>` URL) | **verified** (200) |
| v1 / v2 API | Retired (`410 Gone`) | verified |

---

## Practical notes

* **Access reality from a scripted client** (this machine, 2026-12-25):
  reachable and useful — Zenodo, ArcGIS (MOP + DGA `Estaciones_de_Calidad_de_Aguas`),
  SINCA JSON, OpenAQ (with key), OpenAQ S3, WQP, USGS Water Services, GEMStat site,
  RETC portal, SSA web app. Blocked — `datos.gob.cl`, `snia.mma.gob.cl`,
  `bna`/`sat` sub-paths on `snia.mop.gob.cl` (403), `sipac.siss.gob.cl`,
  `aguasandinas.cl` (403), EEA disco data (503).
* **Licences**: Zenodo items are CC-BY-4.0 (attribute authors: Galbán-Malagón,
  Pozo, Pérez-Matus, Chiang, Bahamonde, Rodríguez-Jorquera 2026). OpenAQ is
  CC-BY 4.0 per source. DGA/ArcGIS layers are public-sector open data
  (cite Dirección General de Aguas, MOP).
* **Two traps in the water data**: `bajo_ld = 1` means `valor` is the
  laboratory reporting limit, not a measured concentration (so medians sitting
  on the limit are upper bounds on censoring); and `codigo` / `cod_parametro`
  carry leading zeros — load them as text.
