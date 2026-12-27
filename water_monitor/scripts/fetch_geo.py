#!/usr/bin/env python3
"""Genera capas geográficas estáticas por ciudad para el monitor de agua.

Fuentes:
* DGA / MOP — "Cuencas de Chile" (ArcGIS FeatureServer público):
  cuencas, subcuencas y subsubcuencas (polígonos simplificados).
* OpenStreetMap vía Overpass API — ríos principales (waterway=river),
  simplificados con Douglas-Peucker (© colaboradores de OpenStreetMap, ODbL).

Salida (una por ciudad de data/cities.json):
* data/geo/<ciudad>_basins.geojson
* data/geo/<ciudad>_rivers.geojson

El script es tolerante a fallos: si falla una fuente, conserva el archivo
anterior si existía y continúa con las demás ciudades.
"""
from __future__ import annotations

import argparse
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
GEO_DIR = DATA / "geo"
CITIES_PATH = DATA / "cities.json"

CUENCAS_URL = (
    "https://services.arcgis.com/r7t1P5pnkoOLRdhr/arcgis/rest/services/"
    "Cuencas/FeatureServer"
)
OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]
USER_AGENT = (
    "openwaq-monitor/1.0 (static dashboard; "
    "https://github.com/sergiolucero/monitores)"
)
BASIN_LAYERS = [
    (0, "COD_CUEN,NOM_CUEN,Area_km2"),
    (1, "COD_CUEN,COD_SUBC,NOM_SUBC"),
    (2, "COD_CUEN,COD_SUBC,COD_SSUBC,NOM_SSUBC"),
]


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")),
                    encoding="utf-8")


def fetch_basins(city_id: str, bbox: list[float]) -> dict:
    s, w, n, e = [float(v) for v in bbox]
    envelope = json.dumps({
        "xmin": w, "ymin": s, "xmax": e, "ymax": n,
        "spatialReference": {"wkid": 4326},
    })
    features = []
    for layer_id, fields in BASIN_LAYERS:
        params = {
            "where": "1=1",
            "outFields": fields,
            "returnGeometry": "true",
            "outSR": "4326",
            "inSR": "4326",
            "f": "geojson",
            "geometryPrecision": "4",
            "maxAllowableOffset": "0.008",
            "geometryType": "esriGeometryEnvelope",
            "spatialRel": "esriSpatialRelIntersects",
            "geometry": envelope,
        }
        r = requests.get(f"{CUENCAS_URL}/{layer_id}/query", params=params,
                         headers={"User-Agent": USER_AGENT}, timeout=90)
        r.raise_for_status()
        payload = r.json()
        for feat in payload.get("features", []):
            p = feat.get("properties") or {}
            geom = feat.get("geometry")
            if not geom:
                continue
            if layer_id == 0:
                props = {
                    "level": "cuenca",
                    "code": str(p.get("COD_CUEN") or ""),
                    "name": p.get("NOM_CUEN") or "",
                    "area_km2": p.get("Area_km2"),
                }
            elif layer_id == 1:
                props = {
                    "level": "subcuenca",
                    "code": str(p.get("COD_SUBC") or ""),
                    "parent": str(p.get("COD_CUEN") or ""),
                    "name": p.get("NOM_SUBC") or "",
                }
            else:
                props = {
                    "level": "subsubcuenca",
                    "code": str(p.get("COD_SSUBC") or ""),
                    "parent": str(p.get("COD_SUBC") or ""),
                    "cuenca": str(p.get("COD_CUEN") or ""),
                    "name": p.get("NOM_SSUBC") or "",
                }
            features.append({
                "type": "Feature",
                "properties": props,
                "geometry": geom,
            })
    return {
        "type": "FeatureCollection",
        "meta": {
            "city": city_id,
            "generated_utc": now_utc(),
            "source": "DGA / MOP — Cuencas de Chile (ArcGIS FeatureServer público)",
            "source_url": CUENCAS_URL,
            "note": "Polígonos simplificados (maxAllowableOffset 0,008°). "
                    "Niveles: cuenca, subcuenca y subsubcuenca (DGA).",
            "levels": {"cuenca": 0, "subcuenca": 0, "subsubcuenca": 0},
        },
        "features": features,
    }


def _point_line_dist(p, a, b) -> float:
    if a == b:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    x0, y0 = p
    x1, y1 = a
    x2, y2 = b
    dx, dy = x2 - x1, y2 - y1
    t = ((x0 - x1) * dx + (y0 - y1) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    return math.hypot(x0 - (x1 + t * dx), y0 - (y1 + t * dy))


def simplify(points: list[list[float]], tol: float) -> list[list[float]]:
    """Douglas-Peucker iterativo sobre coordenadas [lon, lat]."""
    if len(points) <= 2:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        first, last = stack.pop()
        max_d, idx = 0.0, None
        for i in range(first + 1, last):
            d = _point_line_dist(points[i], points[first], points[last])
            if d > max_d:
                max_d, idx = d, i
        if idx is not None and max_d > tol:
            keep[idx] = True
            stack.append((first, idx))
            stack.append((idx, last))
    return [p for p, k in zip(points, keep) if k]


def overpass_post(query: str, timeout: int = 100) -> dict:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    }
    last_err = None
    for endpoint in OVERPASS_ENDPOINTS:
        try:
            r = requests.post(endpoint, data={"data": query}, headers=headers,
                              timeout=timeout)
            if r.status_code == 200:
                return r.json()
            last_err = f"{endpoint} HTTP {r.status_code}"
        except Exception as exc:  # noqa: BLE001
            last_err = f"{endpoint} {exc}"
        time.sleep(2)
    raise RuntimeError(f"Overpass falló: {last_err}")


def fetch_rivers(city_id: str, bbox: list[float]) -> dict:
    s, w, n, e = [float(v) for v in bbox]
    query = (
        "[out:json][timeout:90];"
        f'way["waterway"="river"]({s},{w},{n},{e});'
        "out geom;"
    )
    payload = overpass_post(query)
    features = []
    for el in payload.get("elements", []):
        geom = el.get("geometry") or []
        coords = [[round(float(pt["lon"]), 5), round(float(pt["lat"]), 5)]
                  for pt in geom if pt.get("lon") is not None and pt.get("lat") is not None]
        if len(coords) < 2:
            continue
        # Tolerancia según el ancho del recuadro: más detalle en ciudades
        # compactas (Santiago) y más simplificación en recuadros grandes.
        span = e - w
        tol = 0.0010 if span < 2.0 else 0.0015 if span < 3.0 else 0.0022
        coords = simplify(coords, tol)
        if len(coords) < 2:
            continue
        tags = el.get("tags") or {}
        features.append({
            "type": "Feature",
            "properties": {
                "waterway": tags.get("waterway", "river"),
                "name": tags.get("name") or "",
            },
            "geometry": {"type": "LineString", "coordinates": coords},
        })
    return {
        "type": "FeatureCollection",
        "meta": {
            "city": city_id,
            "generated_utc": now_utc(),
            "source": "OpenStreetMap vía Overpass API — ríos principales "
                      "(waterway=river), simplificados",
            "attribution": "© colaboradores de OpenStreetMap (ODbL)",
            "source_url": "https://www.openstreetmap.org/copyright",
            "feature_count": len(features),
        },
        "features": features,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Descarga cuencas y ríos por ciudad")
    parser.add_argument("--cities", default="", help="ids separados por coma (por defecto todas)")
    parser.add_argument("--skip-basins", action="store_true")
    parser.add_argument("--skip-rivers", action="store_true")
    args = parser.parse_args()

    cities = json.loads(CITIES_PATH.read_text(encoding="utf-8")).get("cities", [])
    wanted = {c.strip() for c in args.cities.split(",") if c.strip()}
    GEO_DIR.mkdir(parents=True, exist_ok=True)
    for city in cities:
        cid = city.get("id")
        bbox = city.get("bbox")
        if not cid or not bbox or (wanted and cid not in wanted):
            continue
        if not args.skip_basins:
            path = GEO_DIR / f"{cid}_basins.geojson"
            try:
                data = fetch_basins(cid, bbox)
                counts = {}
                for f in data["features"]:
                    lv = f["properties"]["level"]
                    counts[lv] = counts.get(lv, 0) + 1
                data["meta"]["levels"] = counts
                write_json(path, data)
                print(f"[geo] {cid}: cuencas -> {counts}, {path.stat().st_size} bytes")
            except Exception as exc:  # noqa: BLE001
                print(f"[geo] {cid}: ERROR cuencas: {exc} (se conserva {path.name})")
        if not args.skip_rivers:
            path = GEO_DIR / f"{cid}_rivers.geojson"
            try:
                data = fetch_rivers(cid, bbox)
                write_json(path, data)
                print(f"[geo] {cid}: ríos -> {len(data['features'])}, {path.stat().st_size} bytes")
            except Exception as exc:  # noqa: BLE001
                print(f"[geo] {cid}: ERROR ríos: {exc} (se conserva {path.name})")
        time.sleep(1.5)


if __name__ == "__main__":
    main()
