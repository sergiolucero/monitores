"""Genera data/normativa.json y docs/normativa.md con los umbrales de referencia.

Fuentes:
* NCh 1333 (riego) -> se reutilizan los límites ya verificados del monitor de agua
  (water_monitor/data/standards.json, bloque "NCh 1333 riego").
* DS 977/96 (Reglamento Sanitario de los Alimentos), Art. 160, texto vigente
  consolidado obtenido desde la Biblioteca del Congreso Nacional (BCN, Ley Chile,
  idNorma=71271, 2026-12-28).
* Referencias internacionales: Codex CXS 193-1995 y Reglamento (UE) 2023/915.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DATA, REPO, now_utc, read_json, write_json_if_changed  # noqa: E402

BCN_URL = "https://www.bcn.cl/leychile/navegar?idNorma=71271"

# Art. 160 DS 977/96 (texto consolidado BCN). Solo las entradas relevantes para
# hortalizas y alimentos vegetales; el detalle completo vive en el texto oficial.
DS977 = {
    "norm": "DS 977/96, Reglamento Sanitario de los Alimentos, Art. 160",
    "url": BCN_URL,
    "unit": "mg/kg de producto final (salvo indicación mg/L)",
    "limits": [
        {"parameter": "Arsénico", "food": "Arroz pulido", "max": 0.2,
         "note": "Límite para arsénico inorgánico; solo se determina si el As total lo supera."},
        {"parameter": "Arsénico", "food": "Sal comestible", "max": 0.5, "note": None},
        {"parameter": "Cadmio", "food": "Sal comestible", "max": 0.5, "note": None},
        {"parameter": "Cadmio", "food": "Agua mineral de mesa", "max": 0.01,
         "note": "mg/L"},
        {"parameter": "Cobre", "food": "Otros productos", "max": 10.0, "note": None},
        {"parameter": "Cobre", "food": "Jugos de frutas y hortalizas", "max": 5.0, "note": None},
        {"parameter": "Plomo", "food": "Conservas de frutas y hortalizas (excepto concentrado de tomate)",
         "max": 1.0, "note": None},
        {"parameter": "Plomo", "food": "Concentrado de tomate", "max": 1.5, "note": None},
        {"parameter": "Plomo", "food": "Jugos de frutas y hortalizas (excepto limón)", "max": 0.3,
         "note": None},
        {"parameter": "Plomo", "food": "Otros productos", "max": 2.0, "note": None},
        {"parameter": "Selenio", "food": "Productos sólidos", "max": 0.30, "note": None},
        {"parameter": "Zinc", "food": "Otros productos", "max": 100.0, "note": None},
    ],
    "gap": (
        "El Art. 160 del DS 977/96 no fija límites específicos para hortalizas frescas "
        "para cadmio, plomo ni arsénico. Solo aplican los valores generales de "
        "'Otros productos' (Pb 2,0; Cu 10,0; Zn 100,0 mg/kg), el límite de plomo para "
        "conservas (1,0) y no existe un límite de manganeso. Por eso se complementa con "
        "referencias internacionales (Codex / UE) y se declara como vacío regulatorio."
    ),
}

# Referencias internacionales para hortalizas frescas (peso fresco)
INTERNACIONAL = {
    "fuentes": [
        "Codex CXS 193-1995 (Norma general para los contaminantes y toxinas en los alimentos)",
        "Reglamento (UE) 2023/915 (límites máximos de contaminantes en alimentos)",
    ],
    "unit": "mg/kg de peso fresco",
    "limits": [
        {"parameter": "Cadmio", "group": "Hortalizas de hoja",
         "codex": 0.2, "ue": 0.2},
        {"parameter": "Cadmio", "group": "Raíces y tubérculos",
         "codex": 0.1, "ue": 0.1},
        {"parameter": "Cadmio", "group": "Hortalizas de fruto",
         "codex": 0.05, "ue": 0.05},
        {"parameter": "Plomo", "group": "Hortalizas de hoja",
         "codex": 0.3, "ue": 0.3},
        {"parameter": "Plomo", "group": "Raíces y tubérculos",
         "codex": 0.1, "ue": 0.1},
        {"parameter": "Plomo", "group": "Hortalizas de fruto",
         "codex": 0.1, "ue": 0.05},
        {"parameter": "Arsénico inorgánico", "group": "Arroz pulido",
         "codex": 0.2, "ue": 0.2},
        {"parameter": "Manganeso", "group": "Sin límite máximo en Codex/UE",
         "codex": None, "ue": None,
         "note": "EFSA: ingesta diaria tolerable; no hay límite en hortalizas frescas."},
    ],
}


def main() -> None:
    standards = read_json(REPO / "water_monitor" / "data" / "standards.json") or {}
    nch = []
    for lim in standards.get("limits", []):
        if lim.get("norm") == "NCh 1333 riego":
            nch.append({
                "parameter": lim["parameter"],
                "key": lim["key"],
                "unit": lim["unit"],
                "min": lim.get("min"),
                "max": lim.get("max"),
            })
    nch.sort(key=lambda x: x["parameter"])

    obj = {
        "generated_utc": now_utc(),
        "title": "Umbrales normativos para inocuidad de cosechas (riego y alimentos)",
        "agua_riego": {
            "norm": "NCh 1333 (calidad de agua para riego)",
            "source": "water_monitor/data/standards.json (bloque NCh 1333 riego)",
            "unit": "mg/L (salvo indicación)",
            "limits": nch,
        },
        "alimentos_chile": DS977,
        "referencia_internacional": INTERNACIONAL,
    }
    write_json_if_changed(DATA / "normativa.json", obj, compact=False)

    # --- Documento markdown -------------------------------------------------
    lines = [
        "# Normativa y umbrales de referencia — Cosechas (Valle Central)",
        "",
        f"Generado automáticamente por `cosechas/scripts/build_normativa.py` el "
        f"`{obj['generated_utc'][:10]}`. Fuentes primarias: NCh 1333 (riego), "
        "DS 977/96 Art. 160 (texto consolidado BCN) y referencias Codex/UE.",
        "",
        "## 1. Agua de riego — NCh 1333",
        "",
        "| Parámetro | Unidad | Mínimo | Máximo |",
        "|---|---|---:|---:|",
    ]
    for l in nch:
        mn = "—" if l["min"] is None else f"{l['min']:g}"
        mx = "—" if l["max"] is None else f"{l['max']:g}"
        lines.append(f"| {l['parameter']} | {l['unit']} | {mn} | {mx} |")
    lines += [
        "",
        "> Límites usados por el monitor de agua para calcular superaciones. "
        "En el código y JSON los parámetros de laboratorio se normalizan "
        "(sin acentos, minúsculas) antes de comparar.",
        "",
        "## 2. Alimentos — DS 977/96, Art. 160",
        "",
        f"Texto vigente consultado en [BCN Ley Chile]({BCN_URL}). "
        f"Unidad: {DS977['unit']}.",
        "",
        "| Parámetro | Alimento | Máximo | Nota |",
        "|---|---|---:|---|",
    ]
    for l in DS977["limits"]:
        lines.append(
            f"| {l['parameter']} | {l['food']} | {l['max']:g} | {l['note'] or '—'} |"
        )
    lines += [
        "",
        "### Hallazgo: vacío regulatorio en hortalizas frescas",
        "",
        DS977["gap"],
        "",
        "## 3. Referencias internacionales",
        "",
        "Complemento para elementos y hortalizas sin límite específico en Chile "
        "(" + "; ".join(INTERNACIONAL["fuentes"]) + "). "
        f"Unidad: {INTERNACIONAL['unit']}.",
        "",
        "| Parámetro | Grupo | Codex | UE | Nota |",
        "|---|---|---:|---:|---|",
    ]
    for l in INTERNACIONAL["limits"]:
        c = "—" if l["codex"] is None else f"{l['codex']:g}"
        u = "—" if l["ue"] is None else f"{l['ue']:g}"
        lines.append(f"| {l['parameter']} | {l['group']} | {c} | {u} | {l.get('note') or '—'} |")
    lines += [
        "",
        "## 4. Cómo se usa en el tablero",
        "",
        "* **Amenaza hídrica**: una muestra de agua supera si su valor > máximo NCh 1333 "
        "o < mínimo (pH). Los valores censurados (`bajo_ld = 1`) se tratan como límites "
        "de reporte, no como concentraciones medidas.",
        "* **Riesgo de cultivo**: los polígonos/comunas con mayor superficie de hortalizas "
        "de hoja, raíz y bulbo reciben un peso alto; frutos, vainas y cereales, peso bajo.",
        "* **Inocuidad del alimento**: no hay monitoreo predio por predio; los límites de "
        "alimentos se muestran como referencia y el cruce es indicativo.",
        "",
    ]
    out = Path(__file__).resolve().parent.parent / "docs" / "normativa.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"normativa.json: {len(nch)} límites NCh 1333, {len(DS977['limits'])} DS 977")
    print("escrito", out)


if __name__ == "__main__":
    main()
