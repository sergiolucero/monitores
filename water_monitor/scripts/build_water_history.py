#!/usr/bin/env python3
"""Integra el registro histórico de calidad de agua y genera
data/history/water_quality_history.json para las vistas 1M / 3M / 1A.

Fuentes:
  * Registro curado Mapocho (Zenodo 10.5281/zenodo.25573961, CC-BY-4.0):
    laboratorio SMA 2026, red DGA 2020-2025, sensores diarios DGA 2020-2026,
    límites DS 53/2013 y NCh 1333.
  * data/santiago.duckdb (generado por openaq_duckdb_santiago.ipynb) o,
    si no existe, los CSV en data/cache/mapocho/datos/ (se intenta descargar
    el ZIP de Zenodo si faltan y hay red disponible).

Uso:
  python scripts/build_water_history.py [--no-download]
  python scripts/build_water_history.py --force   # reconstruye sin DuckDB

Si no hay DuckDB ni caché y ya existe el JSON, conserva el archivo anterior
(útil para la ejecución horaria de CI, que no instala DuckDB).
"""
from __future__ import annotations

import argparse
import csv
import json
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from common import (
    CACHE,
    DATA,
    HISTORY_DIR,
    ZENODO_MAPOCHO_ZIP,
    canonical_param,
    norm_name,
    now_utc,
    write_json,
)

try:
    import duckdb
except ImportError:  # pragma: no cover
    duckdb = None

DUCKDB_PATH = DATA / "santiago.duckdb"
OUT_PATH = HISTORY_DIR / "water_quality_history.json"
CACHE_DIR = CACHE / "mapocho" / "datos"
ZIP_PATH = CACHE / "mapocho_datos_y_codigo.zip"

CSV_FILES = {
    "wq_sma_2026": "laboratorio_sma_2026.csv",
    "wq_dga_2020_2025": "laboratorio_dga_2020-2025.csv",
    "wq_sensores_diario": "sensores_diario_2020-2026.csv",
    "wq_limites": "normas_limites.csv",
    "wq_estaciones": "estaciones.csv",
}

EXCLUDED_PREFIXES = ("sin identificar", "error del balance")

# Etiquetas legibles preferidas para los parámetros más consultados.
LABELS = {
    "ph": "pH",
    "conductividad especifica": "Conductividad específica",
    "oxigeno disuelto": "Oxígeno disuelto",
    "turbiedad": "Turbiedad",
    "temperatura del agua": "Temperatura del agua",
    "cobre total": "Cobre total",
    "cobre disuelto": "Cobre disuelto",
    "manganeso total": "Manganeso total",
    "manganeso disuelto": "Manganeso disuelto",
    "hierro total": "Hierro total",
    "hierro disuelto": "Hierro disuelto",
    "arsenico total": "Arsénico total",
    "arsenico disuelto": "Arsénico disuelto",
    "zinc total": "Zinc total",
    "zinc disuelto": "Zinc disuelto",
    "plomo total": "Plomo total",
    "plomo disuelto": "Plomo disuelto",
    "aluminio total": "Aluminio total",
    "aluminio disuelto": "Aluminio disuelto",
    "sulfato": "Sulfato",
    "cloruro": "Cloruro",
    "nitrato n no3": "Nitrato (N-NO3)",
    "solidos disueltos totales": "Sólidos disueltos totales",
    "molibdeno total": "Molibdeno total",
    "cadmio total": "Cadmio total",
    "cromo total": "Cromo total",
    "niquel total": "Níquel total",
    "cobalto total": "Cobalto total",
    "plata total": "Plata total",
    "mercurio total": "Mercurio total",
    "selenio total": "Selenio total",
    "boro": "Boro",
    "calcio total": "Calcio total",
    "magnesio total": "Magnesio total",
    "potasio total": "Potasio total",
    "sodio total": "Sodio total",
    "alcalinidad total": "Alcalinidad total",
    "fluoruro": "Fluoruro",
    "litio total": "Litio total",
    "vanadio total": "Vanadio total",
    "fosforo total": "Fósforo total",
}

SOURCE_LABELS = {
    "DGA": "DGA red nacional 2020-2025",
    "SMA": "SMA fiscalización 2026",
    "DGA_SENSOR": "DGA sensor diario 2020-2026",
}


def download_zenodo() -> bool:
    """Intenta (re)descargar el registro curado de Zenodo. Devuelve True si quedó."""
    if CACHE_DIR.exists() and all((CACHE_DIR / n).exists() for n in CSV_FILES.values()):
        return True
    ZIP_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        import requests

        print(f"[history] descargando {ZENODO_MAPOCHO_ZIP} …")
        with requests.get(ZENODO_MAPOCHO_ZIP, stream=True, timeout=180) as r:
            r.raise_for_status()
            with open(ZIP_PATH, "wb") as fh:
                for chunk in r.iter_content(1 << 20):
                    fh.write(chunk)
    except Exception as exc:  # noqa: BLE001
        print(f"[history] no se pudo descargar Zenodo: {exc}")
        if ZIP_PATH.exists():
            print("[history] usando ZIP en caché")
        elif CACHE_DIR.exists():
            print("[history] usando CSV en caché")
            return True
        else:
            return False
    if ZIP_PATH.exists():
        with zipfile.ZipFile(ZIP_PATH) as z:
            z.extractall(ZIP_PATH.parent)
    return CACHE_DIR.exists()


def get_connection(download: bool):
    """Devuelve (con, fuente) usando DuckDB local o CSV en caché."""
    if duckdb is None:
        return None, None
    if DUCKDB_PATH.exists():
        return duckdb.connect(str(DUCKDB_PATH), read_only=True), "santiago.duckdb"
    if download:
        download_zenodo()
    if CACHE_DIR.exists() and all((CACHE_DIR / n).exists() for n in CSV_FILES.values()):
        con = duckdb.connect(":memory:")
        for table, fname in CSV_FILES.items():
            path = (CACHE_DIR / fname).as_posix()
            types = {"codigo": "VARCHAR"} if table != "wq_limites" else {"cod_parametro": "VARCHAR"}
            con.sql(
                f"CREATE OR REPLACE TABLE {table} AS "
                f"SELECT * FROM read_csv_auto('{path}', header=true, sample_size=-1)"
            )
        return con, "cache-mapocho"
    return None, None


def display_label(key: str, raw: str) -> str:
    if key in LABELS:
        return LABELS[key]
    return raw.strip().title() if raw else key


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-download", action="store_true",
                        help="no intentar descargar Zenodo si faltan los CSV")
    parser.add_argument("--force", action="store_true",
                        help="si no hay DuckDB/caché, borrar/no conservar el JSON previo")
    args = parser.parse_args()

    con, origin = get_connection(download=not args.no_download)
    if con is None:
        if OUT_PATH.exists() and not args.force:
            print("[history] sin DuckDB ni caché; se conserva "
                  f"{OUT_PATH.relative_to(DATA)}")
            return 0
        print("[history] ERROR: falta data/santiago.duckdb y la caché de Zenodo")
        return 1

    print(f"[history] fuente: {origin}")

    def rows(sql: str) -> list[dict]:
        rel = con.sql(sql)
        cols = [c if isinstance(c, str) else c[0] for c in rel.columns]
        return [dict(zip(cols, r)) for r in rel.fetchall()]

    # ---- estaciones (coordenadas/elevación desde catálogo DGA + registros)
    stations: dict[str, dict] = {}

    def ensure_station(sid: str, name: str, source: str, lat=None, lon=None,
                       elev=None, basin=None, subbasin=None, area_ds53=None):
        st = stations.setdefault(sid, {
            "id": sid, "name": name or sid, "lat": None, "lon": None,
            "elev_m": None, "source": "", "basin": basin, "subbasin": subbasin,
            "area_ds53": area_ds53,
        })
        if name and (not st["name"] or st["name"] == sid):
            st["name"] = name
        if lat is not None and st["lat"] is None:
            st["lat"] = float(lat)
        if lon is not None and st["lon"] is None:
            st["lon"] = float(lon)
        if elev is not None and st["elev_m"] is None:
            st["elev_m"] = float(elev)
        if source:
            srcs = [s for s in (st["source"] or "").split("/") if s]
            if source not in srcs:
                srcs.append(source)
            st["source"] = "/".join(srcs)
        return st

    # Catálogo DGA (wq_estaciones si existe; también dga_estaciones_rm)
    try:
        for r in rows("SELECT codigo, nombre, lat, lon, altitud_m, area_ds53 FROM wq_estaciones"):
            ensure_station(str(r["codigo"]), r["nombre"], "DGA", r["lat"], r["lon"],
                           r["altitud_m"], area_ds53=r["area_ds53"])
    except Exception:  # noqa: BLE001
        pass
    try:
        for r in rows("SELECT cod_bna, estacion, lat, lon, altitud_m FROM dga_estaciones_rm"):
            ensure_station(str(r["cod_bna"]).split("-")[0], r["estacion"], "",
                           r["lat"], r["lon"], r["altitud_m"])
    except Exception:  # noqa: BLE001
        pass

    # ---- laboratorio DGA 2020-2025 + SMA 2026
    lab_sql = """
        SELECT codigo AS sid, estacion AS name, lat, lon, fecha, hora,
               parametro, unidad, TRY_CAST(valor AS DOUBLE) AS v,
               COALESCE(bajo_ld, 0) AS censored, 'DGA' AS source
        FROM wq_dga_2020_2025
        WHERE TRY_CAST(valor AS DOUBLE) IS NOT NULL
        UNION ALL
        SELECT codigo AS sid, punto AS name, lat, lon, fecha, hora,
               parametro, unidad, TRY_CAST(valor AS DOUBLE) AS v,
               COALESCE(bajo_ld, 0) AS censored, 'SMA' AS source
        FROM wq_sma_2026
        WHERE TRY_CAST(valor AS DOUBLE) IS NOT NULL
        ORDER BY 1, 6, 5
    """
    lab_rows = rows(lab_sql)

    series_map: dict[tuple[str, str, str], dict] = {}
    param_raw: dict[str, Counter] = defaultdict(Counter)
    param_units: dict[str, Counter] = defaultdict(Counter)
    station_names: dict[str, Counter] = defaultdict(Counter)

    for r in lab_rows:
        raw_param = (r["parametro"] or "").strip()
        if not raw_param:
            continue
        key = canonical_param(raw_param)
        if any(key.startswith(p) for p in EXCLUDED_PREFIXES):
            continue
        source = r["source"]
        sid = str(r["sid"])
        ts = f"{r['fecha']}T{(str(r['hora'])[:8] if r['hora'] else '00:00:00')}"
        val = float(r["v"])
        censored = 1 if (r["censored"] and int(r["censored"]) == 1) else 0
        station = ensure_station(sid, r["name"], source, r["lat"], r["lon"])
        station_names[sid][r["name"] or sid] += 1
        param_raw[key][raw_param] += 1
        unit = (r["unidad"] or "").strip()
        if unit:
            param_units[key][unit] += 1
        skey = (sid, key, source)
        entry = series_map.setdefault(skey, {
            "station_id": sid, "param_key": key, "source": source,
            "source_label": SOURCE_LABELS.get(source, source),
            "unit": unit, "points": [],
        })
        entry["points"].append([ts, val, censored])

    # ---- sensores diarios DGA (pH / CE / turbiedad) 2020-2026
    try:
        sensor_rows = rows("""
            SELECT codigo, estacion, fecha, ph_media, conductividad_media,
                   turbiedad_media
            FROM wq_sensores_diario
            ORDER BY codigo, fecha
        """)
    except Exception:  # noqa: BLE001
        sensor_rows = []
    for r in sensor_rows:
        sid = str(r["codigo"])
        ensure_station(sid, r["estacion"], "DGA", None, None)
        station_names[sid][r["estacion"] or sid] += 1
        ts = str(r["fecha"])
        for col, key, unit, label in (
            ("ph_media", "ph", "unidad pH", "pH"),
            ("conductividad_media", "conductividad especifica", "µS/cm",
             "Conductividad específica"),
            ("turbiedad_media", "turbiedad", "NTU", "Turbiedad"),
        ):
            val = r.get(col)
            if val is None:
                continue
            param_raw[key][label] += 1
            param_units[key][unit] += 1
            skey = (sid, key, "DGA_SENSOR")
            entry = series_map.setdefault(skey, {
                "station_id": sid, "param_key": key, "source": "DGA_SENSOR",
                "source_label": SOURCE_LABELS["DGA_SENSOR"],
                "unit": unit, "points": [],
            })
            entry["points"].append([ts, float(val), 0])

    # mejores nombres de estación
    for sid, names in station_names.items():
        if sid in stations and names:
            stations[sid]["name"] = names.most_common(1)[0][0]

    # ---- límites por parámetro desde wq_limites
    limits_by_param: dict[str, list[dict]] = defaultdict(list)
    try:
        for r in rows("""
            SELECT norma, area, parametro, unidad, minimo, maximo
            FROM wq_limites ORDER BY parametro, norma, area
        """):
            key = canonical_param(r["parametro"] or "")
            if not key:
                continue
            limits_by_param[key].append({
                "norm": r["norma"], "area": r["area"],
                "min": r["minimo"], "max": r["maximo"],
                "unit": r["unidad"],
            })
    except Exception:  # noqa: BLE001
        pass

    # ---- normalizar/ordenar series
    series = []
    param_stats: dict[str, dict] = {}
    for (sid, key, source), entry in sorted(series_map.items()):
        pts = sorted(entry["points"], key=lambda p: str(p[0]))
        if not pts:
            continue
        entry["points"] = pts
        series.append(entry)
        st = param_stats.setdefault(key, {
            "key": key, "label": display_label(key, param_raw[key].most_common(1)[0][0] if param_raw[key] else key),
            "unit": param_units[key].most_common(1)[0][0] if param_units[key] else "",
            "n_points": 0, "n_stations": set(), "start": None, "end": None,
            "limits": limits_by_param.get(key, []),
        })
        st["n_points"] += len(pts)
        st["n_stations"].add(sid)
        first, last = str(pts[0][0])[:10], str(pts[-1][0])[:10]
        if st["start"] is None or first < st["start"]:
            st["start"] = first
        if st["end"] is None or last > st["end"]:
            st["end"] = last

    parameters = []
    for key, st in sorted(param_stats.items(), key=lambda kv: (
        -kv[1]["n_points"], kv[1]["label"].lower())):
        st["n_stations"] = len(st["n_stations"])
        parameters.append(st)

    # ---- estaciones con datos y su resumen
    used_ids = {s["station_id"] for s in series}
    out_stations = []
    for sid in sorted(used_ids):
        st = stations.get(sid) or ensure_station(sid, sid, "")
        out_stations.append(st)

    # serie ordenada por estación/parámetro/fuente
    series.sort(key=lambda s: (s["station_id"], s["param_key"], s["source"]))

    all_dates = []
    for s in series:
        for p in s["points"]:
            all_dates.append(str(p[0])[:10])
    start = min(all_dates) if all_dates else None
    end = max(all_dates) if all_dates else None
    n_lab = sum(len(s["points"]) for s in series if s["source"] in ("DGA", "SMA"))
    n_sensor = sum(len(s["points"]) for s in series if s["source"] == "DGA_SENSOR")

    doc = {
        "generated_utc": now_utc(),
        "title": "Evolución histórica de calidad de agua — cuenca Maipo–Mapocho",
        "sources": [
            "Registro curado Mapocho (Zenodo 10.5281/zenodo.25573961, CC-BY-4.0): "
            "laboratorio SMA 2026 y red DGA 2020-2025",
            "Sensores DGA pH/conductividad/turbiedad, medias diarias 2020-2026",
            "Límites DS 53/2013 y NCh 1333 (tabla wq_limites)",
        ],
        "notes": [
            "Serie de laboratorio: cada punto es una determinación; los valores "
            "con bajo_ld=1 son límite de reporte (marcados censored=1).",
            "Sensores: promedio diario de registros cada 30 minutos; las series "
            "de laboratorio y sensor se muestran juntas con su fuente.",
            "Los colores/valores de estaciones SMA sin coordenadas no aparecen en "
            "el mapa, pero sí en las series y tablas.",
            "Ventanas 1M/3M/1A relativas a la fecha más reciente del registro "
            f"({end}); no se extrapolan datos.",
        ],
        "coverage": {
            "start": start, "end": end,
            "lab_points": n_lab, "sensor_points": n_sensor,
            "stations": len(out_stations), "parameters": len(parameters),
            "origin": origin,
        },
        "stations": out_stations,
        "parameters": parameters,
        "series": series,
    }
    write_json(OUT_PATH, doc)
    print(f"[history] {len(series)} series, {len(parameters)} parámetros, "
          f"{len(out_stations)} estaciones, {n_lab} puntos lab + "
          f"{n_sensor} sensor -> {OUT_PATH.relative_to(DATA)} "
          f"({OUT_PATH.stat().st_size/1024:.0f} KB)")
    print(f"[history] cobertura {start} → {end}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
