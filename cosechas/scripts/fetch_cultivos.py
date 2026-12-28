"""Extrae el Catastro Hortícola (Censo Agropecuario 2021, CIREN/ODEPA) para el
Valle Central (Valparaíso, Metropolitana, O'Higgins), clasifica especies por
riesgo de acumulación de metales y escribe data/cultivos.json.

Fuente:
  https://esri.ciren.cl/server/rest/services/IDEMINAGRI/CENSO_AGROPECUARIO/MapServer
  capa 23 = CULTIVOS DE HORTALIZAS - 2021 (ha por comuna y especie)
  capa 6  = SUPERFICIE BAJO RIEGO - 2021 (ha regadas por comuna)
"""
from __future__ import annotations

import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (CIREN_AGRO, DATA, REGION_SHORT, REGIONES, arcgis_page,  # noqa: E402
                    http_get, now_utc, ring_centroid, write_json_if_changed)

HORT_LAYER = 23
RIEGO_LAYER = 6

# Clasificación por morfología de la parte cosechada (Fase 3 del plan)
ALTO = {
    # hoja, raíz, bulbo, tallo y hierbas de hoja
    "acelga", "achicoria", "ajo", "ajo_chilot", "albahaca", "apio", "berro",
    "betarraga", "brocoli", "bunching", "camote", "cebolla", "cebollin",
    "chalota", "cilantro", "coliflor", "ciboultte", "endibia", "espinaca",
    "huerta_cas", "kale", "kohlrabi", "lechuga", "oregano", "pak_choi",
    "perejil", "puerro", "rabano", "repollito", "repollo", "rucula",
    "ruibardo", "zanahoria", "menta", "romero", "salvia", "tomillo",
    "cedron", "eneldo", "toronjil", "ruda", "manzanilla",
}
BAJO = {
    # fruto, vaina, grano, inflorescencia
    "aji", "alcachofa", "alcayota", "arveja_ver", "berenjena", "caigua",
    "choclo", "choclo_dul", "esparrago", "haba", "locoto", "lufa", "melon",
    "pepino_dul", "pepino_ens", "pimiento", "poroto_gra", "poroto_ver",
    "sandia", "tomate", "tomate_chy", "zapallo", "zapallo_it",
}
MEDIO = {
    # hongos, especias, flores y sin clasificación
    "alcaparra", "otras_hort", "champig", "ostra", "portobello", "shiitake",
    "trufa_negr", "otr_hongos", "anis", "azafran", "comino", "hiperico",
    "lavanda", "otr_pla_ar", "sin_clasif",
}
PESO = {"alto": 1.0, "medio": 0.5, "bajo": 0.15}
META_FIELDS = {"objectid", "codcom", "nom_reg", "nom_pro", "nom_com", "tot_hortal", "shape"}


def norm(text: str) -> str:
    s = unicodedata.normalize("NFKD", str(text or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(s.lower().split())


def main() -> None:
    region_list = "','".join(r.replace("'", "''") for r in REGIONES)
    where = f"nom_reg IN ('{region_list}')"

    feats = arcgis_page(
        f"{CIREN_AGRO}/{HORT_LAYER}/query",
        {
            "where": where,
            "outFields": "*",
            "returnGeometry": "true",
            "outSR": 4326,
            "geometryPrecision": 4,
            "maxAllowableOffset": 0.002,
        },
        page=500,
    )
    print(f"hortalizas 2021: {len(feats)} comunas en el Valle Central")

    # Superficie bajo riego (sin geometría; se une por comuna + región)
    riego_rows = arcgis_page(
        f"{CIREN_AGRO}/{RIEGO_LAYER}/query",
        {"where": where, "outFields": "nom_reg,nom_com,tot_riego,tot_micror,tot_aspers,tot_tradic",
         "returnGeometry": "false"},
        page=500,
    )
    riego = {}
    for f in riego_rows:
        a = f["attributes"]
        key = (norm(a.get("nom_reg", "")), norm(a.get("nom_com", "")))
        riego[key] = {
            "ha_riego": round(float(a.get("tot_riego") or 0), 1),
            "ha_riego_goteo_micro": round(float(a.get("tot_micror") or 0), 1),
            "ha_riego_aspersion": round(float(a.get("tot_aspers") or 0), 1),
            "ha_riego_tradicional": round(float(a.get("tot_tradic") or 0), 1),
        }

    comunas = []
    especies_totales: dict[str, float] = {}
    especies_clase = {}
    for f in feats:
        a = f["attributes"]
        reg = a.get("nom_reg", "")
        com = a.get("nom_com", "")
        lat, lon = ring_centroid(f.get("geometry", {}).get("rings", []))
        species = {}
        for k, v in a.items():
            if k in META_FIELDS or k.lower() in META_FIELDS:
                continue
            try:
                ha = float(v or 0)
            except (TypeError, ValueError):
                continue
            if ha > 0:
                species[k] = round(ha, 2)
                especies_totales[k] = round(especies_totales.get(k, 0) + ha, 2)
                if k in ALTO:
                    especies_clase[k] = "alto"
                elif k in BAJO:
                    especies_clase[k] = "bajo"
                elif k in MEDIO:
                    especies_clase[k] = "medio"
                else:
                    especies_clase[k] = "medio"
        def sum_class(cls: str) -> float:
            return round(sum(ha for k, ha in species.items() if especies_clase.get(k) == cls), 2)

        ha_alto, ha_medio, ha_bajo = sum_class("alto"), sum_class("medio"), sum_class("bajo")
        ha_total = round(float(a.get("tot_hortal") or sum(species.values())), 2)
        r = riego.get((norm(reg), norm(com)), {})
        top = sorted(species.items(), key=lambda kv: -kv[1])[:6]
        comunas.append({
            "comuna": com,
            "region": REGION_SHORT.get(reg, reg),
            "codcom": str(a.get("codcom") or ""),
            "lat": lat,
            "lon": lon,
            "ha_hortalizas": ha_total,
            "ha_alto": ha_alto,
            "ha_medio": ha_medio,
            "ha_bajo": ha_bajo,
            "share_alto": round(ha_alto / ha_total, 3) if ha_total else 0,
            "riesgo_ponderado_ha": round(
                ha_alto * PESO["alto"] + ha_medio * PESO["medio"] + ha_bajo * PESO["bajo"], 2),
            "especies": species,
            "top_especies": [{"especie": k, "ha": ha, "clase": especies_clase.get(k, "medio")}
                             for k, ha in top],
            **r,
            # comuna (polígono simplificado) para el mapa
            "rings": f.get("geometry", {}).get("rings", []),
        })

    comunas.sort(key=lambda c: -c["riesgo_ponderado_ha"])
    obj = {
        "generated_utc": now_utc(),
        "title": "Catastro hortícola 2021 por comuna — Valle Central",
        "source": (
            "CIREN/ODEPA, Censo Agropecuario 2021, capa CULTIVOS DE HORTALIZAS - 2021 "
            "(IDEMINAGRI/CENSO_AGROPECUARIO MapServer, capas 23 y 6) + superficie bajo riego 2021"
        ),
        "units": "hectáreas (ha)",
        "year": 2021,
        "clasificacion": {
            "alto": {"peso": PESO["alto"], "criterio": "hoja, raíz, bulbo, tallo y hierbas de hoja",
                     "especies": sorted(ALTO)},
            "medio": {"peso": PESO["medio"], "criterio": "hongos, especias, flores y sin clasificar",
                      "especies": sorted(MEDIO)},
            "bajo": {"peso": PESO["bajo"], "criterio": "fruto, vaina, grano e inflorescencia",
                     "especies": sorted(BAJO)},
        },
        "especies_totales_ha": dict(sorted(especies_totales.items(), key=lambda kv: -kv[1])),
        "resumen": {
            "comunas": len(comunas),
            "ha_hortalizas": round(sum(c["ha_hortalizas"] for c in comunas), 1),
            "ha_alto": round(sum(c["ha_alto"] for c in comunas), 1),
            "ha_medio": round(sum(c["ha_medio"] for c in comunas), 1),
            "ha_bajo": round(sum(c["ha_bajo"] for c in comunas), 1),
            "ha_riego": round(sum(c.get("ha_riego", 0) for c in comunas), 1),
        },
        "comunas": comunas,
    }
    write_json_if_changed(DATA / "cultivos.json", obj)
    r = obj["resumen"]
    print(f"comunas {r['comunas']} | hortalizas {r['ha_hortalizas']} ha "
          f"(alto {r['ha_alto']}, medio {r['ha_medio']}, bajo {r['ha_bajo']}) | "
          f"riego {r['ha_riego']} ha")
    print("top comunas:", [(c["comuna"], c["riesgo_ponderado_ha"]) for c in comunas[:5]])


if __name__ == "__main__":
    main()
