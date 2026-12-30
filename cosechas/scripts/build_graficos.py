"""Construye los endpoints de gráficos y mapas de cosechas.

Lee los JSON generados por el pipeline (cultivos, agua, normativa y cuencas) y
escribe dos archivos estáticos listos para graficar y mapear:

  - cosechas/data/graficos.json      series agregadas para Chart.js y tableros
  - cosechas/data/mapas.geojson      FeatureCollection de comunas hortícolas 2021
                                     con atributos de riesgo (para Leaflet/QGIS)

Uso:
  python cosechas/scripts/build_graficos.py
"""
from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DATA, now_utc, read_json, write_json_if_changed  # noqa: E402

CLASE_PESO = {"alto": 1.0, "medio": 0.5, "bajo": 0.15}
CLASE_LABEL = {
    "alto": "Alto (hoja / raíz / bulbo)",
    "medio": "Medio (hongos / especias)",
    "bajo": "Bajo (fruto / grano)",
}
ESPECIE_LABEL = {
    "cebolla": "Cebolla",
    "cebollin": "Cebollín",
    "zapallo": "Zapallo",
    "zapallo_it": "Zapallo italiano",
    "tomate": "Tomate",
    "tomate_chy": "Tomate cherry",
    "ajo": "Ajo",
    "choclo": "Choclo",
    "choclo_dul": "Choclo dulce",
    "lechuga": "Lechuga",
    "brocoli": "Brócoli",
    "melon": "Melón",
    "sandia": "Sandía",
    "poroto_gra": "Poroto grano",
    "poroto_ver": "Poroto verde",
    "coliflor": "Coliflor",
    "haba": "Haba",
    "repollo": "Repollo",
    "betarraga": "Betarraga",
    "zanahoria": "Zanahoria",
    "cilantro": "Cilantro",
    "espinaca": "Espinaca",
    "acelga": "Acelga",
    "arveja_ver": "Arveja verde",
    "pimiento": "Pimiento",
    "aji": "Ají",
    "berenjena": "Berenjena",
    "esparrago": "Espárrago",
    "alcachofa": "Alcachofa",
    "repollito": "Repollito",
    "puerro": "Puerro",
    "apio": "Apio",
    "rabano": "Rábano",
    "albahaca": "Albahaca",
    "perejil": "Perejil",
    "rucula": "Rúcula",
    "kale": "Kale",
    "oregano": "Orégano",
    "otras_hort": "Otras hortalizas",
    "sin_clasif": "Sin clasificar",
    "otr_pla_ar": "Otras plantas aromáticas",
    "camote": "Camote",
    "pepino_ens": "Pepino ensalada",
    "pepino_dul": "Pepino dulce",
}


def label_especie(key: str) -> str:
    return ESPECIE_LABEL.get(key, key.replace("_", " ").capitalize())


def point_in_polygon(lon: float, lat: float, ring: list[list[float]]) -> bool:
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


def cuenca_lookup(cuencas: dict):
    cuencas_nivel = [
        ft for ft in cuencas.get("features", [])
        if ft.get("properties", {}).get("level") == "cuenca"
    ]

    def find(lon, lat):
        if lon is None or lat is None:
            return None
        for ft in cuencas_nivel:
            geom = ft.get("geometry") or {}
            coords = geom.get("coordinates") or []
            if geom.get("type") == "Polygon":
                coords = [coords]
            for poly in coords:
                if poly and point_in_polygon(lon, lat, poly[0]):
                    return ft["properties"]
        return None

    return find


def main() -> None:
    cultivos = read_json(DATA / "cultivos.json")
    agua = read_json(DATA / "estaciones_agua.json")
    normativa = read_json(DATA / "normativa.json")
    cuencas = read_json(DATA / "cuencas.geojson")
    humedales = read_json(DATA / "humedales.json") or {}
    if not cultivos or not agua or not normativa or not cuencas:
        raise SystemExit(
            "Faltan insumos: ejecuta build_normativa.py, fetch_cultivos.py y fetch_agua.py"
        )

    find_cuenca = cuenca_lookup(cuencas)

    # Clase de cada especie (desde la clasificación de cultivos.json)
    clasificacion = cultivos.get("clasificacion", {})
    especie_clase = {}
    for clase, info in clasificacion.items():
        for esp in info.get("especies", []):
            especie_clase[esp] = clase

    # ---- Agregados por cuenca y GeoJSON de comunas ----
    por_cuenca = defaultdict(lambda: {
        "comunas": 0, "ha_hortalizas": 0.0, "ha_alto": 0.0,
        "ha_medio": 0.0, "ha_bajo": 0.0, "ha_riego": 0.0,
        "riesgo_ponderado_ha": 0.0,
    })
    features = []
    comunas_out = []

    for com in cultivos["comunas"]:
        cu = find_cuenca(com.get("lon"), com.get("lat"))
        cu_code = cu["code"] if cu else None
        cu_name = cu["name"] if cu else "Costeras (fuera de las 3 cuencas)"
        key = cu_code or "fuera"

        agg = por_cuenca[key]
        agg["comunas"] += 1
        agg["ha_hortalizas"] += com["ha_hortalizas"]
        agg["ha_alto"] += com["ha_alto"]
        agg["ha_medio"] += com["ha_medio"]
        agg["ha_bajo"] += com["ha_bajo"]
        agg["ha_riego"] += com.get("ha_riego") or 0
        agg["riesgo_ponderado_ha"] += com.get("riesgo_ponderado_ha") or 0

        top = com.get("top_especies") or []
        top_txt = ", ".join(
            f"{label_especie(e['especie'])} ({e['ha']:.0f} ha)" for e in top[:4]
        )
        props = {
            "comuna": com["comuna"],
            "region": com["region"],
            "codcom": com.get("codcom"),
            "cuenca": cu_name,
            "cuenca_code": cu_code,
            "lat": com.get("lat"),
            "lon": com.get("lon"),
            "ha_hortalizas": round(com["ha_hortalizas"], 2),
            "ha_alto": round(com["ha_alto"], 2),
            "ha_medio": round(com["ha_medio"], 2),
            "ha_bajo": round(com["ha_bajo"], 2),
            "share_alto": com.get("share_alto"),
            "riesgo_ponderado_ha": round(com.get("riesgo_ponderado_ha") or 0, 2),
            "ha_riego": round(com.get("ha_riego") or 0, 2),
            "especies_top": top_txt,
        }
        rings = com.get("rings") or []
        if rings:
            features.append({
                "type": "Feature",
                "id": com.get("codcom") or com["comuna"],
                "properties": props,
                "geometry": {"type": "Polygon", "coordinates": rings},
            })

        comunas_out.append({
            **props,
            "pct_alto": round((com.get("share_alto") or 0) * 100, 1),
        })

    cuencas_out = []
    for code, name in [("054", "Río Aconcagua"), ("057", "Río Maipo-Mapocho"),
                       ("060", "Río Rapel (Cachapoal)"), ("fuera", "Costeras (fuera de las 3 cuencas)")]:
        a = por_cuenca.get(code)
        if not a:
            continue
        ha = a["ha_hortalizas"] or 1
        cuencas_out.append({
            "code": code,
            "cuenca": name,
            "comunas": a["comunas"],
            "ha_hortalizas": round(a["ha_hortalizas"], 1),
            "ha_alto": round(a["ha_alto"], 1),
            "ha_medio": round(a["ha_medio"], 1),
            "ha_bajo": round(a["ha_bajo"], 1),
            "share_alto": round(a["ha_alto"] / ha, 4),
            "ha_riego": round(a["ha_riego"], 1),
            "riesgo_ponderado_ha": round(a["riesgo_ponderado_ha"], 1),
        })

    # ---- Top comunas y especies ----
    top_comunas = sorted(
        comunas_out, key=lambda c: c["riesgo_ponderado_ha"], reverse=True
    )[:20]

    especies_tot = cultivos.get("especies_totales_ha", {})
    top_especies = []
    for esp, ha in sorted(especies_tot.items(), key=lambda kv: kv[1], reverse=True)[:15]:
        clase = especie_clase.get(esp, "medio")
        top_especies.append({
            "especie": esp,
            "label": label_especie(esp),
            "clase": clase,
            "peso": CLASE_PESO.get(clase, 0.5),
            "ha": round(ha, 1),
        })

    resumen = cultivos.get("resumen", {})
    total_ha = resumen.get("ha_hortalizas") or 0
    clases_riesgo = [
        {
            "clase": k,
            "label": CLASE_LABEL[k],
            "peso": CLASE_PESO[k],
            "ha": round(resumen.get(f"ha_{k}") or 0, 1),
            "pct": round((resumen.get(f"ha_{k}") or 0) / total_ha * 100, 1) if total_ha else 0,
        }
        for k in ("alto", "medio", "bajo")
    ]

    # ---- Agua: superaciones y red DGA ----
    sup_est = [
        {
            "station": s["station"],
            "source": s.get("source"),
            "peor_parametro": s.get("peor_parametro"),
            "peor_valor": s.get("peor_valor"),
            "peor_limite": s.get("peor_limite"),
            "max_times_limit": s.get("max_times_limit"),
            "n_excedencias": s.get("n_excedencias"),
            "peor_fecha": s.get("peor_fecha"),
            "lat": s.get("lat"),
            "lon": s.get("lon"),
        }
        for s in (agua.get("superaciones_por_estacion") or [])
    ]
    sup_par = [
        {
            "parametro": p["parametro"],
            "n": p["n"],
            "max_times": p.get("max_times"),
        }
        for p in (agua.get("superaciones_por_parametro") or [])
    ]
    red_dga = sorted(
        agua.get("red_dga_2020_2025") or [],
        key=lambda s: s.get("max_ratio") or 0,
        reverse=True,
    )[:12]

    peor = sup_est[0] if sup_est else {}
    kpis = {
        "ha_hortalizas": round(total_ha, 1),
        "ha_alto": round(resumen.get("ha_alto") or 0, 1),
        "ha_medio": round(resumen.get("ha_medio") or 0, 1),
        "ha_bajo": round(resumen.get("ha_bajo") or 0, 1),
        "pct_alto": round((resumen.get("ha_alto") or 0) / total_ha * 100, 1) if total_ha else 0,
        "comunas": resumen.get("comunas") or len(cultivos["comunas"]),
        "ha_riego": round(resumen.get("ha_riego") or 0, 1),
        "estaciones_dga": len(agua.get("catalogo_dga") or []),
        "n_superaciones": (agua.get("ventana_superaciones") or {}).get("n_items"),
        "n_estaciones_evento": len(sup_est),
        "max_times_limit": peor.get("max_times_limit"),
        "peor_parametro": peor.get("peor_parametro"),
        "peor_estacion": peor.get("station"),
    }

    graficos = {
        "generated_utc": now_utc(),
        "title": "Gráficos y mapas de Cosechas + Humedales (Valle Central de Chile)",
        "fuentes": [
            "CIREN/ODEPA Censo Agropecuario 2021 (cultivos de hortalizas y superficie bajo riego)",
            "DGA/MOP estaciones de calidad de aguas y cuencas",
            "MMA/SIMBIO Inventario Nacional de Humedales y Humedales Urbanos Declarados",
            "Registro curado SMA 2026 / DGA 2020–2025 (Zenodo 10.5281/zenodo.25573961, CC-BY-4.0)",
            "BCN Ley Chile idNorma=71271 (DS 977/96 Art. 160) y NCh 1333",
        ],
        "notas": [
            "El catastro hortícola 2021 es por comuna, no por predios.",
            "Clasificación de riesgo: alto = hoja/raíz/bulbo, medio = hongos/especias, bajo = fruto/grano.",
            "Riesgo ponderado por comuna = Σ(ha × peso de clase).",
            "19 comunas costeras quedan fuera de las cuencas 054/057/060 y se agrupan aparte.",
            "Humedales: superficie (HECTAREAS) del Inventario Nacional de Humedales MMA, filtrada por centroide en las cuencas 054/057/060; no hay campo de longitud en la capa.",
        ],
        "kpis": kpis,
        "ventana_superaciones": agua.get("ventana_superaciones"),
        "clases_riesgo": clases_riesgo,
        "por_cuenca": cuencas_out,
        "top_comunas": [
            {
                "comuna": c["comuna"],
                "region": c["region"],
                "cuenca": c["cuenca"],
                "ha_hortalizas": c["ha_hortalizas"],
                "ha_alto": c["ha_alto"],
                "share_alto": c["share_alto"],
                "pct_alto": c["pct_alto"],
                "riesgo_ponderado_ha": c["riesgo_ponderado_ha"],
                "ha_riego": c["ha_riego"],
                "lat": c["lat"],
                "lon": c["lon"],
            }
            for c in top_comunas
        ],
        "top_especies": top_especies,
        "superaciones_por_estacion": sup_est,
        "superaciones_por_parametro": sup_par,
        "red_dga_2020_2025": red_dga,
        "normativa": {
            "agua_riego": normativa.get("agua_riego"),
            "alimentos_chile": normativa.get("alimentos_chile"),
            "referencia_internacional": normativa.get("referencia_internacional"),
        },
        "humedales": {
            "title": humedales.get("title"),
            "source": humedales.get("source"),
            "units": humedales.get("units"),
            "notes": humedales.get("notes"),
            "total": humedales.get("total"),
            "by_type": humedales.get("by_type"),
            "by_basin": humedales.get("by_basin"),
            "urbanos_declarados": humedales.get("urbanos_declarados"),
        } if humedales else None,
    }

    mapas = {
        "type": "FeatureCollection",
        "name": "comunas_hortalizas_2021",
        "generated_utc": graficos["generated_utc"],
        "source": cultivos.get("source"),
        "properties": {
            "descripcion": "Comunas hortícolas 2021 (CIREN/ODEPA) con superficie por clase de riesgo y cuenca.",
            "unidades": "hectáreas",
            "simplificacion": "geometría simplificada desde CIREN (maxAllowableOffset≈0.002°)",
        },
        "features": features,
    }

    write_json_if_changed(DATA / "graficos.json", graficos)
    write_json_if_changed(DATA / "mapas.geojson", mapas)
    print(
        f"graficos.json: {len(graficos['top_comunas'])} comunas top · "
        f"{len(graficos['top_especies'])} especies · {len(sup_est)} estaciones\n"
        f"mapas.geojson: {len(features)} comunas"
    )


if __name__ == "__main__":
    main()
