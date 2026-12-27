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
        val = clean_num(r["valor"])
        lim = clean_num(r["limite"])
        pct = round((val - lim) / abs(lim) * 100, 2) if (val is not None and lim) else None
        items.append({
            "source": "SMA" if "SMA" in str(r["fuente"]).upper() else r["fuente"],
            "norm": r["norma"],
            "station": r["punto"] or r["codigo"],
            "ts": f"{r['fecha']}T{r['hora'] or '00:00:00'}",
            "parameter": r["parametro"],
            "unit": r["unidad"],
            "value": val,
            "limit": lim,
            "times_limit": clean_num(r["veces_limite"]),
            "pct_over_limit": pct,
            "flag": r["marca"],
        })
    return {
        "generated_utc": now_utc(),
        "window_start": cutoff,
        "window_end": max_date.isoformat(),
        "count": len(items),
        "items": items,
    }


def _haversine_km(lat1, lon1, lat2, lon2) -> float:
    if None in (lat1, lon1, lat2, lon2):
        return 0.0
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


# Cadena esquemática aguas arriba -> aguas abajo de la cuenca Maipo-Mapocho.
# Los nodos con station_id usan la estación DGA real; CTR es un punto aproximado
# del tramo urbano (Santiago centro) para ilustrar el impacto de un derrame urbano.
HYDRO_CHAIN_SPEC = [
    {"id": "SF", "short": "San Francisco", "label": "Estero San Francisco (aguas arriba, sector Los Bronces)", "station_id": "05721016", "river": "Estero San Francisco"},
    {"id": "YL", "short": "Yerba Loca", "label": "Estero Yerba Loca antes de la junta", "station_id": "05721001", "river": "Estero Yerba Loca"},
    {"id": "MOL", "short": "Molina", "label": "Río Molina antes de la junta", "station_id": "05720001", "river": "Río Molina"},
    {"id": "ALM", "short": "Los Almendros", "label": "Río Mapocho en Los Almendros (entrada oriente a Santiago)", "station_id": "05722002", "river": "Río Mapocho"},
    {"id": "LHT", "short": "Las Hualtatas", "label": "Río Mapocho después de la junta de Estero Las Hualtatas", "station_id": "05730060", "river": "Río Mapocho"},
    {"id": "CTR", "short": "Santiago centro", "label": "Río Mapocho en Santiago centro (tramo urbano, aprox.)", "station_id": None,
     "lat": -33.4320, "lon": -70.6600, "elev_m": 560.0, "river": "Río Mapocho"},
    {"id": "ZAN", "short": "Zanjón de la Aguada", "label": "Río Mapocho después de la junta del Zanjón de la Aguada", "station_id": "05737020", "river": "Río Mapocho"},
    {"id": "TRE", "short": "El Trebal", "label": "Río Mapocho en El Trebal", "station_id": "05737019", "river": "Río Mapocho"},
    {"id": "MON", "short": "El Monte", "label": "Río Mapocho en El Monte (cuenca baja)", "station_id": "05737005", "river": "Río Mapocho", "elev_m": 350.0},
]


def build_hydrology(con, has_duck: bool) -> dict:
    """Resumen hidrológico de la cuenca Maipo-Mapocho para escenarios de derrame."""
    if not has_duck:
        return {}
    stats_rows = q_dicts(con, """
        SELECT codigo, estacion, variable, COUNT(*) AS n,
               quantile_cont(valor, 0.10) AS p10,
               median(valor) AS p50,
               quantile_cont(valor, 0.90) AS p90,
               MIN(fecha) AS first_date, MAX(fecha) AS last_date
        FROM wq_caudal_lluvia
        WHERE variable IN ('caudal', 'prep')
        GROUP BY 1,2,3
    """)
    flow: dict[str, dict] = {}
    for r in stats_rows:
        if r["variable"] != "caudal":
            continue
        flow[str(r["codigo"])] = {
            "name": r["estacion"],
            "n": int(r["n"]),
            "p10": clean_num(r["p10"]),
            "p50": clean_num(r["p50"]),
            "p90": clean_num(r["p90"]),
            "first_date": str(r["first_date"]),
            "last_date": str(r["last_date"]),
        }
    rain_rows = q_dicts(con, """
        WITH m AS (SELECT MAX(fecha) AS fmax FROM wq_caudal_lluvia WHERE variable = 'prep')
        SELECT codigo, SUM(valor) AS rain30, MAX(fecha) AS last_rain
        FROM wq_caudal_lluvia, m
        WHERE variable = 'prep' AND fecha > m.fmax - INTERVAL 30 DAY
        GROUP BY 1
    """)
    rain = {str(r["codigo"]): r for r in rain_rows}

    coords: dict[str, dict] = {}
    for r in q_dicts(con, """
        SELECT codigo AS cod_bna, nombre AS estacion, lat, lon, altitud_m
        FROM wq_estaciones
    """):
        coords[str(r["cod_bna"])] = r
    for r in q_dicts(con, """
        SELECT cod_bna, estacion, lat, lon, altitud_m FROM dga_estaciones_rm
    """):
        base = str(r["cod_bna"]).split("-")[0]
        coords.setdefault(base, r)
        coords.setdefault(str(r["cod_bna"]), r)

    def lookup_coord(code: str | None):
        if not code:
            return None
        base = code.split("-")[0]
        return coords.get(code) or coords.get(base)

    def stats_for(code: str | None):
        if not code:
            return None
        base = code.split("-")[0]
        return flow.get(code) or flow.get(base)

    stations = []
    for code, s in flow.items():
        c = lookup_coord(code) or {}
        r = rain.get(code) or {}
        pts = q_dicts(con, f"""
            SELECT fecha, valor FROM wq_caudal_lluvia
            WHERE codigo = '{code}' AND variable = 'caudal' AND valor IS NOT NULL
            ORDER BY fecha DESC LIMIT 60
        """)
        stations.append({
            "id": code,
            "name": s["name"],
            "lat": clean_num(c.get("lat")),
            "lon": clean_num(c.get("lon")),
            "elev_m": clean_num(c.get("altitud_m")),
            "p10": s["p10"], "p50": s["p50"], "p90": s["p90"],
            "n": s["n"],
            "first_date": s["first_date"], "last_date": s["last_date"],
            "rain30": clean_num(r.get("rain30")),
            "rain_last_date": str(r["last_rain"]) if r.get("last_rain") else None,
            "spark": [[str(x["fecha"]), clean_num(x["valor"])]
                      for x in reversed(pts)],
        })
    stations.sort(key=lambda x: -(x.get("elev_m") or 0))

    # Nodos de la cadena con coordenadas reales (o aproximadas en el tramo urbano)
    chain = []
    for spec in HYDRO_CHAIN_SPEC:
        c = lookup_coord(spec.get("station_id")) or {}
        lat = spec.get("lat", clean_num(c.get("lat")))
        lon = spec.get("lon", clean_num(c.get("lon")))
        elev = spec.get("elev_m", clean_num(c.get("altitud_m")))
        s = stats_for(spec.get("station_id"))
        chain.append({
            "id": spec["id"],
            "short": spec["short"],
            "label": spec["label"],
            "river": spec["river"],
            "station_id": spec.get("station_id"),
            "lat": lat, "lon": lon, "elev_m": elev,
            "p10": s["p10"] if s else None,
            "p50": s["p50"] if s else None,
            "p90": s["p90"] if s else None,
            "flow_estimated": s is None,
        })

    # Caudales faltantes: interpolar entre la última estación medida aguas arriba
    # (Los Almendros) y El Trebal; El Monte hereda El Trebal como cota inferior.
    alm_idx = next(i for i, n in enumerate(chain) if n["id"] == "ALM")
    tre_idx = next(i for i, n in enumerate(chain) if n["id"] == "TRE")
    alm, tre = chain[alm_idx], chain[tre_idx]
    leg_km = []
    for a, b in zip(chain[alm_idx:tre_idx], chain[alm_idx + 1:tre_idx + 1]):
        leg_km.append(_haversine_km(a["lat"], a["lon"], b["lat"], b["lon"]) * 1.3)
    total_km = sum(leg_km) or 1.0
    acc = 0.0
    for i in range(alm_idx + 1, tre_idx):
        acc += leg_km[i - (alm_idx + 1)]
        f = acc / total_km
        node = chain[i]
        for sc in ("p10", "p50", "p90"):
            node[sc] = clean_num(alm[sc] + f * (tre[sc] - alm[sc])) if (alm[sc] is not None and tre[sc] is not None) else None
        node["flow_estimated"] = True
        node["flow_basis"] = "interpolado entre Los Almendros y El Trebal"
    for node in chain[tre_idx + 1:]:
        for sc in ("p10", "p50", "p90"):
            node[sc] = tre[sc]
        node["flow_estimated"] = True
        node["flow_basis"] = "cota inferior: caudal de El Trebal"

    # Distancia acumulada aproximada (línea recta x 1,3 de sinuosidad)
    acc_km = 0.0
    for i, node in enumerate(chain):
        if i > 0:
            prev = chain[i - 1]
            acc_km += _haversine_km(prev["lat"], prev["lon"], node["lat"], node["lon"]) * 1.3
        node["km"] = round(acc_km, 1)

    return {
        "generated_utc": now_utc(),
        "basin": "Maipo–Mapocho",
        "sources": [
            "DGA – caudal y lluvia diarios 2020–2026 (registro curado Mapocho, Zenodo 10.5281/zenodo.25573961, CC-BY-4.0)",
            "DGA – catálogo de estaciones de calidad de aguas (ArcGIS)",
        ],
        "notes": [
            "Los caudales son estadísticas históricas diarias (p10, mediana, p90) del registro curado; la fecha de la última observación varía por estación (ver columna «última»).",
            "El perfil longitudinal, las distancias (línea recta × 1,3) y los tiempos de viaje son un esquema ilustrativo (v ≈ 0,35·Q^0,4 m/s), no un modelo hidráulico de transporte.",
            "La concentración añadida supone mezcla completa del derrame durante la duración indicada, sin decaimiento, adsorción ni sedimentación, y sin concentración basal; es educativo y no reemplaza una evaluación oficial.",
        ],
        "stations": stations,
        "chain": chain,
        "substances": [
            {"key": "cobre", "label": "Cobre total", "unit": "mg/L", "limit": 0.2,
             "norm": "NCh 1333 riego", "default_mass_kg": 100},
            {"key": "zinc", "label": "Zinc disuelto", "unit": "mg/L", "limit": 0.03,
             "norm": "DS 53/2013", "default_mass_kg": 50},
            {"key": "sulfato", "label": "Sulfato", "unit": "mg/L", "limit": 380.0,
             "norm": "DS 53/2013 MP-2", "default_mass_kg": 1000},
            {"key": "generico", "label": "Sustancia genérica", "unit": "mg/L",
             "limit": 1.0, "norm": "límite personalizado", "default_mass_kg": 100},
        ],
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

    if has_duck or not (DATA / "hydrology.json").exists():
        hydro = build_hydrology(con, has_duck)
        if hydro:
            write_json(DATA / "hydrology.json", hydro)
            print("[build] hidrología -> data/hydrology.json")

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
