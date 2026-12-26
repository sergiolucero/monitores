"""Genera openaq_duckdb_santiago.ipynb (ejecutar: python tools/build_notebook.py)."""
from pathlib import Path

import nbformat as nbf

nb = nbf.v4.new_notebook()
C = []          # cells
md = lambda s: C.append(nbf.v4.new_markdown_cell(s.strip("\n")))
code = lambda s: C.append(nbf.v4.new_code_cell(s.strip("\n")))

md(r"""
# Santiago, ahora mismo — OpenAQ (aire) × Mapocho (agua) en DuckDB

Un cuaderno, dos flujos respaldados por DuckDB sobre datos abiertos de Santiago de Chile:

| Capa | Fuente | ¿Requiere clave? | Frescura |
|---|---|---|---|
| **Aire** | API v3 de OpenAQ (o archivo S3 sin clave de OpenAQ) | clave gratuita (`explore.openaq.org/register`) | horaria |
| **Aire (oficial, sin clave)** | SINCA — estaciones en tiempo real MMA Chile, 10 en la Región Metropolitana | ninguna | horaria, ~1 día de rezago |
| **Agua** | Registro curado Mapocho nov–dic 2026 (Zenodo `10.5281/zenodo.25573961`, CC-BY-4.0): 30.459 determinaciones de laboratorio en 17 puntos, sensores de pH/conductividad/turbidez cada 30 min, caudal, lluvia, límites DS 53 / NCh 1333 | ninguna | hasta el 20 dic 2026 |
| **Agua (catálogo de estaciones)** | DGA *Estaciones de Calidad de Aguas* (ArcGIS REST) | ninguna | catálogo vivo |

Por qué esta combinación: el registro Mapocho existe porque entre el 25 nov y el 20 dic 2026
la operación de cobre Los Bronces descargó solución ácida rica en metales en el Estero
San Francisco, afluente de cabecera del río que cruza Santiago, y seis plantas de agua
potable suspendieron operación. El regulador obligó a muestrear casi a diario 17 puntos,
produciendo el registro de calidad de agua más denso que ha tenido la cuenca. Mientras tanto
el aire sobre la misma ciudad se mide cada hora, abiertamente y gratis. Este cuaderno junta
ambos en un archivo DuckDB para compararlos sin salir de SQL.

**Para ejecutarlo:** abre el cuaderno y *Run All*. Sin clave de OpenAQ las celdas de OpenAQ
se omiten con instrucciones y todo lo demás corre con datos en vivo. Ver `SOURCES.md` para
el catálogo completo de fuentes y notas de acceso.
""")

md("## 0. Setup")

code(r'''
import html, io, json, os, re, time, zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import duckdb
import matplotlib.pyplot as plt
import pandas as pd
import requests

ROOT  = Path.cwd()
DATA  = ROOT / "data"
RAW   = DATA / "raw"
CACHE = DATA / "cache"
OUT   = DATA / "out"
for p in (DATA, RAW, CACHE, OUT):
    p.mkdir(parents=True, exist_ok=True)

# --- knobs ------------------------------------------------------------------
LAT, LON     = -33.4489, -70.6693     # Plaza de Armas, Santiago
RADIUS_M     = 25_000                 # OpenAQ search radius
DAYS         = 14                     # OpenAQ look-back window
MAX_SENSORS  = 40                     # API budget: ~1 req/s, 2000 req/h
MAX_PAGES    = 3                      # pages of 1000 measurements per sensor
EVENT_START  = "2026-11-25"           # Los Bronces -> Estero San Francisco
EVENT_END    = "2026-12-20"           # last curated lab date
PRE_START    = "2026-09-01"           # pre-event baseline window
PRE_END      = "2026-11-24"

def load_dotenv(path: Path = Path(".env")) -> None:
    """Read KEY=VALUE lines from .env next to the notebook (no dependency)."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

load_dotenv()
OPENAQ_API_KEY   = os.environ.get("OPENAQ_API_KEY", "").strip()
LOCATION_IDS_ENV = [x for x in os.environ.get("OPENAQ_LOCATION_IDS", "").replace(" ", "").split(",") if x]

NOW_UTC = datetime.now(timezone.utc)
EPOCH   = NOW_UTC.strftime("%Y%m%dT%H%MZ")

con = duckdb.connect(str(DATA / "santiago.duckdb"))
pd.set_option("display.width", 200)
pd.set_option("display.max_columns", 60)

print("duckdb      :", duckdb.__version__)
print("now (UTC)   :", NOW_UTC.strftime("%Y-%m-%d %H:%M"))
print("duckdb file :", DATA / "santiago.duckdb")
print("OpenAQ key  :", "found" if OPENAQ_API_KEY else "MISSING -> https://explore.openaq.org/register (free, 30 s)")
print("location ids:", LOCATION_IDS_ENV or "none (optional, for keyless S3 mode)")
''')

code(r'''
SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "santiago-wq-snapshot/1.0 (duckdb notebook; +https://openaq.org)",
    "Accept": "application/json, text/csv, */*",
})

def http_get(url, *, params=None, headers=None, tries=4, timeout=60, sleep=1.0):
    """GET with backoff. 4xx (except 429) fail fast; the error text is preserved."""
    last = None
    for i in range(tries):
        try:
            r = SESSION.get(url, params=params, headers=headers, timeout=timeout)
            if r.status_code == 200:
                return r
            last = f"HTTP {r.status_code}: {r.text[:200].strip()}"
            if r.status_code in (400, 401, 403, 404):
                break
        except Exception as e:                                  # network / timeout
            last = repr(e)
        time.sleep(sleep * 2 ** i)
    raise RuntimeError(f"GET {url} failed -> {last}")

def q(sql: str) -> pd.DataFrame:
    """Run SQL in DuckDB and return a pandas DataFrame."""
    return con.sql(sql).df()

def has_rows(table: str) -> bool:
    try:
        return q(f"SELECT count(*) AS n FROM {table}")["n"].iloc[0] > 0
    except Exception:
        return False

def show(df: pd.DataFrame, n: int = 25):
    display(df.head(n))
''')

md(r"""
## 1. OpenAQ v3 — calidad del aire alrededor de Santiago

OpenAQ **no tiene parámetros de agua** (sirve pm1/pm2.5/pm10/bc/no/no2/nox/o3/so2/co).
Dos formas de acceso, ambas implementadas abajo:

* **Con clave gratuita** — `/locations` descubre cada monitor en 25 km y luego
  `/sensors/{id}/measurements` descarga los últimos 14 días. Obtén una clave en
  `https://explore.openaq.org/register` y pon `OPENAQ_API_KEY=...` en `.env`
  (o expórtala) junto a este cuaderno.
* **Sin clave** — el archivo público S3
  (`openaq-data-archive.s3.amazonaws.com/records/csv.gz/locationid=…`) solo necesita
  IDs de ubicación, que puedes copiar de una URL `explore.openaq.org/locations/<id>`
  hacia `OPENAQ_LOCATION_IDS=1234,5678`.
""")

code(r'''
def openaq_api(path: str, **params):
    if not OPENAQ_API_KEY:
        raise RuntimeError("OPENAQ_API_KEY is not set")
    r = http_get(f"https://api.openaq.org/v3/{path}",
                 params=params, headers={"X-API-Key": OPENAQ_API_KEY}, timeout=90)
    return r.json()

PARAM_NAMES = {
    "0001": "SO2", "0003": "NO2", "0004": "CO", "0008": "O3",
    "PM25": "PM2.5", "PM10": "PM10",
}

openaq_locations = pd.DataFrame()

if OPENAQ_API_KEY:
    payload = openaq_api("locations", coordinates=f"{LAT},{LON}", radius=RADIUS_M,
                         limit=100, page=1)
    (RAW / "openaq_locations.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    rows = []
    for loc in payload.get("results", []):
        for s in loc.get("sensors", []) or []:
            p = s.get("parameter") or {}
            rows.append({
                "location_id": loc.get("id"),
                "location":    loc.get("name"),
                "locality":    loc.get("locality"),
                "country":     (loc.get("country") or {}).get("code"),
                "lat":         (loc.get("coordinates") or {}).get("latitude"),
                "lon":         (loc.get("coordinates") or {}).get("longitude"),
                "is_monitor":  loc.get("isMonitor"),
                "timezone":    loc.get("timezone"),
                "sensor_id":   s.get("id"),
                "parameter":   p.get("name"),
                "units":       p.get("units"),
                        })
    openaq_locations = pd.DataFrame(rows)
    con.register("_loc_df", openaq_locations)
    con.sql("CREATE OR REPLACE TABLE openaq_locations AS SELECT * FROM _loc_df")
    print(f"{payload.get('meta', {}).get('found', len(payload.get('results', [])))} locations near Santiago, "
          f"{len(openaq_locations)} sensors")
    display(q("""SELECT parameter, units, count(*) AS sensors, count(DISTINCT location_id) AS locations
                 FROM openaq_locations GROUP BY 1,2 ORDER BY 3 DESC"""))
else:
    print("No OPENAQ_API_KEY -> skipping live OpenAQ discovery.")
    print("  1) register free: https://explore.openaq.org/register")
    print("  2) echo OPENAQ_API_KEY=xxxx > .env   (or set OPENAQ_LOCATION_IDS=1234,5678 for keyless S3 mode)")
''')

code(r'''
# --- measurements: last DAYS days for the most useful sensors -----------------
meas_dir = RAW / "openaq_meas"
meas_dir.mkdir(parents=True, exist_ok=True)

if OPENAQ_API_KEY and has_rows("openaq_locations"):
    sensors = q(f"""
        SELECT sensor_id, any_value(parameter) AS parameter, any_value(units) AS units
        FROM openaq_locations
        WHERE parameter IN ('pm25','pm10','no2','o3','so2','co')
        GROUP BY sensor_id
        ORDER BY CASE any_value(parameter)
                   WHEN 'pm25' THEN 0 WHEN 'pm10' THEN 1 WHEN 'no2' THEN 2 ELSE 3 END, sensor_id
        LIMIT {MAX_SENSORS}""")

    dt_from = (NOW_UTC - timedelta(days=DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    dt_to   = NOW_UTC.strftime("%Y-%m-%dT%H:%M:%SZ")
    calls, kept = 0, 0

    for _, row in sensors.iterrows():
        sid, recs = int(row["sensor_id"]), []
        for page in range(1, MAX_PAGES + 1):
            js = openaq_api(f"sensors/{sid}/measurements", datetime_from=dt_from,
                            datetime_to=dt_to, limit=1000, page=page)
            calls += 1
            time.sleep(1.05)                      # stay under 60 req/min
            res = js.get("results", [])
            for m in res:
                per = m.get("period") or {}
                dfm = per.get("datetimeFrom") or {}
                recs.append({
                    "sensor_id": sid,
                    "location_id": m.get("locationsId") or m.get("locationId"),
                    "parameter": (m.get("parameter") or {}).get("name") or row["parameter"],
                    "units": (m.get("parameter") or {}).get("units") or row["units"],
                    "value": m.get("value"),
                    "datetime_utc": dfm.get("utc"),
                    "datetime_local": dfm.get("local"),
                })
            if len(res) < 1000 or page * 1000 >= (js.get("meta") or {}).get("found", 0):
                break
        if recs:
            with open(meas_dir / f"sensor-{sid}.ndjson", "w", encoding="utf-8") as fh:
                for r in recs:
                    fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            kept += len(recs)

    files = sorted(p.name for p in meas_dir.glob("sensor-*.ndjson"))
    if files:
        con.sql(f"""
            CREATE OR REPLACE TABLE openaq_measurements AS
            SELECT sensor_id, location_id, parameter, units,
                   TRY_CAST(value AS DOUBLE)               AS value,
                   TRY_CAST(datetime_utc AS TIMESTAMPTZ)   AS ts_utc,
                   TRY_CAST(datetime_local AS VARCHAR)     AS ts_local
            FROM read_json_auto('{meas_dir.as_posix()}/sensor-*.ndjson', union_by_name = true)""")
        print(f"{calls} API calls, {kept:,} measurements from {len(files)} sensors")
        display(q("""SELECT parameter, count(*) AS readings, min(ts_utc) AS first_ts,
                            max(ts_utc) AS last_ts FROM openaq_measurements
                     GROUP BY 1 ORDER BY 2 DESC"""))
else:
    print("OpenAQ measurements skipped -> no key (see previous cell) or empty location list.")
''')

code(r'''
# --- keyless path: OpenAQ public S3 archive --------------------------------
# One gzipped CSV per (location, day). Needs location IDs (OPENAQ_LOCATION_IDS=...).
s3_dir = RAW / "openaq_s3"
s3_dir.mkdir(parents=True, exist_ok=True)

def s3_archive_url(location_id: int, day) -> str:
    return ("https://openaq-data-archive.s3.amazonaws.com/records/csv.gz/"
            f"locationid={location_id}/year={day:%Y}/month={day:%m}/"
            f"location-{location_id}-{day:%Y%m%d}.csv.gz")

if LOCATION_IDS_ENV and not has_rows("openaq_measurements"):
    start = (NOW_UTC - timedelta(days=DAYS)).date()
    end   = NOW_UTC.date()
    got = 0
    for lid in LOCATION_IDS_ENV:
        d = start
        while d <= end:
            r = SESSION.get(s3_archive_url(lid, d), timeout=60)
            if r.status_code == 200 and r.content:
                (s3_dir / f"location-{lid}-{d:%Y%m%d}.csv.gz").write_bytes(r.content)
                got += 1
            d += timedelta(days=1)
    if got:
        con.sql(f"""
            CREATE OR REPLACE TABLE openaq_archive AS
            SELECT CAST(location_id AS BIGINT) AS location_id,
                   CAST(sensors_id AS BIGINT)  AS sensor_id,
                   location, TRY_CAST(datetime AS TIMESTAMPTZ) AS ts_utc,
                   TRY_CAST(lat AS DOUBLE) AS lat, TRY_CAST(lon AS DOUBLE) AS lon,
                   parameter, units, TRY_CAST(value AS DOUBLE) AS value
            FROM read_csv_auto('{s3_dir.as_posix()}/*.csv.gz',
                               types = {{'location_id':'VARCHAR','sensors_id':'VARCHAR'}},
                               union_by_name = true)""")
        print(f"S3 archive: {got} location-days, {q('SELECT count(*) n FROM openaq_archive')['n'][0]:,} rows")
        display(q("""SELECT location, parameter, count(*) AS readings, max(ts_utc) AS last_ts
                     FROM openaq_archive GROUP BY 1,2 ORDER BY 3 DESC LIMIT 15"""))
else:
    print("S3 archive path idle (only used when OPENAQ_API_KEY is absent and OPENAQ_LOCATION_IDS is set).")
''')

code(r'''
# --- one tidy view over whichever OpenAQ flavour we have --------------------
src_sql = None
if has_rows("openaq_measurements"):
    src_sql = """SELECT 'api' AS origin, sensor_id, location_id, parameter, units, value, ts_utc
                 FROM openaq_measurements"""
elif has_rows("openaq_archive"):
    src_sql = """SELECT 's3' AS origin, sensor_id, location_id, parameter, units, value, ts_utc
                 FROM openaq_archive"""

if src_sql:
    con.sql(f"CREATE OR REPLACE TABLE openaq_all AS {src_sql}")
    # attach station names when the API catalogue exists
    if has_rows("openaq_locations"):
        con.sql("""CREATE OR REPLACE TABLE openaq_all AS
                   SELECT a.*, l.location, l.locality, l.lat, l.lon
                   FROM openaq_all a LEFT JOIN openaq_locations l USING (sensor_id)""")
    print("openaq_all rows:", q("SELECT count(*) n FROM openaq_all")["n"][0])
else:
    print("openaq_all: nothing to build (needs a key or OPENAQ_LOCATION_IDS).")
''')

md(r"""
## 2. SINCA (MMA) — calidad del aire oficial de Chile, sin clave

`https://sinca.mma.gob.cl/index.php/json/listadomapa2k19/` (con `mapa` en minúsculas) devuelve
un JSON con las 121 estaciones chilenas; 10 están en la Región Metropolitana y
traen PM2.5 / PM10 / NO2 / SO2 / CO / O3 horarios. Como SINCA no requiere clave y es
oficial, es el respaldo que permite a este cuaderno producir números en vivo incluso
sin clave de OpenAQ.
""")

code(r'''
SINCA_URL = "https://sinca.mma.gob.cl/index.php/json/listadomapa2k19/"
sinca_rows = []
r = http_get(SINCA_URL, timeout=90)
(RAW / f"sinca_{EPOCH}.json").write_bytes(r.content)
stations = r.json()

for st in stations:
    if "Metropolitana" not in (st.get("region") or ""):
        continue
    for rt in st.get("realtime") or []:
        code = rt.get("code")
        for row in (rt.get("info") or {}).get("rows") or []:
            c = row.get("c") or []
            if len(c) < 2:
                continue
            raw    = str(c[3].get("v")) if len(c) > 3 else ""
            detail = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw))).strip()
            # c[1] is SINCA's plotted index; the real concentration sits in the tooltip HTML:
            #   <strong>11 &micro;g&#8260;m<sup>3</sup></strong> 22 ICAP ...
            flat = (raw.replace("&micro;", "µ").replace("&#8260;", "/")
                       .replace("<sup>3</sup>", "3").replace("</strong>", " "))
            m = re.search(r"([\d.,]+)\s*(µg/m3|mg/m3|ppmv|ppbv)", flat)
            conc = float(m.group(1).replace(",", ".")) if m else None
            unit = m.group(2) if m else None
            sinca_rows.append({
                "station_key": st.get("key"),
                "station":     st.get("nombre"),
                "comuna":      st.get("comuna"),
                "network":     st.get("red"),
                "lat":         st.get("latitud"),
                "lon":         st.get("longitud"),
                "parameter":   PARAM_NAMES.get(code, code),
                "fecha_hora":  c[0].get("v"),
                "value":       conc,
                "unit":        unit,
                "icap":        c[1].get("v"),
                "level_color": c[2].get("v") if len(c) > 2 else None,
                "detail":      detail,
            })

sinca_air = pd.DataFrame(sinca_rows)
con.register("_sinca_df", sinca_air)
con.sql("""CREATE OR REPLACE TABLE sinca_air AS
           SELECT *, TRY_CAST(fecha_hora AS TIMESTAMP) AS ts_local,
                     TRY_CAST(value AS DOUBLE) AS val,
                     TRY_CAST(icap AS DOUBLE) AS icap_val
           FROM _sinca_df""")
print(f"{stations.__len__()} stations nationally, {sinca_air['station'].nunique()} in RM, "
      f"{len(sinca_air):,} hourly rows, latest {sinca_air['fecha_hora'].max()}")
display(q("""SELECT station, comuna, string_agg(DISTINCT parameter, ', ' ORDER BY parameter) AS parameters,
                    max(ts_local) AS latest
             FROM sinca_air GROUP BY 1,2 ORDER BY 1"""))
''')

md(r"""
## 3. Agua — registro Mapocho nov–dic 2026 (Zenodo, CC-BY-4.0)

ZIP de 10,2 MB, descargado una vez y cacheado en `data/cache/`. Tablas cargadas en
DuckDB:

| Tabla DuckDB | Archivo | Filas |
|---|---|---|
| `wq_sma_2026` | `laboratorio_sma_2026.csv` — muestreo de fiscalización SMA, 17 puntos, 9 ene–20 dic 2026 | ~30,5k |
| `wq_dga_2020_2025` | `laboratorio_dga_2020-2025.csv` — red nacional, 12 estaciones | ~5k |
| `wq_sensores_30min` | `sensores_30min_2024-2026.csv` — pH / CE / turbidez, 2 estaciones | ~44,5k |
| `wq_sensores_diario` | `sensores_diario_2020-2026.csv` | ~2,3k |
| `wq_caudal_lluvia` | `caudal_lluvia_diario_2020-2026.csv` — caudal (m³/s) + lluvia | ~21,5k |
| `wq_limites` | `normas_limites.csv` — límites DS 53/2013 y NCh 1333 | 53 |
| `wq_superaciones` | `superaciones.csv` — superaciones precalculadas | ~4,5k |
| `wq_estaciones` | `estaciones.csv` — 23 estaciones, coordenadas, sensores | 23 |

Dos trampas del README: `bajo_ld = 1` significa que `valor` es el **límite de reporte**
del laboratorio, no una medición; y `codigo` / `cod_parametro` tienen ceros a la izquierda
(cargados como VARCHAR).
""")

code(r'''
ZENODO_ZIP = ("https://zenodo.org/api/records/25573961/files/"
              "mapocho_datos_y_codigo.zip/content")
zip_path = CACHE / "mapocho_datos_y_codigo.zip"
extract  = CACHE / "mapocho"

if not (extract / "datos" / "laboratorio_sma_2026.csv").exists():
    if not zip_path.exists():
        print("downloading 10.2 MB from Zenodo ...")
        with SESSION.get(ZENODO_ZIP, stream=True, timeout=300) as resp:
            resp.raise_for_status()
            with open(zip_path, "wb") as fh:
                for chunk in resp.iter_content(1 << 20):
                    fh.write(chunk)
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(extract)
print("cached at", extract)

D = (extract / "datos").as_posix()
TYPES = {'codigo': 'VARCHAR', 'cod_parametro': 'VARCHAR'}

def load_csv(table: str, name: str, types: dict | None = None):
    # only pass types for columns that actually exist in this file
    header = (extract / "datos" / name).read_text(encoding="utf-8").splitlines()[0]
    cols = {c.strip().strip('"') for c in header.split(",")}
    t = {k: v for k, v in (types or TYPES).items() if k in cols}
    con.sql(f"""CREATE OR REPLACE TABLE {table} AS
                SELECT * FROM read_csv_auto('{D}/{name}', header = true,
                                            types = {t}, sample_size = -1)""")
    n = q(f"SELECT count(*) n FROM {table}")["n"][0]
    print(f"{table:22s} {n:7,d} rows")

load_csv("wq_sma_2026",       "laboratorio_sma_2026.csv")
load_csv("wq_dga_2020_2025",  "laboratorio_dga_2020-2025.csv")
load_csv("wq_sensores_30min", "sensores_30min_2024-2026.csv")
load_csv("wq_sensores_diario","sensores_diario_2020-2026.csv")
load_csv("wq_caudal_lluvia",  "caudal_lluvia_diario_2020-2026.csv")
load_csv("wq_limites",        "normas_limites.csv")
load_csv("wq_superaciones",   "superaciones.csv")
load_csv("wq_estaciones",     "estaciones.csv")

display(q("""SELECT nombre, fuente, lat, lon, tiene_laboratorio,
                    tiene_sensor_calidad, area_ds53
             FROM wq_estaciones ORDER BY fuente, nombre"""))
''')

md(r"""
## 4. Catálogo de estaciones DGA para la Región Metropolitana (ArcGIS, sin clave)

`Estaciones_de_Calidad_de_Aguas` es la capa pública de estaciones de la DGA (`COD_REG='13'` →
143 estaciones). Son metadatos (sin concentraciones), pero indican qué estaciones
existen en la cuenca Maipo/Mapocho, qué miden y dónde están — la llave de unión con las
descargas BNA de la DGA para lo que el registro Zenodo no cubre.
""")

code(r'''
DGA_LAYER = ("https://services3.arcgis.com/aSoEm9TBK2shtWjP/arcgis/rest/services/"
             "Estaciones_de_Calidad_de_Aguas/FeatureServer/0/query")
fields = ("COD_BNA,NOM_ESTACION,COMUNA,PROVINCIA,NOM_CUEN,NOM_SUBC,NOM_SSUBC,"
          "LATITUD,LONGITUD,ALTITUD_MSNM,TIPO_ESTACION_00,PARAMETROS,FECHA_INSTALACION")
dga_records, offset = [], 0
while True:
    js = http_get(DGA_LAYER, params={
        "where": "COD_REG='13'", "outFields": fields, "returnGeometry": "false",
        "resultRecordCount": 1000, "resultOffset": offset, "f": "json"}).json()
    feats = js.get("features", [])
    dga_records += [f["attributes"] for f in feats]
    if len(feats) < 1000:
        break
    offset += 1000

dga_rm = pd.DataFrame(dga_records)
con.register("_dga_df", dga_rm)
con.sql("""CREATE OR REPLACE TABLE dga_estaciones_rm AS
           SELECT COD_BNA AS cod_bna, NOM_ESTACION AS estacion, COMUNA AS comuna,
                  NOM_CUEN AS cuenca, NOM_SUBC AS subcuenca, NOM_SSUBC AS subsubcuenca,
                  TRY_CAST(LATITUD AS DOUBLE) AS lat, TRY_CAST(LONGITUD AS DOUBLE) AS lon,
                  TRY_CAST(ALTITUD_MSNM AS DOUBLE) AS altitud_m,
                  TIPO_ESTACION_00 AS tipo, PARAMETROS AS parametros
           FROM _dga_df""")
print("RM stations:", len(dga_rm))
display(q("""SELECT cuenca, subcuenca, count(*) AS stations
             FROM dga_estaciones_rm GROUP BY 1,2 ORDER BY 3 DESC LIMIT 12"""))
display(q("""SELECT estacion, comuna, subcuenca, round(lat,4) AS lat, round(lon,4) AS lon
             FROM dga_estaciones_rm
             WHERE subcuenca ILIKE '%mapocho%' OR estacion ILIKE '%mapocho%'
             ORDER BY subcuenca, estacion LIMIT 20"""))
''')

md(r"""
## 5. Aire, ahora mismo — horario → promedios de 24 h vs guías OMS 2021

Guías OMS 2021 de corto plazo: **PM2.5 15 µg/m³** y **PM10 45 µg/m³** (promedios de 24 horas).
La comparación aquí usa datos horarios convertidos al último tramo de 24 h por estación,
así que tómala como indicativa, no de cumplimiento (el DS 12/2021 chileno usa sus propios
límites y bandas ICAP, ya calculados en el campo `detail` de SINCA).
""")

code(r'''
con.sql("""CREATE OR REPLACE TABLE sinca_24h AS
WITH t AS (SELECT max(ts_local) AS tmax FROM sinca_air)
SELECT station, comuna, parameter,
       max(ts_local)                        AS latest_ts,
       arg_max(val, ts_local)               AS latest_value,
       round(avg(val), 1)                   AS mean_24h,
       count(*)                             AS n_hours,
       arg_max(detail, ts_local)            AS official_label
FROM sinca_air, t
WHERE ts_local >= t.tmax - INTERVAL 24 HOUR AND val IS NOT NULL
GROUP BY 1,2,3""")

air_now = q("""
SELECT station, comuna, parameter, latest_ts, latest_value, mean_24h, n_hours,
       CASE WHEN parameter = 'PM2.5' AND mean_24h > 15 THEN 'ABOVE WHO 24h (15)'
            WHEN parameter = 'PM10'  AND mean_24h > 45 THEN 'ABOVE WHO 24h (45)'
            ELSE '' END AS who_flag,
       official_label
FROM sinca_24h
WHERE parameter IN ('PM2.5','PM10')
ORDER BY parameter, mean_24h DESC""")

print("RM particulate matter, latest 24 h:")
show(air_now, 25)
print("\nAll pollutants, latest hour per station (first 15 rows):")
show(q("""SELECT parameter, station, comuna, latest_ts, latest_value, official_label
          FROM sinca_24h ORDER BY parameter, latest_value DESC"""), 15)
''')

md(r"""
## 6. OpenAQ, misma ciudad — estación × contaminante, último vs días previos

Solo corre cuando una clave de OpenAQ (o `OPENAQ_LOCATION_IDS`) aportó datos en §1.
""")

code(r'''
if has_rows("openaq_all"):
    con.sql("""CREATE OR REPLACE TABLE openaq_24h AS
    WITH t AS (SELECT max(ts_utc) AS tmax FROM openaq_all)
    SELECT sensor_id, any_value(location_id) AS location_id, parameter, any_value(units) AS units,
           max(ts_utc)                                                     AS latest_ts,
           arg_max(value, ts_utc)                                          AS latest_value,
           round(avg(value) FILTER (WHERE ts_utc >= t.tmax - INTERVAL 24 HOUR), 1) AS mean_24h,
           round(avg(value) FILTER (WHERE ts_utc <  t.tmax - INTERVAL 24 HOUR), 1) AS mean_before,
           count(*) FILTER (WHERE ts_utc >= t.tmax - INTERVAL 24 HOUR)     AS n_24h
    FROM openaq_all, t
    WHERE value IS NOT NULL AND value >= 0
    GROUP BY sensor_id, parameter""")

    tbl = q("""SELECT o.parameter, o.units, coalesce(l.location, 'location ' || o.location_id) AS location,
                      o.latest_value, o.mean_24h, o.mean_before,
                      round(o.mean_24h / NULLIF(o.mean_before, 0), 2) AS ratio_vs_before,
                      o.n_24h, o.latest_ts
               FROM openaq_24h o
               LEFT JOIN openaq_locations l ON l.sensor_id = o.sensor_id
               ORDER BY o.parameter, o.mean_24h DESC""")
    display(tbl)
else:
    print("No OpenAQ rows -> skipped. (SINCA numbers above are the keyless equivalent.)")
''')

md(r"""
## 7. Agua, ahora mismo — evento vs línea base previa en el Mapocho

Ventana del evento: **2026-11-25 → 2026-12-20**. Línea base previa: **2026-09-01 → 2026-11-24**.
Se usan medianas porque los datos están censurados (`bajo_ld = 1` → el valor es el
límite de reporte) y tienen colas pesadas. Las razones solo se calculan donde la mediana
de la línea base es mayor que cero; donde la línea base cae en un límite de reporte, la
razón es una **cota inferior**.
""")

code(r'''
con.sql(f"""CREATE OR REPLACE TABLE wq_event_summary AS
WITH lab AS (
    SELECT punto, parametro, unidad, TRY_CAST(valor AS DOUBLE) AS v,
           TRY_CAST(bajo_ld AS INT) AS censored, TRY_CAST(fecha AS DATE) AS fecha
    FROM wq_sma_2026
)
SELECT parametro, unidad,
       count(*) FILTER (WHERE fecha BETWEEN DATE '{PRE_START}' AND DATE '{PRE_END}')            AS n_pre,
       median(v) FILTER (WHERE fecha BETWEEN DATE '{PRE_START}' AND DATE '{PRE_END}')           AS median_pre,
       count(*) FILTER (WHERE fecha BETWEEN DATE '{EVENT_START}' AND DATE '{EVENT_END}')        AS n_event,
       median(v) FILTER (WHERE fecha BETWEEN DATE '{EVENT_START}' AND DATE '{EVENT_END}')       AS median_event,
       max(v)    FILTER (WHERE fecha BETWEEN DATE '{EVENT_START}' AND DATE '{EVENT_END}')       AS max_event,
       round(sum(censored) FILTER (WHERE fecha >= DATE '{EVENT_START}') * 100.0
             / NULLIF(count(*) FILTER (WHERE fecha >= DATE '{EVENT_START}'), 0), 1)             AS pct_censored_event
FROM lab
GROUP BY 1,2""")

summary = q("""
SELECT parametro, unidad, n_pre, round(median_pre, 4) AS median_pre,
       n_event, round(median_event, 4) AS median_event, round(max_event, 4) AS max_event,
       round(median_event / NULLIF(median_pre, 0), 2) AS ratio_event_pre,
       pct_censored_event
FROM wq_event_summary
WHERE n_event >= 20 AND median_pre IS NOT NULL
ORDER BY ratio_event_pre DESC NULLS LAST""")

print("Event vs pre-event median, by parameter (sorted by ratio):")
show(summary, 25)
''')

code(r'''
# --- the same contrast, point by point, for copper -------------------------
cu_by_point = q(f"""
SELECT punto,
       count(*) FILTER (WHERE fecha BETWEEN DATE '{PRE_START}' AND DATE '{PRE_END}')  AS n_pre,
       round(median(valor) FILTER (WHERE fecha BETWEEN DATE '{PRE_START}' AND DATE '{PRE_END}'), 4) AS cu_pre_mgL,
       count(*) FILTER (WHERE fecha BETWEEN DATE '{EVENT_START}' AND DATE '{EVENT_END}') AS n_event,
       round(median(valor) FILTER (WHERE fecha BETWEEN DATE '{EVENT_START}' AND DATE '{EVENT_END}'), 4) AS cu_event_mgL,
       round(max(valor) FILTER (WHERE fecha BETWEEN DATE '{EVENT_START}' AND DATE '{EVENT_END}'), 4)    AS cu_max_mgL
FROM wq_sma_2026
WHERE parametro = 'Cobre Total'
GROUP BY punto
HAVING count(*) FILTER (WHERE fecha BETWEEN DATE '{EVENT_START}' AND DATE '{EVENT_END}') > 0
ORDER BY cu_event_mgL DESC NULLS LAST""")
print("Copper (total), mg/L — NCh 1333 irrigation limit = 0.2 mg/L:")
display(cu_by_point)

# --- how far above the legal limits did the event go? ----------------------
exceed = q(f"""
WITH lim AS (
    -- wq_limites uses sentence case ("Cobre total"); the lab files use title case
    SELECT lower(parametro) AS p, TRY_CAST(maximo AS DOUBLE) AS limite_max,
           unidad AS limit_unit
    FROM wq_limites
    WHERE norma = 'NCh 1333 riego'
),
ev AS (
    SELECT lower(parametro) AS p, parametro, unidad, TRY_CAST(valor AS DOUBLE) AS v
    FROM wq_sma_2026
    WHERE TRY_CAST(fecha AS DATE) BETWEEN DATE '{EVENT_START}' AND DATE '{EVENT_END}'
)
SELECT min(ev.parametro) AS parametro, min(ev.unidad) AS unidad,
       min(lim.limite_max) AS limite_max,
       count(*)                                  AS n_results,
       round(quantile_cont(ev.v, 0.5), 4)        AS median_event,
       round(max(ev.v), 4)                       AS max_event,
       round(max(ev.v) / NULLIF(min(lim.limite_max), 0), 1) AS peak_x_limit,
       count(*) FILTER (WHERE ev.v > lim.limite_max)   AS n_above_limit
FROM ev JOIN lim ON ev.p = lim.p
WHERE lim.limite_max IS NOT NULL AND lim.limite_max > 0
GROUP BY ev.p
HAVING count(*) FILTER (WHERE ev.v > lim.limite_max) > 0
ORDER BY peak_x_limit DESC NULLS LAST""")
print("Parameters above their NCh 1333 irrigation limit during the event (25 Nov - 20 Dec 2026):")
show(exceed, 20)
''')

code(r'''
# --- the pre-computed exceedances shipped with the record ------------------
recent_sup = q(f"""
SELECT fuente, norma, parametro, punto, fecha, hora,
       round(TRY_CAST(valor AS DOUBLE), 4)      AS valor,
       round(TRY_CAST(limite AS DOUBLE), 4)     AS limite,
       round(TRY_CAST(veces_limite AS DOUBLE), 2) AS veces_limite
FROM wq_superaciones
WHERE TRY_CAST(fecha AS DATE) BETWEEN DATE '{EVENT_START}' AND DATE '{EVENT_END}'
ORDER BY veces_limite DESC NULLS LAST
LIMIT 20""")
print("Top exceedances 25 Nov – 20 Dec 2026 (from superaciones.csv):")
show(recent_sup, 20)
print(q(f"""SELECT fuente, norma, count(*) AS exceedances_since_event
           FROM wq_superaciones
           WHERE TRY_CAST(fecha AS DATE) >= DATE '{EVENT_START}'
           GROUP BY 1,2 ORDER BY 3 DESC"""))
''')

md(r"""
## 8. El registro de sensores — pH y turbidez cada 30 minutos, y caudal

Dos estaciones DGA tienen sensores cada 30 minutos: `Río Mapocho en Los Almendros`
(05722002, aguas abajo de la junta, zona de vigilancia MP-1) y
`Río San Francisco antes junta Estero Yerba Loca`. El DS 53/2013 exige pH 6,5–8,5.
""")

code(r'''
con.sql("""CREATE OR REPLACE TABLE wq_sensors_norm AS
SELECT codigo, estacion, TRY_CAST(fecha_hora AS TIMESTAMP) AS ts,
       TRY_CAST(ph AS DOUBLE) AS ph,
       TRY_CAST(conductividad_uS_cm AS DOUBLE) AS ec_uS_cm,
       TRY_CAST(turbiedad_ntu AS DOUBLE) AS turb_ntu
FROM wq_sensores_30min""")

daily = q(f"""
SELECT estacion, CAST(ts AS DATE) AS dia,
       round(min(ph), 2)  AS ph_min, round(avg(ph), 2) AS ph_mean,
       round(avg(ec_uS_cm), 0) AS ec_mean,
       round(max(turb_ntu), 0) AS turb_max_ntu,
       count(*) AS samples
FROM wq_sensors_norm
WHERE ts >= DATE '2026-11-18'
GROUP BY 1,2 ORDER BY 1,2""")
print("Daily sensor summary, 18 Nov -> end of record:")
show(daily, 40)

print("Event window vs DS 53/2013 (pH 6.5-8.5; only the Los Almendros station is in MP-1):")
print(q(f"""
SELECT estacion,
       count(*)                                                          AS samples_30min,
       count(DISTINCT CAST(ts AS DATE))                                  AS days,
       round(min(ph), 2)                                                 AS ph_min,
       round(quantile_cont(ph, 0.05), 2)                                 AS ph_p05,
       count(*) FILTER (WHERE ph < 6.5)                                  AS samples_below_ph_6_5,
       round(100.0 * count(*) FILTER (WHERE ph < 6.5) / count(*), 1)     AS pct_below_ph_6_5,
       round(max(turb_ntu), 0)                                           AS turb_max_ntu,
       round(max(ec_uS_cm), 0)                                           AS ec_max_uS_cm
FROM wq_sensors_norm WHERE ts >= DATE '{EVENT_START}' GROUP BY 1""").to_string(index=False))
''')

code(r'''
# --- figure: pH at Los Almendros, last 45 days, with the DS 53 floor -------
fig, axes = plt.subplots(2, 1, figsize=(11, 6.5), sharex=True)
la = q("""SELECT ts, ph, turb_ntu FROM wq_sensors_norm
          WHERE estacion ILIKE '%Los Almendros%'
            AND ts >= DATE '{d}' ORDER BY ts""".replace(
                "{d}", (NOW_UTC.date() - timedelta(days=45)).isoformat()))
if len(la):
    axes[0].plot(la.ts, la.ph, lw=0.6, color="#1f4e79")
    axes[0].axhline(6.5, ls="--", lw=0.9, color="#b22222")
    axes[0].axhline(8.5, ls="--", lw=0.9, color="#b22222")
    axes[0].text(la.ts.iloc[0], 6.55, "DS 53/2013 floor (pH 6.5)", fontsize=8, color="#b22222")
    axes[0].set_ylabel("pH")
    axes[0].set_title("Río Mapocho en Los Almendros — 30-min sensor")
    axes[1].plot(la.ts, la.turb_ntu, lw=0.6, color="#8a5a00")
    axes[1].set_ylabel("turbidity (NTU)")
    axes[1].set_xlabel("local time")
else:
    axes[0].text(0.5, 0.5, "no sensor rows in window", ha="center")
plt.tight_layout()
plt.show()

# --- discharge / rainfall context: check coverage before reading it --------
display(q("""SELECT variable, count(*) AS rows,
                    min(TRY_CAST(fecha AS DATE)) AS first_date,
                    max(TRY_CAST(fecha AS DATE)) AS last_date
             FROM wq_caudal_lluvia GROUP BY 1 ORDER BY 1"""))
display(q(f"""SELECT estacion, variable, count(*) AS rows,
                     max(TRY_CAST(fecha AS DATE)) AS last_date
              FROM wq_caudal_lluvia
              WHERE variable = 'caudal' AND estacion ILIKE '%Mapocho%'
              GROUP BY 1,2 ORDER BY 1"""))
print("Note: the curated discharge series stops in Aug 2026, i.e. before the Nov-Dec")
print("event - so there is no flow record to normalise the metal loads against.")
''')

md(r"""
## 9. Instantánea cruzada — escríbela y consérvala

Un archivo ordenado por capa en `data/out/`, más una respuesta de dos líneas a "¿qué está
pasando en Santiago ahora mismo?". Reejecuta este cuaderno cuando quieras una instantánea
fresca; DuckDB guarda todo en `data/santiago.duckdb` para consultarlo desde cualquier otra
herramienta después.
""")

code(r'''
snapshot = {
    "generated_utc": NOW_UTC.isoformat(timespec="seconds"),
    "air_sinca_pm25_mean_of_24h_ugm3": float(q("""
        SELECT round(avg(mean_24h), 1) AS v FROM sinca_24h WHERE parameter = 'PM2.5'""")["v"][0]),
    "air_sinca_stations_above_who_pm25": int(q("""
        SELECT count(*) AS n FROM sinca_24h WHERE parameter = 'PM2.5' AND mean_24h > 15""")["n"][0]),
    "air_openaq_sensors": int(q("SELECT count(DISTINCT sensor_id) n FROM openaq_all")["n"][0])
                            if has_rows("openaq_all") else 0,
    "water_event_window": f"{EVENT_START}..{EVENT_END}",
    "water_lab_results_since_event": int(q(f"""
        SELECT count(*) n FROM wq_sma_2026
        WHERE TRY_CAST(fecha AS DATE) >= DATE '{EVENT_START}'""")["n"][0]),
    "water_exceedances_since_event": int(q(f"""
        SELECT count(*) n FROM wq_superaciones
        WHERE TRY_CAST(fecha AS DATE) >= DATE '{EVENT_START}'""")["n"][0]),
    "water_ph_min_since_event": float(q(f"""
        SELECT round(min(ph), 2) AS v FROM wq_sensors_norm
        WHERE ts >= DATE '{EVENT_START}'""")["v"][0]),
    "water_cu_peak_mgL_since_event": float(q(f"""
        SELECT round(max(TRY_CAST(valor AS DOUBLE)), 3) AS v FROM wq_sma_2026
        WHERE parametro = 'Cobre Total'
          AND TRY_CAST(fecha AS DATE) >= DATE '{EVENT_START}'""")["v"][0]),
    "water_dga_rm_stations": int(q("SELECT count(*) n FROM dga_estaciones_rm")["n"][0]),
}
snapshot = {k: (None if isinstance(v, float) and pd.isna(v) else v) for k, v in snapshot.items()}
pd.Series(snapshot).to_csv(OUT / f"santiago_snapshot_{EPOCH}.csv", header=["value"])
json.dump(snapshot, open(OUT / f"santiago_snapshot_{EPOCH}.json", "w"), indent=2, ensure_ascii=False)

air_now.to_csv(OUT / f"air_rm_last24h_{EPOCH}.csv", index=False)
summary.to_csv(OUT / f"mapocho_event_vs_baseline_{EPOCH}.csv", index=False)
exceed.to_csv(OUT / f"mapocho_event_above_limits_{EPOCH}.csv", index=False)
recent_sup.to_csv(OUT / f"mapocho_exceedances_recent_{EPOCH}.csv", index=False)

print(json.dumps(snapshot, indent=2, ensure_ascii=False))
print("\nwritten to", OUT)
''')

md(r"""
## 10. Advertencias y cómo refrescar

**Léelas antes de citar números.**

1. `bajo_ld = 1` → `valor` es el límite de reporte del laboratorio, no una medición.
   Las medianas que caen en un límite son cotas superiores de censura; las razones
   construidas con ellas son cotas inferiores.
2. El registro de laboratorio Mapocho es muestreo de fiscalización de un operador bajo
   orden SMA, curado por los autores de Zenodo — no un diseño de monitoreo estratificado.
   Las filas `marca = atipico` se conservan y marcan; `estado` (en el archivo DGA) marca
   `corregido`/`eliminado`/`anomalo`. Revisa `bitacora_sma.csv` / `bitacora_dga.csv` antes
   de confiar en cualquier valor individual.
3. Los valores horarios de SINCA se convierten aquí en un promedio simple de 24 h por
   estación; *no* es el índice ICAP oficial. Usa el campo `official_label` (o
   `sinca.mma.gob.cl`) para la clasificación normativa.
4. OpenAQ es solo aire. Para química de agua "ahora mismo" las fuentes autoritativas son
   los reportes de fiscalización SMA/SSA y el BNA de la DGA (ambos más difíciles de
   automatizar que OpenAQ); `SOURCES.md` enumera cada ruta, qué es accesible desde un
   script y qué no.
5. Cualquier dato posterior al 20 dic 2026 para agua, o posterior al `latest_ts` impreso
   arriba para aire, no está en este cuaderno.

**Refrescar:** reejecuta todas las celdas. Las descargas cacheadas viven en `data/cache/`;
borra esa carpeta para forzar una descarga nueva del registro Zenodo. Para consultar los
resultados desde otro lugar: `duckdb data/santiago.duckdb` y luego
`SHOW TABLES;` → `openaq_all`, `sinca_air`, `wq_sma_2026`, `wq_sensores_30min`,
`dga_estaciones_rm`, `wq_event_summary`, …

**Otras fuentes abiertas para agregar después** (detalles en `SOURCES.md`): exportaciones
BNA de DGA para historia previa a 2020, SISS SIPAC para cumplimiento de agua potable por
comuna, RETC para cargas reportadas por instalaciones, GRQA v1.4 para un archivo fluvial
armonizado de varias décadas, y USGS WQP si quieres una referencia scriptable de EE.UU.
""")

nb["cells"] = C
nb["metadata"] = {
    "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
    "language_info": {"name": "python"},
}
out = Path(__file__).resolve().parents[1] / "water_monitor" / "openaq_duckdb_santiago.ipynb"
nbf.write(nb, str(out))
print("wrote", out, f"({len(C)} cells)")
