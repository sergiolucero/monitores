"""Descarga el Inventario Nacional de Humedales (MMA, capa SIMBIO_HUMEDALES)
para las cuencas Aconcagua (054), Maipo-Mapocho (057) y Rapel/Cachapoal (060),
filtra por cuenca, simplifica la geometría y calcula estadísticas de superficie.

Fuente:
  https://arcgis.mma.gob.cl/server/rest/services/SIMBIO/SIMBIO_HUMEDALES/MapServer
  - capa 0: Inventario Nacional de Humedales (polígonos, campo HECTAREAS)
  - capa 1: Humedales Urbanos Declarados (polígonos, campo HECTAREAS)

Escribe:
  data/humedales.json             estadísticas agregadas por cuenca y tipo
  data/humedales_<codigo>.geojson polígonos simplificados por cuenca (carga opcional)
  data/humedales_urbanos.geojson  humedales urbanos declarados en las 3 cuencas
"""
from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import CUENCAS, DATA, http_get, now_utc, read_json, write_json_if_changed  # noqa: E402

HUMEDALES_BASE = (
    "https://arcgis.mma.gob.cl/server/rest/services/SIMBIO/SIMBIO_HUMEDALES/MapServer"
)
LAYER_INH = 0
LAYER_URBANOS = 1
SIMPLIFY_DEG = 0.001          # ~100 m: suficiente para vista regional y mantiene liviano el GeoJSON
PREC = 5

TIPOS_ORDEN_1 = {
    10: "Artificiales",
    20: "Continentales",
    30: "Marinos y Costeros",
    999: "Sin clasificar",
}
TIPOS_COLOR = {
    "Artificiales": "#0891b2",
    "Continentales": "#0d9488",
    "Marinos y Costeros": "#38bdf8",
    "Sin clasificar": "#94a3b8",
}
FIELDS_INH = (
    "OBJECTID,COD_HUMEDA,NOM_HUMDET,NOM_HUMMASTER,ORDEN_1,HECTAREAS,HLIMITEURBANO"
)
FIELDS_URB = (
    "OBJECTID,COD_HUM_M,NOMBRE,COMUNA,PROVINCIA,REGION,HECTAREAS,"
    "PROCESO,RESOLUCION,URL_RES_BCN"
)
SIN_NOMBRE = {"sin información", "sin informacion", "sin nombre", "", " "}


def point_in_ring(lon: float, lat: float, ring: list[list[float]]) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if ((yi > lat) != (yj > lat)) and (
            lon < (xj - xi) * (lat - yi) / (yj - yi + 1e-12) + xi
        ):
            inside = not inside
        j = i
    return inside


def polygon_rings(geom: dict) -> list[list[list[list[float]]]]:
    if not geom:
        return []
    if geom.get("type") == "Polygon":
        return [geom.get("coordinates") or []]
    if geom.get("type") == "MultiPolygon":
        return geom.get("coordinates") or []
    return []


def ring_area(ring: list[list[float]]) -> float:
    area = 0.0
    for i in range(len(ring) - 1):
        area += ring[i][0] * ring[i + 1][1] - ring[i + 1][0] * ring[i][1]
    return abs(area) / 2


def ring_centroid(ring: list[list[float]]) -> tuple[float, float]:
    if not ring:
        return 0.0, 0.0
    a = cx = cy = 0.0
    for i in range(len(ring) - 1):
        x0, y0 = ring[i][0], ring[i][1]
        x1, y1 = ring[i + 1][0], ring[i + 1][1]
        cr = x0 * y1 - x1 * y0
        a += cr
        cx += (x0 + x1) * cr
        cy += (y0 + y1) * cr
    if abs(a) < 1e-12:
        return (sum(p[0] for p in ring) / len(ring),
                sum(p[1] for p in ring) / len(ring))
    return cx / (3 * a), cy / (3 * a)


def geom_centroid(geom: dict) -> tuple[float, float]:
    polys = polygon_rings(geom)
    if not polys:
        return 0.0, 0.0
    rings = [p[0] for p in polys if p and p[0]]
    if not rings:
        return 0.0, 0.0
    ring = max(rings, key=ring_area)
    return ring_centroid(ring)


def load_basins() -> list[dict]:
    cuencas = read_json(DATA / "cuencas.geojson")
    if not cuencas:
        raise SystemExit("Falta data/cuencas.geojson: ejecuta fetch_agua.py primero")
    basins = []
    for ft in cuencas.get("features", []):
        props = ft.get("properties") or {}
        if props.get("level") != "cuenca":
            continue
        code = str(props.get("code") or "")
        if code not in CUENCAS:
            continue
        rings = []
        for poly in polygon_rings(ft.get("geometry") or {}):
            if poly and poly[0]:
                rings.append(poly[0])
        lons = [p[0] for r in rings for p in r]
        lats = [p[1] for r in rings for p in r]
        basins.append({
            "code": code,
            "name": CUENCAS[code],
            "area_km2": props.get("area_km2") or 0,
            "rings": rings,
            "bbox": (min(lons), min(lats), max(lons), max(lats)) if lons else None,
        })
    order = ["054", "057", "060"]
    basins.sort(key=lambda b: order.index(b["code"]) if b["code"] in order else 99)
    if not basins:
        raise SystemExit("No se encontraron cuencas 054/057/060 en cuencas.geojson")
    return basins


def basin_for_geom(geom: dict, basins: list[dict]) -> str | None:
    """Asigna el polígono a la cuenca que contiene su centroide (o la mayoría de sus vértices)."""
    polys = polygon_rings(geom)
    if not polys:
        return None
    rings = [p[0] for p in polys if p and p[0]]
    if not rings:
        return None
    lon, lat = geom_centroid(geom)
    for b in basins:
        if any(point_in_ring(lon, lat, r) for r in b["rings"]):
            return b["code"]
    # Fallback para polígonos cóncavos/costeiros: muestrea vértices del anillo principal
    ring = max(rings, key=ring_area)
    step = max(1, len(ring) // 24)
    hits: dict[str, int] = defaultdict(int)
    for p in ring[::step]:
        for b in basins:
            if any(point_in_ring(p[0], p[1], r) for r in b["rings"]):
                hits[b["code"]] += 1
    return max(hits, key=hits.get) if hits else None


def round_coords(geom: dict) -> dict:
    def rc_ring(ring):
        return [[round(p[0], PREC), round(p[1], PREC)] for p in ring if len(p) >= 2]

    if geom.get("type") == "Polygon":
        return {"type": "Polygon",
                "coordinates": [rc_ring(r) for r in geom.get("coordinates") or []]}
    if geom.get("type") == "MultiPolygon":
        return {
            "type": "MultiPolygon",
            "coordinates": [
                [rc_ring(r) for r in poly] for poly in geom.get("coordinates") or []
            ],
        }
    return geom


def query_geojson(layer_id: int, bbox: tuple[float, float, float, float],
                  fields: str) -> list[dict]:
    """Paginación ArcGIS REST -> features GeoJSON (WGS84, simplificado)."""
    url = f"{HUMEDALES_BASE}/{layer_id}/query"
    features: list[dict] = []
    offset = 0
    page = 2000
    while True:
        params = {
            "where": "1=1",
            "geometry": ",".join(f"{v:.6f}" for v in bbox),
            "geometryType": "esriGeometryEnvelope",
            "spatialRel": "esriSpatialRelIntersects",
            "inSR": "4326",
            "outFields": fields,
            "returnGeometry": "true",
            "outSR": "4326",
            "geometryPrecision": PREC,
            "maxAllowableOffset": SIMPLIFY_DEG,
            "f": "geojson",
            "resultOffset": offset,
            "resultRecordCount": page,
        }
        payload = http_get(url, params=params, timeout=240, retries=3).json()
        if "error" in payload:
            raise RuntimeError(f"ArcGIS Humedales error: {payload['error']}")
        batch = payload.get("features") or []
        features.extend(batch)
        print(f"  capa {layer_id}: offset {offset} -> {len(batch)} features")
        if not batch or not payload.get("exceededTransferLimit"):
            break
        offset += len(batch)
        if offset > 60000:  # salvaguarda
            break
    return features


def clean_name(value) -> str:
    return " ".join(str(value or "").split()).strip()


def main() -> None:
    basins = load_basins()
    order = [b["code"] for b in basins]
    basin_lookup = {b["code"]: b for b in basins}

    xmin = min(b["bbox"][0] for b in basins)
    ymin = min(b["bbox"][1] for b in basins)
    xmax = max(b["bbox"][2] for b in basins)
    ymax = max(b["bbox"][3] for b in basins)
    bbox = (xmin - 0.02, ymin - 0.02, xmax + 0.02, ymax + 0.02)

    # 1) Inventario Nacional de Humedales -------------------------------------
    print("Descargando Inventario Nacional de Humedales (MMA)…")
    raw = query_geojson(LAYER_INH, bbox, FIELDS_INH)
    print(f"  recibidos {len(raw)} polígonos en el bbox de las 3 cuencas")

    feats_by_basin: dict[str, list[dict]] = {c: [] for c in order}
    stats = {
        c: {
            "n": 0, "area_ha": 0.0, "urban_area_ha": 0.0,
            "named_area_ha": 0.0, "sin_info_n": 0, "sin_info_area_ha": 0.0,
            "types": defaultdict(lambda: {"n": 0, "area_ha": 0.0}),
            "sistemas": defaultdict(lambda: {"n": 0, "area_ha": 0.0, "tipo": ""}),
        }
        for c in order
    }

    for f in raw:
        p = f.get("properties") or {}
        geom = f.get("geometry")
        if not geom:
            continue
        code = basin_for_geom(geom, basins)
        if not code:
            continue
        st = stats[code]
        nombre = clean_name(p.get("NOM_HUMDET")) or clean_name(p.get("NOM_HUMMASTER")) or "Sin nombre"
        sistema = clean_name(p.get("NOM_HUMMASTER")) or nombre
        codigo = clean_name(p.get("COD_HUMEDA"))
        tipo = TIPOS_ORDEN_1.get(p.get("ORDEN_1"), "Sin clasificar")
        try:
            area = float(p.get("HECTAREAS") or 0)
        except (TypeError, ValueError):
            area = 0.0
        try:
            urb = float(p.get("HLIMITEURBANO") or 0)
        except (TypeError, ValueError):
            urb = 0.0
        if area < 0:
            area = 0.0
        if urb < 0:
            urb = 0.0

        st["n"] += 1
        st["area_ha"] += area
        st["urban_area_ha"] += urb
        st["types"][tipo]["n"] += 1
        st["types"][tipo]["area_ha"] += area
        st["sistemas"][sistema]["n"] += 1
        st["sistemas"][sistema]["area_ha"] += area
        if not st["sistemas"][sistema]["tipo"]:
            st["sistemas"][sistema]["tipo"] = tipo
        if sistema.lower() in SIN_NOMBRE:
            st["sin_info_n"] += 1
            st["sin_info_area_ha"] += area
        else:
            st["named_area_ha"] += area

        props = {
            "n": nombre,
            "cod": codigo,
            "t": tipo,
            "ha": round(area, 2),
        }
        if sistema.lower() not in SIN_NOMBRE and sistema != nombre:
            props["s"] = sistema
        if urb > 0:
            props["u"] = round(urb, 2)
        feats_by_basin[code].append({
            "type": "Feature",
            "properties": props,
            "geometry": round_coords(geom),
        })

    # 2) Humedales urbanos declarados (MMA) -----------------------------------
    print("Descargando Humedales Urbanos Declarados (MMA)…")
    urban_raw = query_geojson(LAYER_URBANOS, bbox, FIELDS_URB)
    urban_by_basin: dict[str, list[dict]] = {c: [] for c in order}
    urban_stats = {c: {"n": 0, "area_ha": 0.0} for c in order}
    for f in urban_raw:
        p = f.get("properties") or {}
        geom = f.get("geometry")
        if not geom:
            continue
        code = basin_for_geom(geom, basins)
        if not code:
            continue
        try:
            area = float(p.get("HECTAREAS") or 0)
        except (TypeError, ValueError):
            area = 0.0
        urban_stats[code]["n"] += 1
        urban_stats[code]["area_ha"] += area
        props = {
            "n": clean_name(p.get("NOMBRE")) or "Sin nombre",
            "cod": clean_name(p.get("COD_HUM_M")),
            "com": clean_name(p.get("COMUNA")),
            "reg": clean_name(p.get("REGION")),
            "ha": round(area, 2),
            "res": clean_name(p.get("RESOLUCION")),
            "b": code,
        }
        if clean_name(p.get("URL_RES_BCN")):
            props["url"] = clean_name(p.get("URL_RES_BCN"))
        urban_by_basin[code].append({
            "type": "Feature",
            "properties": props,
            "geometry": round_coords(geom),
        })
    print(f"  urbanos declarados dentro de las 3 cuencas: "
          f"{sum(v['n'] for v in urban_stats.values())}")

    # 3) Agregados y archivos -------------------------------------------------
    by_basin = []
    total_n = total_area = total_urban_area = 0.0
    total_named_area = total_sin_info_area = 0.0
    total_sin_info_n = 0
    total_types = defaultdict(lambda: {"n": 0, "area_ha": 0.0})
    for code in order:
        st = stats[code]
        b = basin_lookup[code]
        area_ha = round(st["area_ha"], 1)
        types = []
        for tipo, info in sorted(
            st["types"].items(),
            key=lambda kv: kv[1]["area_ha"], reverse=True,
        ):
            types.append({
                "tipo": tipo,
                "color": TIPOS_COLOR.get(tipo, "#94a3b8"),
                "n": info["n"],
                "area_ha": round(info["area_ha"], 1),
                "pct": round(info["area_ha"] / st["area_ha"] * 100, 1) if st["area_ha"] else 0,
            })
            total_types[tipo]["n"] += info["n"]
            total_types[tipo]["area_ha"] += info["area_ha"]
        top = sorted(
            (
                (nombre, info) for nombre, info in st["sistemas"].items()
                if nombre.lower() not in SIN_NOMBRE
            ),
            key=lambda kv: kv[1]["area_ha"], reverse=True,
        )[:12]
        by_basin.append({
            "code": code,
            "cuenca": b["name"],
            "basin_area_km2": round(float(b["area_km2"] or 0), 1),
            "n": st["n"],
            "area_ha": area_ha,
            "area_km2": round(st["area_ha"] / 100, 1),
            "area_pct_basin": round(st["area_ha"] / (b["area_km2"] * 100) * 100, 2)
            if b["area_km2"] else 0,
            "urban_area_ha": round(st["urban_area_ha"], 1),
            "named_area_ha": round(st["named_area_ha"], 1),
            "sin_info_n": st["sin_info_n"],
            "sin_info_area_ha": round(st["sin_info_area_ha"], 1),
            "types": types,
            "top": [
                {
                    "nombre": nombre,
                    "n": info["n"],
                    "area_ha": round(info["area_ha"], 1),
                    "tipo": info["tipo"],
                }
                for nombre, info in top
            ],
            "urbanos_declarados": {
                "n": urban_stats[code]["n"],
                "area_ha": round(urban_stats[code]["area_ha"], 1),
            },
        })
        total_n += st["n"]
        total_area += st["area_ha"]
        total_urban_area += st["urban_area_ha"]
        total_named_area += st["named_area_ha"]
        total_sin_info_area += st["sin_info_area_ha"]
        total_sin_info_n += st["sin_info_n"]

    total_types_out = []
    for tipo, info in sorted(total_types.items(), key=lambda kv: kv[1]["area_ha"], reverse=True):
        total_types_out.append({
            "tipo": tipo,
            "color": TIPOS_COLOR.get(tipo, "#94a3b8"),
            "n": info["n"],
            "area_ha": round(info["area_ha"], 1),
            "pct": round(info["area_ha"] / total_area * 100, 1) if total_area else 0,
        })

    urban_top = []
    for code in order:
        for f in urban_by_basin[code]:
            p = f["properties"]
            urban_top.append({
                "nombre": p["n"],
                "codigo": p["cod"],
                "cuenca": basin_lookup[code]["name"],
                "cuenca_code": code,
                "comuna": p.get("com"),
                "ha": p.get("ha"),
                "resolucion": p.get("res"),
            })
    urban_top.sort(key=lambda x: x.get("ha") or 0, reverse=True)

    humedales_doc = {
        "generated_utc": now_utc(),
        "title": "Humedales · Inventario Nacional de Humedales (MMA) en Aconcagua, Maipo-Mapocho y Cachapoal",
        "source": {
            "institucion": "Ministerio del Medio Ambiente (MMA) — SIMBIO",
            "servicio": f"{HUMEDALES_BASE}/0",
            "capa": "Inventario Nacional de Humedales",
            "capa_urbanos": f"{HUMEDALES_BASE}/1",
            "url_visor": "https://arcgis.mma.gob.cl/portal/apps/webappviewer/index.html?id=6a79f6b535154991895f2bb2204b83bb",
            "url_web": "https://ecosistemasacuaticos.mma.gob.cl/",
        },
        "units": {"area": "hectáreas (ha)", "longitud": "no disponible en la capa"},
        "notes": [
            "Estadística de superficie (área) a partir del campo HECTAREAS del inventario oficial; la capa es de polígonos y no trae un campo de longitud.",
            "Los polígonos se filtraron por centroide dentro de las cuencas DGA 054, 057 y 060; algunos sistemas pueden cruzar límites de cuenca.",
            "La capa incluye ríos, cuerpos de agua, sistemas antropizados y polígonos sin nombre o 'Sin Información'; se informa su magnitud por separado.",
            "Geometría simplificada (~100 m) para publicación web estática; los archivos por cuenca se cargan de forma opcional en el mapa.",
        ],
        "total": {
            "n": int(total_n),
            "area_ha": round(total_area, 1),
            "area_km2": round(total_area / 100, 1),
            "urban_area_ha": round(total_urban_area, 1),
            "named_area_ha": round(total_named_area, 1),
            "sin_info_n": int(total_sin_info_n),
            "sin_info_area_ha": round(total_sin_info_area, 1),
        },
        "by_type": total_types_out,
        "by_basin": by_basin,
        "urbanos_declarados": {
            "n": sum(v["n"] for v in urban_stats.values()),
            "area_ha": round(sum(v["area_ha"] for v in urban_stats.values()), 1),
            "by_basin": [
                {
                    "code": code,
                    "cuenca": basin_lookup[code]["name"],
                    "n": urban_stats[code]["n"],
                    "area_ha": round(urban_stats[code]["area_ha"], 1),
                }
                for code in order
            ],
            "top": urban_top[:24],
        },
    }
    write_json_if_changed(DATA / "humedales.json", humedales_doc)

    for code in order:
        b = basin_lookup[code]
        fc = {
            "type": "FeatureCollection",
            "name": f"humedales_{code}",
            "generated_utc": humedales_doc["generated_utc"],
            "source": "MMA — Inventario Nacional de Humedales (SIMBIO_HUMEDALES)",
            "basin": {"code": code, "name": b["name"]},
            "simplification_deg": SIMPLIFY_DEG,
            "features": feats_by_basin[code],
        }
        write_json_if_changed(DATA / f"humedales_{code}.geojson", fc)
        print(f"  {code} {b['name']}: {len(feats_by_basin[code])} polígonos · "
              f"{round(stats[code]['area_ha'], 1)} ha")

    urban_fc = {
        "type": "FeatureCollection",
        "name": "humedales_urbanos",
        "generated_utc": humedales_doc["generated_utc"],
        "source": "MMA — Humedales Urbanos Declarados (SIMBIO_HUMEDALES capa 1)",
        "simplification_deg": SIMPLIFY_DEG,
        "features": [f for code in order for f in urban_by_basin[code]],
    }
    write_json_if_changed(DATA / "humedales_urbanos.geojson", urban_fc)
    print(
        f"humedales.json: {int(total_n)} polígonos · {round(total_area, 1)} ha "
        f"· {sum(v['n'] for v in urban_stats.values())} urbanos declarados"
    )


if __name__ == "__main__":
    main()
