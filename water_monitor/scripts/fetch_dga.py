#!/usr/bin/env python3
"""Obtiene las capas DGA verificadas sin clave usadas por el nivel en vivo.

Sources (see SOURCES.md, all verified 2026-12-25):
  * DGA Estaciones de Calidad de Aguas (ArcGIS FeatureServer) — station catalogue
    per region (COD_REG).
  * DGA Red Hidrométrica / ALERTAS (MOP ArcGIS MapServer) — latest flow/level
    telemetry value + alert state.
  * DGA ESTACION_EMBALSE (MOP ArcGIS MapServer) — latest reservoir level /
    volume / percentage.

Writes small JSON caches under data/stations/ and data/live/ that
scripts/build_static_data.py merges into the public data/ files.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone

from common import (
    DGA_ALERTAS_LAYER,
    DGA_EMBALSE_LAYER,
    DGA_QUALITY_LAYER,
    LIVE_DIR,
    STATIONS_DIR,
    arcgis_query_all,
    load_cities,
    now_utc,
    short_field,
    write_json,
)

QUALITY_FIELDS = (
    "COD_BNA,NOM_ESTACION,COMUNA,PROVINCIA,NOM_CUEN,NOM_SUBC,NOM_SSUBC,"
    "LATITUD,LONGITUD,ALTITUD_MSNM,TIPO_ESTACION_00,PARAMETROS"
)


def _to_float(v):
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return None


def _iso_from_epoch_ms(ms):
    if not ms:
        return None
    try:
        return datetime.fromtimestamp(
            float(ms) / 1000.0, tz=timezone.utc
        ).isoformat(timespec="seconds")
    except (TypeError, ValueError, OverflowError):
        return None


def _base_code(code: str) -> str:
    """El COD_BNA de DGA aparece como '05722002' y '05722002-3' — emparejar por la base."""
    return (code or "").split("-")[0].strip()


def fetch_quality_stations(city: dict) -> list[dict]:
    region_code = city["region_code"]
    print(f"[dga] estaciones de calidad región {region_code} ({city['id']}) ...",
          flush=True)
    features = arcgis_query_all(
        DGA_QUALITY_LAYER,
        where=f"COD_REG='{region_code}'",
        out_fields=QUALITY_FIELDS,
        page=1000,
    )
    rows = []
    for feat in features:
        a = feat.get("attributes", {})
        lat = _to_float(a.get("LATITUD"))
        lon = _to_float(a.get("LONGITUD"))
        rows.append({
            "id": str(a.get("COD_BNA") or "").strip(),
            "name": (a.get("NOM_ESTACION") or "").strip(),
            "comuna": (a.get("COMUNA") or "").strip(),
            "provincia": (a.get("PROVINCIA") or "").strip(),
            "basin": (a.get("NOM_CUEN") or "").strip(),
            "subbasin": (a.get("NOM_SUBC") or "").strip(),
            "subsubbasin": (a.get("NOM_SSUBC") or "").strip(),
            "lat": lat,
            "lon": lon,
            "altitude_m": _to_float(a.get("ALTITUD_MSNM")),
            "type_raw": (a.get("TIPO_ESTACION_00") or "").strip(),
            "parameters_raw": (a.get("PARAMETROS") or "").strip(),
            "source": "DGA",
            "city": city["id"],
        })
    print(f"[dga]   -> {len(rows)} estaciones", flush=True)
    return rows


def _normalize_alerta_fields(attributes: dict) -> dict:
    out = {}
    for k, v in attributes.items():
        out[short_field(k)] = v
    return out


def fetch_hydrometric() -> dict:
    print("[dga] Red Hidrométrica / ALERTAS ...", flush=True)
    features = arcgis_query_all(
        DGA_ALERTAS_LAYER, where="1=1", page=1000, geometry=True,
        timeout=120, max_records=10000,
    )
    stations = []
    seen_ids = set()
    for feat in features:
        a = _normalize_alerta_fields(feat.get("attributes", {}))
        geom = feat.get("geometry") or {}
        lon, lat = _to_float(geom.get("x")), _to_float(geom.get("y"))
        code = str(a.get("CODBNA") or "").strip()
        if not code or lat is None or lon is None or code in seen_ids:
            continue
        seen_ids.add(code)
        stations.append({
            "id": code,
            "base_code": _base_code(code),
            "name": (a.get("NOMBRERED") or "").strip(),
            "lat": lat,
            "lon": lon,
            "comuna_code": str(a.get("CODCOMUNA") or "").strip(),
            "measure": (a.get("MEDICION") or "").strip(),
            "flow": str(a.get("FLUVIOMETRICA") or "").strip(),
            "water_quality": str(a.get("CALIDADAGUA") or "").strip(),
            "meteorology": str(a.get("METEOROLOGIA") or "").strip(),
            "sediment": str(a.get("SEDIMENTOMETRIA") or "").strip(),
            "well_level": str(a.get("NIVELDEPOZOS") or "").strip(),
            "value": _to_float(a.get("mod_valor")),
            "alert_code": a.get("mod_alerta"),
            "alert_index": a.get("mod_indale"),
            "timestamp": _iso_from_epoch_ms(a.get("mod_fechra")),
        })
    print(f"[dga]   -> {len(stations)} estaciones hidrométricas", flush=True)
    return {
        "source": "DGA Red Hidrométrica / ALERTAS (MOP ArcGIS)",
        "endpoint": DGA_ALERTAS_LAYER.rsplit("/query", 1)[0],
        "fetched_utc": now_utc(),
        "count": len(stations),
        "stations": stations,
    }


def fetch_reservoirs() -> dict:
    print("[dga] ESTACION_EMBALSE ...", flush=True)
    features = arcgis_query_all(
        DGA_EMBALSE_LAYER, where="1=1", page=1000, geometry=True,
        timeout=120, max_records=5000,
    )
    items = []
    for feat in features:
        a = _normalize_alerta_fields(feat.get("attributes", {}))
        geom = feat.get("geometry") or {}
        lon, lat = _to_float(geom.get("x")), _to_float(geom.get("y"))
        code = str(a.get("codest") or a.get("CODBNA") or "").strip()
        if not code:
            continue
        items.append({
            "id": code,
            "base_code": _base_code(code),
            "name": (a.get("NOMBRERED") or "").strip(),
            "lat": lat,
            "lon": lon,
            "measure": (a.get("MEDICION") or "").strip(),
            "level_m": _to_float(a.get("nivel")),
            "volume_hm3": _to_float(a.get("volumen")),
            "percent": _to_float(a.get("porcentaje")),
            "timestamp": _iso_from_epoch_ms(a.get("fecmed")),
        })
    print(f"[dga]   -> {len(items)} embalses", flush=True)
    return {
        "source": "DGA ESTACION_EMBALSE (MOP ArcGIS)",
        "endpoint": DGA_EMBALSE_LAYER.rsplit("/query", 1)[0],
        "fetched_utc": now_utc(),
        "count": len(items),
        "stations": items,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cities", default="all",
                        help="'all' or comma-separated city ids")
    parser.add_argument("--skip-quality", action="store_true")
    parser.add_argument("--skip-hydrometric", action="store_true")
    args = parser.parse_args()

    registry = load_cities()
    wanted = None if args.cities == "all" else set(args.cities.split(","))
    meta = {"fetched_utc": now_utc(), "steps": {}}
    failures = 0

    if not args.skip_quality:
        for city in registry["cities"]:
            if wanted and city["id"] not in wanted:
                continue
            try:
                rows = fetch_quality_stations(city)
                write_json(STATIONS_DIR / f"{city['id']}_stations.json", {
                    "source": "DGA Estaciones de Calidad de Aguas (ArcGIS)",
                    "endpoint": DGA_QUALITY_LAYER.rsplit("/query", 1)[0],
                    "region_code": city["region_code"],
                    "fetched_utc": now_utc(),
                    "count": len(rows),
                    "stations": rows,
                })
                meta["steps"][f"quality_{city['id']}"] = "ok"
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"[dga] ERROR calidad {city['id']}: {exc}", file=sys.stderr)
                meta["steps"][f"quality_{city['id']}"] = f"error: {exc}"

    if not args.skip_hydrometric:
        for name, fn, filename in (
            ("hydrometric", fetch_hydrometric, "dga_alertas.json"),
            ("reservoirs", fetch_reservoirs, "dga_embalses.json"),
        ):
            try:
                write_json(LIVE_DIR / filename, fn())
                meta["steps"][name] = "ok"
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"[dga] ERROR {name}: {exc}", file=sys.stderr)
                meta["steps"][name] = f"error: {exc}"

    write_json(LIVE_DIR / "fetch_meta.json", meta, compact=False)
    print(f"[dga] listo ({failures} fallo(s))")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
