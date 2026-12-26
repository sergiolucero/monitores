#!/usr/bin/env python3
"""Construye los archivos JSON estáticos servidos por GitHub Pages.

Entradas:
  * data/santiago.duckdb (generado por openaq_duckdb_santiago.ipynb)
  * data/stations/<city>_stations.json + data/live/*.json (fetch_dga.py)
  * data/raw/gemstat_chl.csv (opcional, process_gemstat.py)

Salidas (todas confirmadas y compactas):
  * data/latest/<city>.json
  * data/stations_geo.json
  * data/history/baseline_stats.json
  * data/history/recent_exceedances.json
  * data/standards.json
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

from common import (
    DATA,
    HISTORY_DIR,
    LATEST_DIR,
    LIVE_DIR,
    STATIONS_DIR,
    canonical_param,
    load_cities,
    norm_name,
    now_utc,
    read_json,
    write_json,
)

try:
    import duckdb
except ImportError:  # pragma: no cover
    duckdb = None

DUCKDB_PATH = DATA / "santiago.duckdb"

# Parameters we keep a chartable series for (canonical norm keys).
SERIES_PARAMS = {
    "ph", "conductividad especifica", "oxigeno disuelto", "turbiedad",
    "temperatura del agua", "cobre total", "manganeso total", "arsenico total",
    "hierro total", "aluminio total", "sulfato", "cloruro", "boro",
    "nitrato n no3", "fosforo total", "solidos disueltos totales",
    "molibdeno total", "zinc total", "plomo total", "cadmio total",
}
SERIES_PRIORITY = [
    "ph", "oxigeno disuelto", "conductividad especifica", "turbiedad",
    "cobre total", "manganeso total", "arsenico total", "hierro total",
    "aluminio total", "sulfato", "nitrato n no3", "fosforo total",
    "boro", "cloruro", "solidos disueltos totales", "temperatura del agua",
]


def q_dicts(con, sql: str) -> list[dict]:
    rel = con.sql(sql)
    cols = [c if isinstance(c, str) else c[0] for c in rel.columns]
    return [dict(zip(cols, row)) for row in rel.fetchall()]


def infer_type(name: str, type_raw: str = "") -> str:
    n = (name or "").lower()
    t = (type_raw or "").lower()
    if "embalse" in n or "lago" in n or "laguna" in n or "lago" in t:
        return "lago/embalse"
    if "pozo" in n or "noria" in n or "nivel" in t or "pozo" in t:
        return "agua subterránea"
    if "canal" in n or "compuerta" in n:
        return "canal"
    if "quebrada" in n or "estero" in n or "vertiente" in n:
        return "estero"
    return "río"


def clean_num(v):
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return round(f, 5)


def ts_sort_key(row: dict) -> str:
    fecha = str(row.get("fecha") or "")
    hora = str(row.get("hora") or "00:00:00")
    return f"{fecha} {hora}"


def build_standards(con, has_duck: bool) -> list[dict]:
    rows = []
    if has_duck:
        rows = q_dicts(con, "SELECT * FROM wq_limites")
    if not rows:
        csv = DATA / "cache" / "mapocho" / "datos" / "normas_limites.csv"
        if csv.exists():
            import csv as csvmod
            with csv.open(encoding="utf-8-sig", newline="") as fh:
                rows = list(csvmod.DictReader(fh))
    out = []
    seen = set()
    for r in rows:
        try:
            pmin = float(r["minimo"]) if r.get("minimo") not in (None, "") else None
            pmax = float(r["maximo"]) if r.get("maximo") not in (None, "") else None
        except (TypeError, ValueError):
            continue
        param = str(r.get("parametro") or "").strip()
        entry = {
            "norm": str(r.get("norma") or "").strip(),
            "area": str(r.get("area") or "").strip(),
            "parameter": param,
            "key": canonical_param(param),
            "unit": str(r.get("unidad") or "").strip(),
            "min": pmin,
            "max": pmax,
        }
        sig = (entry["norm"], entry["area"], entry["key"], entry["min"], entry["max"])
        if sig in seen:
            continue
        seen.add(sig)
        out.append(entry)
    return out


def build_baseline(con, has_duck: bool) -> dict:
    doc = {
        "generated_utc": now_utc(),
        "description": "Historical baselines and seasonal percentile bands",
        "sources": [
            "DGA national water-quality network 2020-2025 (Mapocho 2026 curated record, Zenodo 10.5281/zenodo.25573961)",
            "SMA enforcement sampling 2026 (pre-event vs event window 2026-11-25..2026-12-20)",
        ],
        "parameters": {},
        "by_station": {},
    }
    if not has_duck:
        return doc

    rows = q_dicts(con, """
        SELECT parametro, unidad, count(*) AS n,
               quantile_cont(v, 0.05) AS p05, quantile_cont(v, 0.25) AS p25,
               quantile_cont(v, 0.5) AS p50, quantile_cont(v, 0.75) AS p75,
               quantile_cont(v, 0.95) AS p95,
               avg(v) AS mean, stddev_pop(v) AS sd
        FROM (
            SELECT parametro, unidad, TRY_CAST(valor AS DOUBLE) AS v
            FROM wq_dga_2020_2025
        ) WHERE v IS NOT NULL
        GROUP BY 1, 2 HAVING count(*) >= 15
        ORDER BY n DESC
    """)
    for r in rows:
        key = canonical_param(r["parametro"])
        existing = doc["parameters"].get(key)
        if existing and existing["dga"]["n"] >= r["n"]:
            continue
        doc["parameters"][key] = {
            "label": r["parametro"],
            "unit": r["unidad"],
            "dga": {
                "source": "DGA 2020-2025",
                "n": int(r["n"]),
                "p05": clean_num(r["p05"]), "p25": clean_num(r["p25"]),
                "p50": clean_num(r["p50"]), "p75": clean_num(r["p75"]),
                "p95": clean_num(r["p95"]),
                "mean": clean_num(r["mean"]), "sd": clean_num(r["sd"]),
            },
        }

    # SMA pre-event vs event summary (2026)
    sma = q_dicts(con, "SELECT * FROM wq_event_summary")
    for r in sma:
        key = canonical_param(r["parametro"])
        entry = doc["parameters"].setdefault(key, {
            "label": r["parametro"], "unit": r["unidad"], "dga": None,
        })
        entry["sma_2026"] = {
            "source": "SMA enforcement record 2026",
            "unit": r["unidad"],
            "n_pre": r["n_pre"], "median_pre": clean_num(r["median_pre"]),
            "n_event": r["n_event"], "median_event": clean_num(r["median_event"]),
            "max_event": clean_num(r["max_event"]),
            "pct_censored_event": clean_num(r["pct_censored_event"]),
        }

    # per-station DGA baseline (for station-level chart bands)
    station_rows = q_dicts(con, """
        SELECT codigo, parametro, unidad, count(*) AS n,
               quantile_cont(v, 0.05) AS p05, quantile_cont(v, 0.5) AS p50,
               quantile_cont(v, 0.95) AS p95, avg(v) AS mean, stddev_pop(v) AS sd
        FROM (
            SELECT codigo, parametro, unidad, TRY_CAST(valor AS DOUBLE) AS v
            FROM wq_dga_2020_2025
        ) WHERE v IS NOT NULL
        GROUP BY 1, 2, 3 HAVING count(*) >= 8
    """)
    for r in station_rows:
        sid = str(r["codigo"])
        key = canonical_param(r["parametro"])
        doc["by_station"].setdefault(sid, {})[key] = {
            "unit": r["unidad"], "n": int(r["n"]),
            "p05": clean_num(r["p05"]), "p50": clean_num(r["p50"]),
            "p95": clean_num(r["p95"]),
            "mean": clean_num(r["mean"]), "sd": clean_num(r["sd"]),
        }
    return doc


def build_recent_exceedances(con, has_duck: bool) -> dict:
    if not has_duck:
        return {"generated_utc": now_utc(), "items": []}
    max_date = q_dicts(con, "SELECT max(fecha) AS d FROM wq_superaciones")[0]["d"]
    if not max_date:
        return {"generated_utc": now_utc(), "items": []}
    cutoff = (max_date - timedelta(days=6)).isoformat()
    rows = q_dicts(con, f"""
        SELECT fuente, norma, area, codigo, punto, fecha, hora, parametro,
               unidad, valor, limite, marca, veces_limite
        FROM wq_superaciones
        WHERE fecha >= DATE '{cutoff}'
        ORDER BY veces_limite DESC NULLS LAST, fecha DESC
        LIMIT 250
    """)
    items = []
    for r in rows:
        items.append({
            "source": "SMA" if "SMA" in str(r["fuente"]).upper() else r["fuente"],
            "norm": r["norma"],
            "station": r["punto"] or r["codigo"],
            "ts": f"{r['fecha']}T{r['hora'] or '00:00:00'}",
            "parameter": r["parametro"],
            "unit": r["unidad"],
            "value": clean_num(r["valor"]),
            "limit": clean_num(r["limite"]),
            "times_limit": clean_num(r["veces_limite"]),
            "flag": r["marca"],
        })
    return {
        "generated_utc": now_utc(),
        "window_start": cutoff,
        "window_end": max_date.isoformat(),
        "count": len(items),
        "items": items,
    }


def load_hydrometric():
    alertas = read_json(LIVE_DIR / "dga_alertas.json", {}) or {}
    embalses = read_json(LIVE_DIR / "dga_embalses.json", {}) or {}
    return alertas.get("stations", []), embalses.get("stations", [])


def in_bbox(lat, lon, bbox) -> bool:
    if lat is None or lon is None:
        return False
    s, w, n, e = bbox
    return s <= lat <= n and w <= lon <= e


def make_station_base(sid, name, lat, lon, **extra) -> dict:
    st = {
        "id": sid,
        "name": name,
        "lat": clean_num(lat),
        "lon": clean_num(lon),
        "type": infer_type(name, extra.get("type_raw", "")),
        "source": "DGA",
        "readings": [],
        "series": {},
    }
    st.update({k: v for k, v in extra.items() if v is not None})
    return st


def attach_hydrometric(stations: dict, alerts: list, embalses: list,
                       bbox, city_id: str):
    """Merge live hydrometric alert / reservoir readings into station dict."""
    by_base = {}
    for st in stations.values():
        base = str(st["id"]).split("-")[0]
        by_base.setdefault(base, st)

    added_alert = 0
    for a in alerts:
        if not in_bbox(a.get("lat"), a.get("lon"), bbox):
            continue
        base = str(a.get("base_code") or str(a["id"]).split("-")[0])
        st = by_base.get(base)
        if st is None:
            st = make_station_base(
                a["id"], (a.get("name") or a["id"]).title(), a.get("lat"),
                a.get("lon"), basin=None, subbasin=None, source="DGA-Hidrométrica",
                city=city_id, has={"lab": False, "sensor": True, "flow": True},
                parameters=["Caudal / Nivel"],
            )
            stations[a["id"]] = st
            by_base[base] = st
            added_alert += 1
        val = clean_num(a.get("value"))
        alert_code = a.get("alert_code")
        alert_idx = a.get("alert_index")
        is_alert = bool(alert_idx and float(alert_idx) > 0)
        measure = (a.get("measure") or "").strip()
        if measure.lower().startswith("sup") and not is_alert:
            continue  # gauge suppressed / no valid reading
        if val is None and not is_alert:
            continue
        param = "Caudal" if (a.get("flow") == "vig") else "Nivel"
        unit = "m³/s" if param == "Caudal" else "m"
        st["readings"].append({
            "parameter": param,
            "parameter_key": norm_name(param),
            "unit": unit,
            "value": val,
            "timestamp": a.get("timestamp"),
            "source": "live_dga_hidrometrica",
            "alert_code": alert_code,
            "alert_index": alert_idx,
            "hydrometric_alert": is_alert,
        })
        st["latest_ts"] = a.get("timestamp")
        st["has_live"] = True

    for e in embalses:
        if not in_bbox(e.get("lat"), e.get("lon"), bbox):
            continue
        base = str(e.get("base_code") or str(e["id"]).split("-")[0])
        st = by_base.get(base)
        if st is None:
            st = make_station_base(
                e["id"], (e.get("name") or e["id"]).title(), e.get("lat"),
                e.get("lon"), basin=None, subbasin=None, source="DGA-Embalse",
                city=city_id, type="lago/embalse",
                has={"lab": False, "sensor": True, "flow": False},
                parameters=["Nivel embalse", "Volumen embalse"],
            )
            stations[e["id"]] = st
            by_base[base] = st
        if e.get("volume_hm3") is not None:
            st["readings"].append({
                "parameter": "Volumen embalse",
                "parameter_key": "volumen embalse",
                "unit": "hm³",
                "value": clean_num(e["volume_hm3"]),
                "timestamp": e.get("timestamp"),
                "source": "live_dga_hidrometrica",
                "percent": clean_num(e.get("percent")),
            })
            st["latest_ts"] = e.get("timestamp")
            st["has_live"] = True
    return added_alert


def build_santiago(con, has_duck: bool, registry, alerts, embalses) -> dict:
    city = next(c for c in registry["cities"] if c["id"] == "santiago")
    stations: dict[str, dict] = {}

    # Sin las capas de laboratorio/sensor de DuckDB (p. ej. ejecución horaria de CI),
    # conservar las lecturas/series validadas confirmadas y refrescar solo el nivel en vivo.
    if not has_duck:
        existing = read_json(LATEST_DIR / "santiago.json") or {}
        for st in existing.get("stations", []):
            st = dict(st)
            st["readings"] = [r for r in st.get("readings", [])
                              if r.get("source") != "live_dga_hidrometrica"]
            st["series"] = st.get("series") or {}
            stations[str(st["id"])] = st

    # 1) DGA water-quality station catalogue (includes live hydrometric IDs)
    cat = read_json(STATIONS_DIR / "santiago_stations.json", {}) or {}
    for row in cat.get("stations", []):
        sid = row["id"]
        st = stations.get(sid)
        meta = {
            "name": row["name"],
            "lat": clean_num(row.get("lat")), "lon": clean_num(row.get("lon")),
            "basin": row.get("basin"), "subbasin": row.get("subbasin"),
            "subsubbasin": row.get("subsubbasin"), "comuna": row.get("comuna"),
            "altitude_m": clean_num(row.get("altitude_m")),
            "type_raw": row.get("type_raw"),
            "parameters_raw": row.get("parameters_raw"),
        }
        if st is None:
            st = make_station_base(sid, row["name"], row.get("lat"),
                                   row.get("lon"), city="santiago", **{
                                       k: v for k, v in meta.items()
                                       if k not in ("name", "lat", "lon")})
            st["has"] = {"lab": True, "sensor": False, "flow": False}
            st["city"] = "santiago"
            stations[sid] = st
        else:
            st.update({k: v for k, v in meta.items() if v is not None})
            st.setdefault("has", {"lab": True, "sensor": False, "flow": False})

    if has_duck:
        # merge extra flags from the curated station table
        for r in q_dicts(con, "SELECT * FROM wq_estaciones"):
            sid = str(r["codigo"])
            lat, lon = clean_num(r["lat"]), clean_num(r["lon"])
            st = stations.get(sid)
            if st is None:
                st = make_station_base(
                    sid, r["nombre"], lat, lon, city="santiago",
                    source=r.get("fuente") or "DGA",
                    altitude_m=clean_num(r.get("altitud_m")),
                    has={"lab": bool(r.get("tiene_laboratorio")),
                         "sensor": bool(r.get("tiene_sensor_calidad")),
                         "flow": bool(r.get("tiene_caudal_o_lluvia"))},
                    ds53_area=r.get("area_ds53"),
                )
                stations[sid] = st
            else:
                st["has"] = {
                    "lab": bool(r.get("tiene_laboratorio")) or st.get("has", {}).get("lab", True),
                    "sensor": bool(r.get("tiene_sensor_calidad")),
                    "flow": bool(r.get("tiene_caudal_o_lluvia")),
                }
                st["ds53_area"] = r.get("area_ds53")
                if lat is not None and st.get("lat") is None:
                    st["lat"], st["lon"] = lat, lon
                st["is_curated"] = True

    # 2) SMA 2026 enforcement laboratory record (17 points)
    if has_duck:
        rows = q_dicts(con, """
            SELECT codigo, punto, lat, lon, fecha, hora, parametro, grupo,
                   unidad, TRY_CAST(valor AS DOUBLE) AS v, bajo_ld, marca
            FROM wq_sma_2026
            WHERE TRY_CAST(valor AS DOUBLE) IS NOT NULL
            ORDER BY codigo, parametro, fecha, hora
        """)
        coords: dict[str, tuple] = {}
        grouped: dict[tuple, list] = {}
        for r in rows:
            sid = str(r["codigo"])
            if r.get("lat") is not None and r.get("lon") is not None:
                coords.setdefault(sid, (float(r["lat"]), float(r["lon"])))
            grouped.setdefault((sid, r["parametro"]), []).append(r)

        for (sid, param), items in grouped.items():
            latest = items[-1]
            key = canonical_param(param)
            lat, lon = coords.get(sid, (None, None))
            st = stations.get(sid)
            if st is None:
                name = latest["punto"] or sid
                st = make_station_base(
                    sid, name, lat, lon, city="santiago", source="SMA",
                    basin="Río Mapocho", subbasin="Estero San Francisco",
                    has={"lab": True, "sensor": False, "flow": False},
                )
                stations[sid] = st
            else:
                st["source"] = f"{st.get('source', 'DGA')}/SMA"
                if st.get("lat") is None:
                    st["lat"], st["lon"] = clean_num(lat), clean_num(lon)
                if st.get("has"):
                    st["has"]["lab"] = True
            st["readings"].append({
                "parameter": param,
                "parameter_key": key,
                "unit": latest["unidad"],
                "value": clean_num(latest["v"]),
                "timestamp": f"{latest['fecha']}T{latest['hora'] or '00:00:00'}",
                "source": "gemstat_validated",
                "source_detail": "SMA 2026 enforcement record",
                "censored": bool(latest["bajo_ld"]),
                "flag": latest.get("marca"),
            })
            if key in SERIES_PARAMS and len(items) > 1:
                pts = [[f"{x['fecha']}T{x['hora'] or '00:00:00'}", clean_num(x["v"])]
                       for x in items[-60:]]
                st["series"].setdefault(key, {
                    "label": param, "unit": latest["unidad"],
                    "source": "gemstat_validated", "points": pts,
                })
            ts = f"{latest['fecha']}T{latest['hora'] or '00:00:00'}"
            if ts > (st.get("latest_ts") or ""):
                st["latest_ts"] = ts

        # 3) 30-minute sensor records -> latest readings + 60-day daily series
        sensor_rows = q_dicts(con, """
            SELECT codigo, estacion, fecha, ph_media, conductividad_media,
                   turbiedad_media
            FROM wq_sensores_diario
            ORDER BY codigo, fecha
        """)
        sensors = {}
        for r in sensor_rows:
            sensors.setdefault(str(r["codigo"]), []).append(r)
        latest_sensor = {
            str(r["codigo"]): r for r in q_dicts(con, """
                SELECT codigo, estacion, fecha_hora, ph, conductividad_uS_cm,
                       turbiedad_ntu
                FROM wq_sensores_30min
                QUALIFY row_number() OVER (PARTITION BY codigo
                                           ORDER BY fecha_hora DESC) = 1
            """)
        }
        for sid, daily in sensors.items():
            st = stations.get(sid)
            if st is None:
                continue
            st["has"] = {"lab": True, "sensor": True, "flow": True}
            st.setdefault("source", "DGA")
            latest = latest_sensor.get(sid)
            ts = str(latest["fecha_hora"]).replace(" ", "T") if latest else None
            if ts:
                st["latest_ts"] = max(st.get("latest_ts") or "", ts)
            last30 = daily[-60:]
            for col, label, unit, key in (
                ("ph_media", "pH", "unidad pH", "ph"),
                ("conductividad_media", "Conductividad específica", "µS/cm",
                 "conductividad especifica"),
                ("turbiedad_media", "Turbiedad", "NTU", "turbiedad"),
            ):
                pts = [[str(r["fecha"]), clean_num(r[col])] for r in last30
                       if r.get(col) is not None]
                if pts:
                    st["series"][key] = {
                        "label": label, "unit": unit,
                        "source": "live_dga", "points": pts,
                    }
            if latest:
                for col, label, unit, key in (
                    ("ph", "pH", "unidad pH", "ph"),
                    ("conductividad_uS_cm", "Conductividad específica", "µS/cm",
                     "conductividad especifica"),
                    ("turbiedad_ntu", "Turbiedad", "NTU", "turbiedad"),
                ):
                    if latest.get(col) is None:
                        continue
                    st["readings"].append({
                        "parameter": label, "parameter_key": key, "unit": unit,
                        "value": clean_num(latest[col]), "timestamp": ts,
                        "source": "live_dga",
                        "source_detail": "DGA 30-min sensor (daily-mean series)",
                    })

        # 4) DGA national network record 2020-2025 as validated baseline readings
        dga_rows = q_dicts(con, """
            SELECT codigo, estacion, fecha, hora, parametro, unidad,
                   TRY_CAST(valor AS DOUBLE) AS v, bajo_ld
            FROM wq_dga_2020_2025
            WHERE TRY_CAST(valor AS DOUBLE) IS NOT NULL
            ORDER BY codigo, parametro, fecha, hora
        """)
        grouped_dga: dict[tuple, list] = {}
        for r in dga_rows:
            grouped_dga.setdefault((str(r["codigo"]), r["parametro"]), []).append(r)
        for (sid, param), items in grouped_dga.items():
            st = stations.get(sid)
            if st is None:
                continue
            latest = items[-1]
            key = canonical_param(param)
            st["readings"].append({
                "parameter": param, "parameter_key": key,
                "unit": latest["unidad"], "value": clean_num(latest["v"]),
                "timestamp": f"{latest['fecha']}T{latest['hora'] or '00:00:00'}",
                "source": "gemstat_validated",
                "source_detail": "DGA national network 2020-2025",
                "censored": bool(latest["bajo_ld"]),
                "historical": True,
            })
            if key in SERIES_PARAMS and len(items) > 1:
                if key not in st["series"]:
                    pts = [[f"{x['fecha']}T{x['hora'] or '00:00:00'}",
                            clean_num(x["v"])] for x in items[-40:]]
                    st["series"][key] = {
                        "label": param, "unit": latest["unidad"],
                        "source": "gemstat_validated", "points": pts,
                    }
            ts = f"{latest['fecha']}T{latest['hora'] or '00:00:00'}"
            if ts > (st.get("latest_ts") or ""):
                st["latest_ts"] = ts

    attach_hydrometric(stations, alerts, embalses, city["bbox"], "santiago")

    # compact readings: keep focus + priority params (max 24 per station)
    out_stations = []
    for st in stations.values():
        readings = st.pop("readings", [])
        # keep latest per (parameter_key, source)
        best: dict[tuple, dict] = {}
        for rd in readings:
            sig = (rd.get("parameter_key"), rd.get("source"))
            prev = best.get(sig)
            if prev is None or (rd.get("timestamp") or "") > (prev.get("timestamp") or ""):
                best[sig] = rd
        kept = list(best.values())
        kept.sort(key=lambda r: (
            SERIES_PRIORITY.index(r["parameter_key"])
            if r.get("parameter_key") in SERIES_PRIORITY else 99,
            r.get("parameter") or "",
        ))
        st["readings"] = kept[:24]
        # keep only series worth showing (cap 8 per station)
        series = st.get("series") or {}
        if series:
            keys = sorted(series, key=lambda k: (
                SERIES_PRIORITY.index(k) if k in SERIES_PRIORITY else 99))
            st["series"] = {k: series[k] for k in keys[:8]}
        st["n_readings"] = len(st["readings"])
        out_stations.append(st)

    return {"city": city, "stations": out_stations}


def build_other_city(city: dict, alerts: list, embalses: list) -> dict:
    cat = read_json(STATIONS_DIR / f"{city['id']}_stations.json", {}) or {}
    stations: dict[str, dict] = {}
    for row in cat.get("stations", []):
        if not in_bbox(row.get("lat"), row.get("lon"), city["bbox"]):
            continue
        st = make_station_base(
            row["id"], row["name"], row.get("lat"), row.get("lon"),
            city=city["id"], basin=row.get("basin"), subbasin=row.get("subbasin"),
            subsubbasin=row.get("subsubbasin"), comuna=row.get("comuna"),
            altitude_m=clean_num(row.get("altitude_m")),
            type_raw=row.get("type_raw"), parameters_raw=row.get("parameters_raw"),
            has={"lab": True, "sensor": False, "flow": False},
        )
        stations[st["id"]] = st
    attach_hydrometric(stations, alerts, embalses, city["bbox"], city["id"])
    out = []
    for st in stations.values():
        readings = st.pop("readings", [])
        st["readings"] = readings[:8]
        st["n_readings"] = len(st["readings"])
        st["series"] = {}
        out.append(st)
    return {"city": city, "stations": out}


def build_geojson(city_docs: list[dict]) -> dict:
    features = []
    for doc in city_docs:
        city_id = doc["city"]["id"]
        for st in doc["stations"]:
            if st.get("lat") is None or st.get("lon") is None:
                continue
            features.append({
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [st["lon"], st["lat"]]},
                "properties": {
                    "id": st["id"], "city": city_id, "name": st["name"],
                    "source": st.get("source"), "type": st.get("type"),
                    "status": st.get("status", "nodata"),
                    "latest_ts": st.get("latest_ts"),
                    "ts": st.get("latest_ts"),
                    "n_readings": st.get("n_readings", 0),
                    "n_alerts": st.get("n_alerts", 0),
                },
            })
    return {
        "type": "FeatureCollection",
        "generated_utc": now_utc(),
        "features": features,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cities", default="all")
    args = parser.parse_args()

    registry = load_cities()
    has_duck = duckdb is not None and DUCKDB_PATH.exists()
    con = duckdb.connect(str(DUCKDB_PATH), read_only=True) if has_duck else None
    if not has_duck:
        print("[build] no se encontró data/santiago.duckdb — las capas de "
              "laboratorio/sensor de Santiago quedarán escasas")

    alerts, embalses = load_hydrometric()
    if not alerts:
        print("[build] falta data/live/dga_alertas.json — ejecuta fetch_dga.py")

    standards = build_standards(con, has_duck)
    if standards and (has_duck or not (DATA / "standards.json").exists()):
        write_json(DATA / "standards.json", {
            "generated_utc": now_utc(),
            "sources": ["DS 53/2013 (Mapocho MP-1/MP-2, Lampa LA-1)",
                        "NCh 1333 calidad de agua de riego"],
            "limits": standards,
        })

    if has_duck or not (HISTORY_DIR / "baseline_stats.json").exists():
        baseline = build_baseline(con, has_duck)
        gemstat_baseline = read_json(HISTORY_DIR / "gemstat_baseline.json")
        if gemstat_baseline:
            baseline["gemstat"] = gemstat_baseline
            baseline["sources"].extend(gemstat_baseline.get("sources", []))
        write_json(HISTORY_DIR / "baseline_stats.json", baseline)

    if has_duck or not (HISTORY_DIR / "recent_exceedances.json").exists():
        recent = build_recent_exceedances(con, has_duck)
        write_json(HISTORY_DIR / "recent_exceedances.json", recent)

    wanted = None if args.cities == "all" else set(args.cities.split(","))
    docs = []
    for city in registry["cities"]:
        if wanted and city["id"] not in wanted:
            continue
        if city["id"] == "santiago":
            doc = build_santiago(con, has_duck, registry, alerts, embalses)
        else:
            doc = build_other_city(city, alerts, embalses)
        doc["generated_utc"] = now_utc()
        doc["sources_note"] = (
            "Capas en vivo/validadas según SOURCES.md; la exportación del portal "
            "GEMStat requiere inicio de sesión, aquí la línea base es DGA 2020-2025 + SMA 2026."
        )
        write_json(LATEST_DIR / f"{city['id']}.json", doc)
        docs.append(doc)
        print(f"[build] {city['id']}: {len(doc['stations'])} estaciones -> "
              f"data/latest/{city['id']}.json")
        if con is not None and wanted and city["id"] != "santiago":
            pass

    if not wanted or "santiago" in wanted:
        # stations_geo.json is rebuilt with all city files on disk
        all_docs = []
        for city in registry["cities"]:
            existing = read_json(LATEST_DIR / f"{city['id']}.json")
            if existing:
                all_docs.append(existing)
        write_json(DATA / "stations_geo.json", build_geojson(all_docs))
    else:
        all_docs = []
        for city in registry["cities"]:
            existing = read_json(LATEST_DIR / f"{city['id']}.json")
            if existing:
                all_docs.append(existing)
        write_json(DATA / "stations_geo.json", build_geojson(all_docs))

    print("[build] listo")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
