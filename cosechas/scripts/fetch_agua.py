"""Extrae la amenaza hídrica para las cuencas Aconcagua (054), Maipo-Mapocho (057)
y Rapel/Cachapoal (060):

* Catálogo DGA de estaciones de calidad de agua (ArcGIS, sin clave).
* Resumen de superaciones NCh 1333 del registro de fiscalización SMA 2026 y de la
  red nacional DGA 2020-2025 que ya cura el monitor de agua del repositorio
  (water_monitor/data/history/).
* Recorta las capas de cuencas (cuenca y subcuenca) desde water_monitor/data/geo.

Escribe data/estaciones_agua.json y data/cuencas.geojson.
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (CUENCAS, DGA_QUALITY_LAYER, DATA, REPO, arcgis_page,  # noqa: E402
                    now_utc, read_json, write_json_if_changed)

FIELDS = (
    "COD_BNA,NOM_ESTACION,COD_REG,REGION,PROVINCIA,COMUNA,COD_CUEN,NOM_CUEN,"
    "NOM_SUBC,NOM_SSUBC,LATITUD,LONGITUD,ALTITUD_MSNM,TIPO_ESTACION_00,"
    "INSTITUCION,FECHA_INSTALACION,FECHA_SUSPENSION,PARAMETROS,LUGAR"
)


def main() -> None:
    # 1) Catálogo DGA de estaciones de calidad ---------------------------------
    rows = arcgis_page(
        DGA_QUALITY_LAYER,
        {
            "where": "COD_REG IN ('05','13','06')",
            "outFields": "*",
            "returnGeometry": "true",
            "outSR": 4326,
            "geometryPrecision": 5,
        },
        page=1000,
    )
    catalogo = []
    for f in rows:
        a = f["attributes"]
        if str(a.get("COD_CUEN") or "") not in CUENCAS:
            continue
        lon, lat = None, None
        geom = f.get("geometry") or {}
        if "x" in geom and "y" in geom:
            lon, lat = geom["x"], geom["y"]
        elif a.get("LONGITUD") is not None and a.get("LATITUD") is not None:
            lon, lat = a["LONGITUD"], a["LATITUD"]
        tipo = (a.get("TIPO_ESTACION_00") or "").strip()
        params = (a.get("PARAMETROS") or "").strip()
        catalogo.append({
            "cod_bna": a.get("COD_BNA"),
            "nombre": (a.get("NOM_ESTACION") or "").strip(),
            "region": a.get("REGION"),
            "comuna": a.get("COMUNA"),
            "cod_cuenca": a.get("COD_CUEN"),
            "cuenca": CUENCAS.get(str(a.get("COD_CUEN")), a.get("NOM_CUEN")),
            "subcuenca": a.get("NOM_SUBC"),
            "subsubcuenca": a.get("NOM_SSUBC"),
            "lat": round(lat, 5) if lat is not None else None,
            "lon": round(lon, 5) if lon is not None else None,
            "altitud_m": a.get("ALTITUD_MSNM"),
            "tipo": tipo.split("\n")[0] if tipo else None,
            "institucion": (a.get("INSTITUCION") or "").strip(),
            "lugar": a.get("LUGAR"),
            "fecha_instalacion": a.get("FECHA_INSTALACION"),
            "fecha_suspension": (a.get("FECHA_SUSPENSION") or "").strip() or None,
            "parametros": params.split("\n")[0][:180] if params else None,
        })
    print(f"catálogo DGA: {len(catalogo)} estaciones en cuencas {list(CUENCAS)}")

    # 2) Resumen de superaciones recientes (SMA 2026 + DGA) ---------------------
    recent = read_json(REPO / "water_monitor" / "data" / "history" /
                       "recent_exceedances.json") or {}
    items = recent.get("items", [])
    history = read_json(REPO / "water_monitor" / "data" / "history" /
                        "water_quality_history.json") or {}
    station_geo = {s.get("id"): s for s in history.get("stations", [])}

    # Mapa nombre de estación -> coordenadas (usa id o name del registro curado)
    name_coords: dict[str, tuple[float, float]] = {}
    for s in history.get("stations", []):
        if s.get("lat") is None or s.get("lon") is None:
            continue
        for key in (s.get("id"), s.get("name")):
            if key:
                name_coords[str(key)] = (s["lat"], s["lon"])

    by_station: dict[str, dict] = {}
    by_param: dict[str, dict] = defaultdict(lambda: {"n": 0, "max_times": 0.0})
    for it in items:
        st = it.get("station")
        rec = by_station.setdefault(st, {
            "station": st, "source": it.get("source"), "n_excedencias": 0,
            "max_times_limit": 0.0, "peor_parametro": None, "peor_valor": None,
            "peor_fecha": None, "peor_limite": None,
            "lat": None, "lon": None,
        })
        rec["n_excedencias"] += 1
        tl = float(it.get("times_limit") or 0)
        if tl > rec["max_times_limit"]:
            rec["max_times_limit"] = round(tl, 1)
            rec["peor_parametro"] = it.get("parameter")
            rec["peor_valor"] = it.get("value")
            rec["peor_fecha"] = it.get("ts")
            rec["peor_limite"] = it.get("limit")
        p = by_param[it.get("parameter")]
        p["n"] += 1
        p["max_times"] = round(max(p["max_times"], tl), 1)

        if rec["lat"] is None:
            coords = name_coords.get(str(st))
            if coords:
                rec["lat"], rec["lon"] = coords

    # 3) Resumen red DGA 2020-2025 frente a NCh 1333 ---------------------------
    standards = read_json(REPO / "water_monitor" / "data" / "standards.json") or {}
    nch = {l["key"]: l for l in standards.get("limits", [])
           if l.get("norm") == "NCh 1333 riego"}
    dga_summary: dict[str, dict] = {}
    for ser in history.get("series", []):
        if ser.get("source") != "DGA" or ser.get("param_key") not in nch:
            continue
        sid = ser["station_id"]
        s = station_geo.get(sid, {})
        lim = nch[ser["param_key"]]
        pts = ser.get("points", [])
        if not pts:
            continue
        rec = dga_summary.setdefault(sid, {
            "id": sid, "nombre": s.get("name", sid),
            "lat": s.get("lat"), "lon": s.get("lon"),
            "n_muestras": 0, "ultima_fecha": None,
            "max_ratio": 0.0, "peor_parametro": None,
            "ultimo_valor": None, "ultimo_parametro": None, "ultimo_ratio": None,
            "supera_nch": False,
        })
        for ts, val, censored in pts:
            if val is None:
                continue
            rec["n_muestras"] += 1
            ratio = None
            if lim.get("max") is not None and lim["max"]:
                ratio = float(val) / float(lim["max"])
            elif lim.get("min") is not None and float(val) < float(lim["min"]):
                ratio = float(lim["min"]) / max(float(val), 1e-6)
            if ratio is not None and ratio > rec["max_ratio"]:
                rec["max_ratio"] = round(ratio, 2)
                rec["peor_parametro"] = ser["param_key"]
            if rec["ultima_fecha"] is None or str(ts) > rec["ultima_fecha"]:
                rec["ultima_fecha"] = ts
                rec["ultimo_valor"] = val
                rec["ultimo_parametro"] = ser["param_key"]
                rec["ultimo_ratio"] = round(ratio, 2) if ratio is not None else None
            if ratio is not None and ratio > 1 and not censored:
                rec["supera_nch"] = True
    red_dga = sorted(dga_summary.values(),
                     key=lambda r: -(r["max_ratio"] or 0))

    # 4) Cuencas y subcuencas del estudio --------------------------------------
    src_basins = read_json(REPO / "water_monitor" / "data" / "geo" /
                           "santiago_basins.geojson") or {"features": []}
    feats = []
    for ft in src_basins.get("features", []):
        p = ft.get("properties", {})
        code = str(p.get("code") or "")
        level = p.get("level")
        if level not in ("cuenca", "subcuenca"):
            continue
        if level == "cuenca" and code[:3] not in CUENCAS:
            continue
        if level == "subcuenca" and code[:3] not in CUENCAS:
            continue
        # Solo subcuencas de interés del plan (Aconcagua, Maipo-Mapocho y Cachapoal)
        if level == "subcuenca" and code[:3] == "060" and not code.startswith(("0600", "0601")):
            continue
        feats.append({
            "type": "Feature",
            "geometry": ft["geometry"],
            "properties": {
                "level": level, "code": code, "name": p.get("name"),
                "area_km2": round(float(p.get("area_km2") or 0), 1),
                "cuenca": CUENCAS.get(code[:3], p.get("name")),
            },
        })
    cuencas = {
        "type": "FeatureCollection",
        "generated_utc": now_utc(),
        "source": "DGA/MOP «Cuencas de Chile» vía water_monitor/data/geo/santiago_basins.geojson",
        "features": feats,
    }
    write_json_if_changed(DATA / "cuencas.geojson", cuencas)

    obj = {
        "generated_utc": now_utc(),
        "title": "Amenaza hídrica por metales — cuencas Aconcagua, Maipo-Mapocho y Cachapoal",
        "sources": [
            "DGA — Catálogo Estaciones de Calidad de Aguas (ArcGIS, COD_REG 05/13/06)",
            "Registro curado Mapocho 2026 (SMA + DGA, Zenodo 10.5281/zenodo.25573961) vía water_monitor/data/history",
            "NCh 1333 (límites en cosechas/data/normativa.json)",
        ],
        "ventana_superaciones": {
            "inicio": recent.get("window_start"),
            "fin": recent.get("window_end"),
            "n_items": len(items),
        },
        "catalogo_dga": catalogo,
        "superaciones_por_estacion": sorted(
            by_station.values(), key=lambda r: -r["max_times_limit"]),
        "superaciones_por_parametro": [
            {"parametro": k, **v} for k, v in
            sorted(by_param.items(), key=lambda kv: -kv[1]["max_times"])
        ],
        "red_dga_2020_2025": red_dga,
    }
    write_json_if_changed(DATA / "estaciones_agua.json", obj)
    print(f"superaciones {len(items)} en {len(by_station)} estaciones; "
          f"red DGA {len(red_dga)} estaciones; cuencas {len(feats)} polígonos")
    print("peor estación:", max(by_station.values(), key=lambda r: r["max_times_limit"]))


if __name__ == "__main__":
    main()
