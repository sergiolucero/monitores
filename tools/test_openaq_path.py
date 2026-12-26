"""Prueba de humo de la ruta OpenAQ con una API v3 simulada.

Las celdas de OpenAQ del cuaderno necesitan una clave real (gratuita). Este script
ejecuta esas mismas celdas contra respuestas v3 simuladas, de modo que un error de
tipeo/NameError en el código de análisis se detecta sin clave. Lee el cuaderno,
toma cada celda de código que toca OpenAQ y la ejecuta en un solo espacio de nombres
con `openaq_api` y `time.sleep` reemplazados.

    python tools/test_openaq_path.py
"""
import json
import os
import re
import tempfile
import time as _time
from pathlib import Path

import nbformat

ROOT = Path(__file__).resolve().parents[1]
nb = nbformat.read(ROOT / "water_monitor" / "openaq_duckdb_santiago.ipynb", as_version=4)
OPENAQ_CELL_MARKERS = ("duckdb.connect", "def http_get",
                       "def openaq_api", 'openaq_api("locations"',
                       "openaq_api(f\"sensors/", "# --- measurements", "# --- keyless path",
                       "# --- one tidy view")

cells = [c.source for c in nb.cells
         if c.cell_type == "code" and any(m in c.source for m in OPENAQ_CELL_MARKERS)]
assert len(cells) >= 4, f"se esperaban las celdas de OpenAQ, se encontraron {len(cells)}"

FAKE_LOC = {
    "meta": {"page": 1, "limit": 100, "found": 1},
    "results": [{
        "id": 999, "name": "Parque O'Higgins (mock)", "locality": "Santiago",
        "country": {"code": "CL", "name": "Chile"},
        "coordinates": {"latitude": -33.46, "longitude": -70.65},
        "isMonitor": True, "isMobile": False, "timezone": "America/Santiago",
        "sensors": [
            {"id": 1001, "name": "pm25",
             "parameter": {"id": 2, "name": "pm25", "units": "µg/m³", "displayName": "PM2.5"}},
            {"id": 1002, "name": "no2",
             "parameter": {"id": 7, "name": "no2", "units": "ppm", "displayName": "NO2"}},
        ],
    }],
}


def fake_api(path, **params):
    if path.startswith("locations"):
        return FAKE_LOC
    if path.startswith("sensors/"):
        sid = int(path.split("/")[1])
        param = {1001: ("pm25", "µg/m³", 12.3), 1002: ("no2", "ppm", 0.021)}[sid]
        page = int(params.get("page", 1))
        n = 0 if page > 1 else 3
        return {"meta": {"page": page, "limit": 1000, "found": n},
                "results": [{
                    "value": param[2] + i,
                    "parameter": {"id": 1, "name": param[0], "units": param[1]},
                    "period": {"id": 1, "name": "hour",
                               "datetimeFrom": {"utc": f"2026-12-25T0{i}:00:00Z",
                                                "local": f"2026-12-24T2{i}:00:00-03:00"},
                               "datetimeTo": {"utc": f"2026-12-25T0{i}:59:59Z",
                                              "local": f"2026-12-24T2{i}:59:59-03:00"}},
                    "coordinates": {"latitude": -33.46, "longitude": -70.65},
                    "sensorsId": sid, "locationsId": 999,
                } for i in range(n)]}
    raise AssertionError(f"unexpected path {path}")


os.chdir(tempfile.mkdtemp(prefix="openaq-path-test-"))   # keep the real data/ clean
ns = {"__name__": "__main__"}
# cell 1 (config): force the key on, keep everything else from the notebook
exec(compile(cells[0], "<config>", "exec"), ns)
ns["OPENAQ_API_KEY"] = "test-key"
exec(compile(cells[1], "<helpers>", "exec"), ns)
ns["openaq_api"] = fake_api
ns["display"] = lambda obj: print(obj.to_string(index=False)[:1200] if hasattr(obj, "to_string") else obj)
ns["time"] = type("T", (), {"sleep": staticmethod(lambda s=0: None),
                            "time": staticmethod(lambda: _time.time())})()

def strip_def(src: str) -> str:
    """Drop the real `def openaq_api(...)` so the stub stays in charge."""
    return re.sub(r"def openaq_api\(.*?return r\.json\(\)\n", "", src, flags=re.S)

for i, src in enumerate(cells[2:], start=3):
    print(f"\n--- ejecutando celda OpenAQ #{i} ---")
    exec(compile(strip_def(src), f"<cell{i}>", "exec"), ns)

q = ns["q"]
loc = q("SELECT count(*) AS sensors, count(DISTINCT location_id) AS locations FROM openaq_locations").iloc[0]
meas = q("SELECT count(*) AS readings, count(DISTINCT sensor_id) AS sensors FROM openaq_measurements").iloc[0]
uni = q("SELECT count(*) AS rows FROM openaq_all").iloc[0]
print(f"\nlocations: {loc.locations} / sensors: {loc.sensors}")
print(f"measurements: {meas.readings} / equipped sensors: {meas.sensors}")
print(f"openaq_all: {uni.rows}")
assert loc.sensors == 2 and meas.readings == 6 and uni.rows == 6

# the joined view must carry the station name from the catalogue
row = q("SELECT location, parameter, value FROM openaq_all ORDER BY parameter, value LIMIT 1").iloc[0]
assert row.location == "Parque O'Higgins (mock)", row.location
print("OK: la ruta de código OpenAQ corre de extremo a extremo con respuestas v3 simuladas")
