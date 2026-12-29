#!/usr/bin/env python3
"""Construye los datos del monitor Mapocho (mediciones del río Mapocho).

Lee el registro histórico curado de calidad de agua del monitor de agua
(`water_monitor/data/history/water_quality_history.json`), los límites
normativos (`water_monitor/data/standards.json`) y la red hidrográfica de
Santiago (`water_monitor/data/geo/santiago_rivers.geojson`), y escribe:

  - mapocho/data/mapocho.json               estaciones, parámetros, series y superaciones
  - mapocho/data/rivers_mapocho.geojson     ríos y esteros de la cuenca del Mapocho

El registro curado Mapocho (Zenodo 10.5281/zenodo.25573961, CC-BY-4.0) contiene
laboratorio SMA 2026, red DGA 2020-2025 y sensores diarios DGA 2020-2026; sus
30 estaciones pertenecen a la cuenca del río Mapocho y sus afluentes.

Uso:
  python mapocho/scripts/build_mapocho.py
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "mapocho" / "data"
OUT_JSON = DATA_DIR / "mapocho.json"
OUT_RIVERS = DATA_DIR / "rivers_mapocho.geojson"

HISTORY = ROOT / "water_monitor" / "data" / "history" / "water_quality_history.json"
STANDARDS = ROOT / "water_monitor" / "data" / "standards.json"
RIVERS = ROOT / "water_monitor" / "data" / "geo" / "santiago_rivers.geojson"

KEY_PARAMS = [
    "cobre total",
    "manganeso total",
    "hierro total",
    "arsenico total",
    "zinc total",
    "plomo total",
    "cadmio total",
    "sulfato",
    "ph",
    "conductividad especifica",
    "turbiedad",
    "oxigeno disuelto",
]

RIVER_NAMES = {
    "Río Mapocho",
    "Estero Lampa",
    "Río Colina",
    "Estero El Arrayán",
    "Zanjón de la Aguada",
    "Río Molina",
    "Río San Francisco",
    "Estero del Manzanito",
}

SOURCE_LABELS = {
    "DGA": "DGA red nacional 2020-2025",
    "SMA": "SMA fiscalización 2026",
    "DGA_SENSOR": "DGA sensor diario 2020-2026",
}


def now_utc() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def read_json(path: Path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def write_json_if_changed(path: Path, doc: dict) -> bool:
    """Escribe JSON compacto solo si cambió el contenido (ignora generated_utc)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            old = read_json(path)
            old_cmp = {k: v for k, v in old.items() if k != "generated_utc"}
            new_cmp = {k: v for k, v in doc.items() if k != "generated_utc"}
            if old_cmp == new_cmp:
                return False
        except Exception:  # noqa: BLE001
            pass
    text = json.dumps(doc, ensure_ascii=False, separators=(",", ":"), default=str)
    path.write_text(text, encoding="utf-8")
    return True


def station_group(station: dict) -> str:
    name = (station.get("name") or "").lower().strip()
    if name.startswith("río mapocho") or name.startswith("rio mapocho") or name.startswith("mapocho,"):
        return "Río Mapocho"
    if name.startswith((
        "estero yerba loca", "río molina", "estero manzanito",
        "estero arrayán", "estero arrayan", "yerba loca antes",
    )):
        return "Afluentes cordilleranos"
    if name.startswith((
        "estero lampa", "canal colina", "río colina", "estero colina",
    )):
        return "Afluentes y canales"
    if any(k in name for k in (
        "san francisco", "dolores", "plomo", "piches", "valenzuela",
        "san enrique", "vega dolores",
    )):
        return "Estero San Francisco y quebradas"
    if any(k in name for k in ("lampa", "colina", "canal")):
        return "Afluentes y canales"
    if any(k in name for k in ("molina", "yerba loca", "manzanito", "array")):
        return "Afluentes cordilleranos"
    return "Otros puntos de la cuenca"

def norm_key(text: str) -> str:
    t = (text or "").lower()
    for a, b in (("á", "a"), ("é", "e"), ("í", "i"), ("ó", "o"), ("ú", "u"), ("ü", "u")):
        t = t.replace(a, b)
    t = t.replace("(", "").replace(")", "")
    return " ".join(t.split())


def strictest_limit(limits: list[dict], area: str | None):
    """Elige el límite más exigente aplicable a la estación.

    Aplica NCh 1333 riego (area 'todas') y DS 53/2013 si coincide el área de
    la estación (MP-1, MP-2, LA-1). Para cada cota toma el valor más estricto.
    """
    candidates = []
    for lim in limits:
        a = (lim.get("area") or "").strip()
        if a == "todas":
            candidates.append(lim)
        elif area and a == area:
            candidates.append(lim)
    if not candidates:
        return None

    mins = [(lim["min"], lim) for lim in candidates if lim.get("min") is not None]
    maxs = [(lim["max"], lim) for lim in candidates if lim.get("max") is not None]
    if not mins and not maxs:
        return None
    low, low_lim = (max(mins, key=lambda x: x[0]) if mins else (None, None))
    high, high_lim = (min(maxs, key=lambda x: x[0]) if maxs else (None, None))
    binding = low_lim if low_lim is not None else high_lim
    if low_lim is not None and high_lim is not None and low_lim is not high_lim:
        norm = f"{low_lim.get('norm')} + {high_lim.get('norm')}"
    else:
        norm = binding.get("norm") if binding else ""
    return {
        "norm": norm,
        "area": area or "todas",
        "min": low,
        "max": high,
        "unit": binding.get("unit") if binding else None,
        "norms": sorted({lim.get("norm") for lim in candidates if lim.get("norm")}),
    }


def main() -> int:
    hist = read_json(HISTORY)
    standards = read_json(STANDARDS)
    rivers = read_json(RIVERS)

    # ---- estaciones y metadatos base
    stations = []
    station_by_id = {}
    for st in hist.get("stations", []):
        item = {
            "id": st["id"],
            "name": st.get("name") or st["id"],
            "lat": st.get("lat"),
            "lon": st.get("lon"),
            "elev_m": st.get("elev_m"),
            "source": st.get("source") or "",
            "area_ds53": st.get("area_ds53"),
            "group": station_group(st),
        }
        stations.append(item)
        station_by_id[item["id"]] = item

    # ---- parámetros con límites desde standards (y fallback desde history)
    limits_by_key: dict[str, list[dict]] = defaultdict(list)
    for lim in standards.get("limits", []):
        key = lim.get("key") or norm_key(lim.get("parameter") or "")
        if not key:
            continue
        limits_by_key[key].append({
            "norm": lim.get("norm"),
            "area": lim.get("area"),
            "parameter": lim.get("parameter"),
            "unit": lim.get("unit"),
            "min": lim.get("min"),
            "max": lim.get("max"),
        })

    parameters = []
    param_by_key = {}
    for p in hist.get("parameters", []):
        key = p["key"]
        lims = limits_by_key.get(key)
        if not lims:
            lims = p.get("limits") or []
        item = {
            "key": key,
            "label": p.get("label") or key,
            "unit": p.get("unit") or "",
            "n_points": p.get("n_points") or 0,
            "n_stations": p.get("n_stations") or 0,
            "start": p.get("start"),
            "end": p.get("end"),
            "limits": lims,
        }
        parameters.append(item)
        param_by_key[key] = item
    parameters.sort(key=lambda x: (
        0 if x["key"] in KEY_PARAMS else 1,
        KEY_PARAMS.index(x["key"]) if x["key"] in KEY_PARAMS else 0,
        -x["n_points"], x["label"].lower(),
    ))

    # ---- series y superaciones
    series_out = []
    station_stats = defaultdict(lambda: {
        "n_points": 0, "n_lab": 0, "n_sensor": 0, "params": set(),
        "first": None, "last": None, "latest": None,
        "n_exceedances": 0, "max_times_limit": 0.0, "worst_param": None,
        "n_censored": 0,
    })
    exceedance_count = 0
    exc_by_param = defaultdict(lambda: {
        "n": 0, "n_stations": set(), "max_times_limit": 0.0,
        "worst_value": None, "worst_limit": None, "worst_station": None,
        "norm": None, "unit": None,
    })
    exc_by_station = defaultdict(lambda: {
        "n": 0, "max_times_limit": 0.0, "worst_param": None,
        "worst_value": None, "worst_limit": None, "norms": set(),
    })
    exc_by_norm = Counter()
    top_exc = []
    MAX_TOP_EXC = 500

    for s in hist.get("series", []):
        sid = s["station_id"]
        pkey = s["param_key"]
        source = s.get("source") or ""
        pmeta = param_by_key.get(pkey) or {"label": pkey, "unit": s.get("unit") or ""}
        st = station_by_id.get(sid) or {
            "id": sid, "name": sid, "lat": None, "lon": None, "elev_m": None,
            "source": "", "area_ds53": None, "group": "Otros puntos de la cuenca",
        }
        station_by_id.setdefault(sid, st)
        if sid not in {x["id"] for x in stations}:
            stations.append(st)

        pts = s.get("points") or []
        if pts:
            st_stats = station_stats[sid]
            st_stats["n_points"] += len(pts)
            if source == "DGA_SENSOR":
                st_stats["n_sensor"] += len(pts)
            else:
                st_stats["n_lab"] += len(pts)
            st_stats["params"].add(pkey)
            first_day = str(pts[0][0])[:10]
            last_day = str(pts[-1][0])[:10]
            if st_stats["first"] is None or first_day < st_stats["first"]:
                st_stats["first"] = first_day
            if st_stats["last"] is None or last_day > st_stats["last"]:
                st_stats["last"] = last_day
            # última medición global de la estación
            last_pt = pts[-1]
            if st_stats["latest"] is None or str(last_pt[0]) > str(st_stats["latest"]["ts"]):
                st_stats["latest"] = {
                    "ts": last_pt[0], "value": last_pt[1],
                    "censored": bool(last_pt[2]) if len(last_pt) > 2 else False,
                    "param_key": pkey, "parameter": pmeta["label"],
                    "unit": s.get("unit") or pmeta.get("unit") or "",
                    "source": source, "source_label": s.get("source_label") or SOURCE_LABELS.get(source, source),
                }
            for p in pts:
                if len(p) > 2 and p[2]:
                    st_stats["n_censored"] += 1

        # límite aplicable
        lim = strictest_limit(
            limits_by_key.get(pkey) or pmeta.get("limits") or [],
            st.get("area_ds53"),
        )

        # puntos con superación (no censurados)
        if lim:
            lo, hi = lim.get("min"), lim.get("max")
            for p in pts:
                ts, val = str(p[0]), p[1]
                censored = bool(p[2]) if len(p) > 2 else False
                if censored or val is None:
                    continue
                try:
                    v = float(val)
                except (TypeError, ValueError):
                    continue
                direction = None
                limit_val = None
                if hi is not None and v > float(hi):
                    direction, limit_val = "max", float(hi)
                elif lo is not None and v < float(lo):
                    direction, limit_val = "min", float(lo)
                if direction is None:
                    continue
                if direction == "max":
                    times = v / limit_val if limit_val else float("inf")
                    excess = (v - limit_val) / abs(limit_val) * 100 if limit_val else None
                else:
                    times = limit_val / v if v else float("inf")
                    excess = (limit_val - v) / abs(limit_val) * 100 if limit_val else None
                exc = {
                    "station_id": sid,
                    "station_name": st.get("name") or sid,
                    "param_key": pkey,
                    "parameter": pmeta["label"],
                    "unit": s.get("unit") or pmeta.get("unit") or "",
                    "value": v,
                    "limit": limit_val,
                    "limit_min": lo,
                    "limit_max": hi,
                    "direction": direction,
                    "norm": lim.get("norm"),
                    "area": lim.get("area"),
                    "source": source,
                    "source_label": s.get("source_label") or SOURCE_LABELS.get(source, source),
                    "timestamp": ts,
                    "times_limit": round(times, 2),
                    "excess_pct": round(excess, 1) if excess is not None else None,
                }
                exceedance_count += 1
                agg = exc_by_param[pkey]
                agg["n"] += 1
                agg["n_stations"].add(sid)
                if times > agg["max_times_limit"]:
                    agg["max_times_limit"] = times
                    agg["worst_value"] = v
                    agg["worst_limit"] = limit_val
                    agg["worst_station"] = st.get("name") or sid
                    agg["norm"] = lim.get("norm")
                    agg["unit"] = s.get("unit") or pmeta.get("unit") or ""
                agg["norm"] = agg["norm"] or lim.get("norm")
                agg["unit"] = agg["unit"] or s.get("unit") or pmeta.get("unit") or ""
                st_agg = exc_by_station[sid]
                st_agg["n"] += 1
                st_agg["norms"].add(lim.get("norm"))
                if times > st_agg["max_times_limit"]:
                    st_agg["max_times_limit"] = times
                    st_agg["worst_param"] = pmeta["label"]
                    st_agg["worst_value"] = v
                    st_agg["worst_limit"] = limit_val
                    st_agg["worst_direction"] = direction
                exc_by_norm[lim.get("norm") or "sin norma"] += 1
                if len(top_exc) < MAX_TOP_EXC or times > top_exc[-1][0]:
                    top_exc.append((times, ts, exc))
                    top_exc.sort(key=lambda x: (-x[0], x[1]), reverse=False)
                    top_exc = top_exc[:MAX_TOP_EXC]

        series_out.append({
            "station_id": sid,
            "param_key": pkey,
            "source": source,
            "source_label": s.get("source_label") or SOURCE_LABELS.get(source, source),
            "unit": s.get("unit") or pmeta.get("unit") or "",
            "points": pts,
        })

    # ---- enriquecer estaciones con estadísticas y límite aplicable
    for st in stations:
        st_stats = station_stats[st["id"]]
        exc_st = exc_by_station[st["id"]]
        st["n_points"] = st_stats["n_points"]
        st["n_lab"] = st_stats["n_lab"]
        st["n_sensor"] = st_stats["n_sensor"]
        st["n_censored"] = st_stats["n_censored"]
        st["n_params"] = len(st_stats["params"])
        st["first"] = st_stats["first"]
        st["last"] = st_stats["last"]
        st["latest"] = st_stats["latest"]
        st["n_exceedances"] = exc_st["n"]
        st["max_times_limit"] = round(exc_st["max_times_limit"], 2) if exc_st["max_times_limit"] else 0
        st["worst_param"] = exc_st["worst_param"]
        st["worst_value"] = exc_st["worst_value"]
        st["worst_limit"] = exc_st["worst_limit"]
        st["worst_direction"] = exc_st.get("worst_direction")
        st["norms"] = sorted(n for n in exc_st["norms"] if n)
    stations.sort(key=lambda s: (
        0 if s["group"] == "Río Mapocho" else 1,
        -(s.get("n_points") or 0), s["name"].lower(),
    ))

    # ---- resúmenes de superaciones
    by_param = []
    for pkey, agg in exc_by_param.items():
        pmeta = param_by_key.get(pkey) or {"label": pkey, "unit": ""}
        by_param.append({
            "param_key": pkey,
            "parameter": pmeta["label"],
            "unit": agg.get("unit") or pmeta.get("unit") or "",
            "n": agg["n"],
            "n_stations": len(agg["n_stations"]),
            "max_times_limit": round(agg["max_times_limit"], 2),
            "worst_value": agg["worst_value"],
            "worst_limit": agg["worst_limit"],
            "worst_station": agg["worst_station"],
            "norm": agg["norm"],
        })
    by_param.sort(key=lambda x: (-x["max_times_limit"], -x["n"]))

    by_station = []
    for sid, agg in exc_by_station.items():
        st = station_by_id.get(sid) or {}
        by_station.append({
            "station_id": sid,
            "station_name": st.get("name") or sid,
            "group": st.get("group"),
            "lat": st.get("lat"),
            "lon": st.get("lon"),
            "n": agg["n"],
            "max_times_limit": round(agg["max_times_limit"], 2),
            "worst_param": agg["worst_param"],
            "worst_value": agg["worst_value"],
            "worst_limit": agg["worst_limit"],
            "worst_direction": agg.get("worst_direction"),
            "norms": sorted(n for n in agg["norms"] if n),
        })
    by_station.sort(key=lambda x: (-x["max_times_limit"], -x["n"]))

    top_exc_list = [item[2] for item in top_exc]

    # ---- ventana reciente (últimos 30 días del registro)
    dates = [str(p[0])[:10] for s in series_out for p in s["points"]]
    start = min(dates) if dates else None
    end = max(dates) if dates else None
    recent_start = None
    if end:
        try:
            from datetime import timedelta

            end_dt = datetime.fromisoformat(end)
            recent_start = (end_dt - timedelta(days=30)).isoformat()[:10]
        except ValueError:
            recent_start = end

    # ---- red hidrográfica del Mapocho (filtrada del GeoJSON de Santiago)
    river_features = []
    for ft in (rivers.get("features") or []):
        props = ft.get("properties") or {}
        name = props.get("name") or ""
        if name in RIVER_NAMES:
            river_features.append(ft)
    rivers_doc = {
        "type": "FeatureCollection",
        "name": "red_hidrografica_mapocho",
        "source": "OpenStreetMap vía Overpass (© colaboradores de OpenStreetMap, ODbL)",
        "features": river_features,
    }

    n_lab = sum(len(s["points"]) for s in series_out if s["source"] in ("DGA", "SMA"))
    n_sensor = sum(len(s["points"]) for s in series_out if s["source"] == "DGA_SENSOR")

    doc = {
        "generated_utc": now_utc(),
        "title": "Monitor Mapocho · mediciones del río Mapocho y sus afluentes",
        "sources": [
            "Registro curado Mapocho (Zenodo 10.5281/zenodo.25573961, CC-BY-4.0): "
            "laboratorio SMA 2026, red DGA 2020-2025 y sensores diarios DGA 2020-2026",
            "Límites DS 53/2013 (MP-1, MP-2, LA-1) y NCh 1333 de riego",
            "Red hidrográfica OpenStreetMap vía Overpass (ODbL)",
        ],
        "notes": [
            "Las 30 estaciones provienen del registro curado Mapocho: río Mapocho, "
            "Estero San Francisco y quebradas, afluentes cordilleranos y canales.",
            "Cada punto de laboratorio es una determinación; los valores con "
            "bajo_ld=1 (censored=1) son límites de reporte, no mediciones, y no se "
            "cuentan como superaciones.",
            "Los sensores DGA son promedios diarios de registros cada 30 minutos.",
            "Las superaciones comparan cada punto no censurado con el límite más "
            "exigente aplicable a la estación: NCh 1333 de riego para todas y "
            "DS 53/2013 cuando la estación tiene área MP-1, MP-2 o LA-1.",
            "Las estaciones SMA sin coordenadas no se ubican en el mapa, pero sí "
            "aparecen en las series y tablas.",
            f"Ventana reciente de superaciones: últimos 30 días hasta {end}.",
        ],
        "coverage": {
            "start": start,
            "end": end,
            "lab_points": n_lab,
            "sensor_points": n_sensor,
            "total_points": n_lab + n_sensor,
            "stations": len(stations),
            "stations_on_map": sum(1 for s in stations if s.get("lat") is not None and s.get("lon") is not None),
            "parameters": len(parameters),
            "exceedances_total": exceedance_count,
            "recent_window_start": recent_start,
            "recent_window_end": end,
        },
        "key_params": [k for k in KEY_PARAMS if k in param_by_key],
        "groups": [
            "Río Mapocho",
            "Estero San Francisco y quebradas",
            "Afluentes cordilleranos",
            "Afluentes y canales",
            "Otros puntos de la cuenca",
        ],
        "stations": stations,
        "parameters": parameters,
        "series": series_out,
        "exceedances": {
            "total": exceedance_count,
            "by_param": by_param,
            "by_station": by_station,
            "by_norm": dict(sorted(exc_by_norm.items())),
            "top": top_exc_list,
            "recent_window": {"start": recent_start, "end": end},
        },
    }

    changed = write_json_if_changed(OUT_JSON, doc)
    rivers_changed = write_json_if_changed(OUT_RIVERS, rivers_doc)
    print(
        f"[mapocho] {len(stations)} estaciones, {len(parameters)} parámetros, "
        f"{len(series_out)} series, {n_lab} puntos lab + {n_sensor} sensor, "
        f"{exceedance_count} superaciones -> {OUT_JSON.relative_to(ROOT)} "
        f"({OUT_JSON.stat().st_size / 1024:.0f} KB, {'actualizado' if changed else 'sin cambios'})"
    )
    print(
        f"[mapocho] red hidrográfica: {len(river_features)} trazados -> "
        f"{OUT_RIVERS.relative_to(ROOT)} ({'actualizado' if rivers_changed else 'sin cambios'})"
    )
    if start and end:
        print(f"[mapocho] cobertura {start} -> {end}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
