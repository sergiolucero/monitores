#!/usr/bin/env python3
"""Prototipo idea 5: descarga datos abiertos DGA de embalses/lagos y decretos de
escasez y los guarda compactos en test/idea5/data/reservoirs.json.

Fuentes (ArcGIS público DGA/MOP, sin clave):
  * Estaciones_de_Lagos_y_Embalses (metadatos de 58 estaciones)
  * ESTACION_EMBALSE/MapServer tabla 1 (última lectura disponible de nivel/volumen)
  * Decretos_de_Escasez_DGA (411 polígonos históricos, solo atributos)
  * Decretos_de_Escasez_Vigentes_a_Marzo_de_2026 (decretos vigentes)
  * Embalsesl_Chile (inventario de 290 embalses/lagos, solo atributos)

Uso: python test/idea5/fetch_reservoir_data.py
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent / "data" / "reservoirs.json"
OUT.parent.mkdir(parents=True, exist_ok=True)

BASES = "https://services3.arcgis.com/aSoEm9TBK2shtWjP/arcgis/rest/services"
EMBALSE_TABLE = (
    "https://rest-sit.mop.gob.cl/arcgis/rest/services/DGA/ESTACION_EMBALSE/"
    "MapServer/1/query"
)
HEADERS = {
    "User-Agent": "openwaq-monitor/1.0 (prototype idea5; +https://github.com/sergiolucero/monitores)"
}
REGION_NAMES = {
    "15": "Arica y Parinacota", "1": "Tarapacá", "2": "Antofagasta",
    "3": "Atacama", "4": "Coquimbo", "5": "Valparaíso",
    "13": "Metropolitana", "6": "O'Higgins", "7": "Maule", "16": "Ñuble",
    "8": "Biobío", "9": "La Araucanía", "14": "Los Ríos", "10": "Los Lagos",
    "11": "Aysén", "12": "Magallanes",
}


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def query(url: str, fields: str = "*", count: int = 2000) -> list[dict]:
    r = requests.get(url, params={
        "where": "1=1", "outFields": fields, "returnGeometry": "false",
        "f": "json", "resultRecordCount": count,
    }, headers=HEADERS, timeout=90)
    r.raise_for_status()
    js = r.json()
    if "error" in js:
        raise RuntimeError(f"ArcGIS: {js['error']}")
    return [f.get("attributes", {}) for f in js.get("features", [])]


def epoch_to_date(ms) -> str | None:
    if ms in (None, ""):
        return None
    try:
        return datetime.fromtimestamp(float(ms) / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        return None


def ddmmyyyy(s) -> str | None:
    s = (s or "").strip()
    if not s:
        return None
    try:
        d, m, y = s.split("-")
        return f"{y}-{m}-{d}"
    except Exception:  # noqa: BLE001
        return None


def main() -> int:
    print("[idea5] descargando metadatos de lagos y embalses DGA…")
    meta_rows = query(f"{BASES}/Estaciones_de_Lagos_y_Embalses/FeatureServer/0/query")
    meta_map = {}
    for r in meta_rows:
        code = str(r.get("COD_BNA") or "").strip()
        if not code:
            continue
        meta_map[code] = {
            "id": code, "base_code": code.split("-")[0],
            "name": r.get("NOM_ESTACION") or code,
            "region": r.get("REGION") or "",
            "province": r.get("PROVINCIA") or "",
            "comuna": r.get("COMUNA") or "",
            "basin": r.get("NOM_CUEN") or "",
            "subbasin": r.get("NOM_SUBC") or "",
            "lat": r.get("LATITUD"), "lon": r.get("LONGITUD"),
            "elev_m": r.get("ALTITUD_MSNM") or None,
            "type": r.get("TIPO_ESTACION_00") or "",
            "params": r.get("PARAMETROS") or "",
            "installed": ddmmyyyy(r.get("FECHA_INSTALACION")),
            "filled": ddmmyyyy(r.get("FECHA_LLENADO")),
            "suspended": ddmmyyyy(r.get("FECHA_SUSPENSION")),
        }

    local_path = ROOT / "water_monitor" / "data" / "live" / "dga_embalses.json"
    local_map = {}
    if local_path.exists():
        try:
            for s in json.loads(local_path.read_text(encoding="utf-8")).get("stations", []):
                local_map[str(s.get("id") or "")] = s
        except Exception:  # noqa: BLE001
            pass

    print("[idea5] descargando última lectura de embalses…")
    emb_rows = query(EMBALSE_TABLE, fields="*", count=1000)
    reservoirs = []
    for r in emb_rows:
        code = str(r.get("codest") or "").strip()
        meta = meta_map.get(code) or {}
        if not meta:
            base = code.split("-")[0]
            meta = next((v for v in meta_map.values() if v["base_code"] == base), {})
        local = local_map.get(code) or {}
        reservoirs.append({
            "id": code,
            "name": meta.get("name") or local.get("name") or code,
            "region": meta.get("region") or "",
            "comuna": meta.get("comuna") or "",
            "basin": meta.get("basin") or "",
            "lat": meta.get("lat") if meta.get("lat") is not None else local.get("lat"),
            "lon": meta.get("lon") if meta.get("lon") is not None else local.get("lon"),
            "elev_m": meta.get("elev_m"),
            "level_m": r.get("nivel"),
            "volume_hm3": r.get("volumen"),
            "percent": r.get("porcentaje"),
            "timestamp": epoch_to_date(r.get("fecmed")),
        })
    reservoirs.sort(key=lambda x: -(x.get("volume_hm3") or 0))

    print("[idea5] descargando decretos de escasez históricos (atributos)…")
    dec_rows = query(f"{BASES}/Decretos_de_Escasez_DGA/FeatureServer/0/query")
    decrees = []
    for r in dec_rows:
        reg_code = str(r.get("CINE_REG") or "").strip().lstrip("0")
        start = ddmmyyyy(r.get("FT_Decre")) or epoch_to_date(r.get("F_decreto"))
        end = ddmmyyyy(r.get("FT_Caducid")) or epoch_to_date(r.get("F_caducida"))
        year = None
        if start:
            year = int(start[:4])
        territory = (r.get("Nom_territ") or r.get("Nom_Cuen") or r.get("NOM_COM")
                     or r.get("NOM_PROV") or "").strip()
        if territory in ("", " ", "<Null>"):
            continue
        terr_type = (r.get("Territorio") or "").strip()
        if terr_type == "<Null>":
            terr_type = ""
        decrees.append({
            "year": year, "start": start, "end": end,
            "region": REGION_NAMES.get(reg_code, reg_code or "—"),
            "territory": territory,
            "type": terr_type,
            "number": r.get("Decreto_N"), "area_km2": r.get("Area_km2"),
        })

    print("[idea5] descargando decretos de escasez vigentes…")
    active = []
    for r in query(f"{BASES}/Decretos_de_Escasez_Vigentes_a_Marzo_de_2026/FeatureServer/0/query"):
        active.append({
            "region": r.get("REGION") or "",
            "province": r.get("PROVINCIA") or "",
            "comuna": r.get("COMUNA") or "",
            "territory": r.get("NOM_TERRITORIO") or "",
            "type": r.get("TERRITORIO") or "",
            "number": r.get("NUM_DECRETO"),
            "start": epoch_to_date(r.get("FECHA_DECRETO")),
            "end": epoch_to_date(r.get("FECHA_CADUCIDAD")),
            "year": r.get("ANO_DECRETO"),
            "area_km2": r.get("AREA_KM2"),
            "link": r.get("LINK_DOC") or "",
        })

    print("[idea5] descargando inventario de embalses/lagos…")
    inv_rows = query(f"{BASES}/Embalsesl_Chile/FeatureServer/0/query")
    inventory = []
    for r in inv_rows:
        inventory.append({
            "name": r.get("NOMBRE") or "",
            "type": r.get("TIPO") or "",
            "region": r.get("NOM_REG") or "",
            "area_km2": r.get("AREA_Km2"),
            "level": r.get("NIVEL"),
        })

    by_year = Counter(d["year"] for d in decrees if d["year"])
    by_region = Counter(d["region"] for d in decrees)
    volume_by_region = defaultdict(float)
    for r in reservoirs:
        if r.get("volume_hm3") is not None:
            volume_by_region[r["region"] or "—"] += float(r["volume_hm3"])

    doc = {
        "generated_utc": now_utc(),
        "title": "Embalses, sequía y reservas — prototipo idea 5",
        "sources": [
            "DGA — Estaciones de Lagos y Embalses (metadatos)",
            "DGA — ESTACION_EMBALSE MapServer tabla EMBALSE (nivel/volumen)",
            "DGA — Decretos de Escasez (histórico 2008–2019 y vigentes a marzo 2026)",
            "DGA — Inventario Embalses y Lagos (Embalsesl_Chile)",
        ],
        "notes": [
            "La capa pública ESTACION_EMBALSE entrega una sola lectura por estación "
            "(fechada 2019-11-12) y porcentaje de llenado nulo; no hay serie histórica "
            "de nivel/volumen publicada en este servicio. Se muestra como instantánea "
            "y se documenta la brecha para no fabricar una tendencia.",
            "Los decretos históricos de la capa Decretos_de_Escasez_DGA cubren "
            "2008–2019; los vigentes a marzo 2026 se muestran por separado.",
            "Semáforo: se marca 'dato desactualizado' cuando la lectura tiene más de "
            "1 año y 'sin %' cuando DGA no publica porcentaje de llenado.",
        ],
        "reservoirs": reservoirs,
        "decrees": decrees,
        "active_decrees": active,
        "decree_stats": {
            "by_year": dict(sorted(by_year.items())),
            "by_region": dict(by_region.most_common()),
            "total_historical": len(decrees),
            "total_active": len(active),
        },
        "volume_by_region": dict(sorted(volume_by_region.items())),
        "station_metadata_count": len(meta_map),
        "lake_station_metadata": list(meta_map.values()),
        "inventory": inventory,
    }
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")),
                   encoding="utf-8")
    print(f"[idea5] {len(reservoirs)} embalses, {len(decrees)} decretos históricos, "
          f"{len(active)} vigentes, {len(inventory)} inventario, "
          f"{len(meta_map)} metadatos -> {OUT.relative_to(ROOT)} "
          f"({OUT.stat().st_size/1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
