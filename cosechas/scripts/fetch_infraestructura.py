"""Descarga canales y bocatomas de riego del Valle Central (CIREN, capa
INFRAESTRUCTURA_DE_RIEGO_CIREN) para Valparaíso, Metropolitana y O'Higgins,
simplificados para publicación web estática.

Escribe data/red_riego.json con:
  canales:   [{r, n, c: [[lon, lat], ...]}]
  bocatomas: [[lon, lat, nombre, region]]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import CIREN_RIEGO, DATA, arcgis_page, now_utc, write_json_if_changed  # noqa: E402

# (capa, región, campo nombre)
CANAL_LAYERS = [
    (19, "Valparaíso", "nomcan"),
    (20, "Metropolitana", "nomcan"),
    (21, "O'Higgins", "nom_canal"),
]
BOC_LAYERS = [
    (11, "Valparaíso", "nomcan"),
    (12, "Metropolitana", "nomcan"),
    (13, "O'Higgins", "nomcan"),
]

OFFSET = 0.002      # grados (~200 m) de simplificación
PREC = 4


def main() -> None:
    canales = []
    for lid, region, name_field in CANAL_LAYERS:
        feats = arcgis_page(
            f"{CIREN_RIEGO}/{lid}/query",
            {"where": "1=1", "outFields": name_field, "returnGeometry": "true",
             "outSR": 4326, "geometryPrecision": PREC, "maxAllowableOffset": OFFSET},
            page=2000, max_records=20000,
        )
        n_ok = 0
        for f in feats:
            paths = (f.get("geometry") or {}).get("paths") or []
            if not paths:
                continue
            for path in paths:
                if len(path) < 2:
                    continue
                canales.append({
                    "r": region,
                    "n": (f.get("attributes", {}).get(name_field) or "").strip()[:80],
                    "c": [[round(p[0], PREC), round(p[1], PREC)] for p in path],
                })
                n_ok += 1
        print(f"canales {region}: {n_ok} trazados")

    bocatomas = []
    for lid, region, name_field in BOC_LAYERS:
        feats = arcgis_page(
            f"{CIREN_RIEGO}/{lid}/query",
            {"where": "1=1", "outFields": name_field, "returnGeometry": "true",
             "outSR": 4326, "geometryPrecision": 5},
            page=1000, max_records=5000,
        )
        n_ok = 0
        for f in feats:
            attrs = f.get("attributes", {})
            name = (attrs.get(name_field) or attrs.get("informa") or "").strip()[:80]
            geom = f.get("geometry") or {}
            pts = []
            if geom.get("x") is not None:
                pts = [[geom["x"], geom["y"]]]
            elif geom.get("points"):
                pts = geom["points"]
            for p in pts:
                if p and len(p) >= 2:
                    bocatomas.append([round(p[0], 5), round(p[1], 5), name, region])
                    n_ok += 1
        print(f"bocatomas {region}: {n_ok} puntos")

    obj = {
        "generated_utc": now_utc(),
        "source": "CIREN, INFRAESTRUCTURA_DE_RIEGO_CIREN (MapServer, capas 19-21 y 11-13)",
        "simplification_deg": OFFSET,
        "n_canales": len(canales),
        "n_bocatomas": len(bocatomas),
        "canales": canales,
        "bocatomas": bocatomas,
    }
    write_json_if_changed(DATA / "red_riego.json", obj)
    print(f"total canales {len(canales)}, bocatomas {len(bocatomas)}")


if __name__ == "__main__":
    main()
