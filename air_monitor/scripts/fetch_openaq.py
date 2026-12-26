#!/usr/bin/env python3
"""Fuente de contraste OpenAQ para el monitor de aire.

OpenAQ es un agregador abierto e independiente de datos de calidad del aire
(solo aire: PM2.5, PM10, NO₂, O₃, SO₂, CO). Este script consulta la API v3
alrededor de las seis ciudades de estudio y guarda una instantánea normalizada
en ``air_monitor/data/openaq.json`` para mostrarla como contraste frente a la
red oficial SINCA.

Requiere una clave gratuita de OpenAQ (https://explore.openaq.org/register)
en la variable de entorno ``OPENAQ_API_KEY``. Sin clave, el script no falla:
deja constancia de que la fuente no está configurada y conserva la instantánea
anterior si existía.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT_PATH = DATA / "openaq.json"
API_BASE = "https://api.openaq.org/v3"
USER_AGENT = "openwaq-air-monitor/1.0 (contraste OpenAQ; GitHub Pages)"

# Ciudades de estudio (mismas coordenadas que el selector del tablero de aire)
FOCUS_CITIES = [
    {"id": "santiago", "name": "Santiago", "lat": -33.4489, "lon": -70.6693},
    {"id": "antofagasta", "name": "Antofagasta", "lat": -23.6509, "lon": -70.3975},
    {"id": "valparaiso", "name": "Valparaíso", "lat": -33.0472, "lon": -71.6127},
    {"id": "la_serena", "name": "La Serena / Coquimbo", "lat": -29.9027, "lon": -71.2519},
    {"id": "concepcion", "name": "Concepción", "lat": -36.8201, "lon": -73.0444},
    {"id": "puerto_montt", "name": "Puerto Montt", "lat": -41.4693, "lon": -72.9424},
]
RADIUS_M = 25_000
MAX_LOCATIONS = 60
PARAM_LABELS = {
    "pm25": "PM2.5", "pm10": "PM10", "pm1": "PM1", "no2": "NO₂",
    "so2": "SO₂", "co": "CO", "o3": "O₃", "bc": "BC", "nox": "NOx", "no": "NO",
}
UNIT_ALIAS = {"µg/m3": "µg/m³", "ug/m3": "µg/m³", "mg/m3": "mg/m³", "ppm": "ppm", "ppb": "ppb"}


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def api_get(session: requests.Session, key: str, path: str, params: dict | None = None) -> dict:
    """GET a la API v3 con reintentos y respeto básico del límite de tasa."""
    last = None
    for attempt in range(3):
        try:
            r = session.get(f"{API_BASE}/{path}", params=params,
                            headers={"X-API-Key": key, "Accept": "application/json"},
                            timeout=45)
            if r.status_code == 200:
                return r.json()
            last = f"HTTP {r.status_code}: {r.text[:160].strip()}"
            if r.status_code in (400, 401, 403, 404):
                break
        except Exception as exc:  # red / timeout
            last = repr(exc)
        time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"GET {path} falló → {last}")


def parse_dt(value) -> str | None:
    if not value:
        return None
    if isinstance(value, dict):
        value = value.get("utc") or value.get("local")
    if not value:
        return None
    return str(value).replace("Z", "+00:00")[:19]


def norm_unit(unit: str | None) -> str:
    u = (unit or "").strip()
    return UNIT_ALIAS.get(u.lower(), u)


def param_key(name: str | None) -> str | None:
    n = (name or "").strip().lower().replace(".", "").replace("₂", "2").replace("₃", "3")
    if n in ("pm25", "pm2.5"):
        return "pm25"
    if n in ("pm10",):
        return "pm10"
    if n in ("no2", "o3", "so2", "co", "bc", "no", "nox", "pm1"):
        return n
    return n or None


def dist_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    import math
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2)
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def empty_doc(status: str, message: str, stations: list | None = None) -> dict:
    return {
        "generated_utc": now_utc(),
        "source": "OpenAQ v3",
        "source_url": "https://openaq.org/",
        "status": status,
        "message": message,
        "stations": stations or [],
    }


def load_previous() -> dict | None:
    if OUT_PATH.exists():
        try:
            return json.loads(OUT_PATH.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


def main() -> int:
    key = (os.environ.get("OPENAQ_API_KEY") or "").strip()
    prev = load_previous()
    prev_stations = (prev or {}).get("stations") or []
    if not key:
        if prev_stations:
            print(f"[openaq] sin OPENAQ_API_KEY; se conserva la instantánea previa ({len(prev_stations)} estaciones)")
            return 0
        if prev is not None and prev.get("status") == "not_configured":
            print("[openaq] sin OPENAQ_API_KEY; el estado 'not_configured' ya está publicado")
            return 0
        doc = empty_doc(
            "not_configured",
            "OpenAQ no está configurado: falta el secreto OPENAQ_API_KEY (clave gratuita en explore.openaq.org/register).",
        )
        write_json(OUT_PATH, doc)
        print("[openaq] sin OPENAQ_API_KEY: se publica estado 'not_configured' (contraste opcional inactivo)")
        return 0

    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})

    # 1) Descubrir estaciones alrededor de cada ciudad de estudio
    found: dict[int, dict] = {}
    try:
        for city in FOCUS_CITIES:
            payload = api_get(session, key, "locations", {
                "coordinates": f"{city['lat']},{city['lon']}",
                "radius": RADIUS_M,
                "limit": 100,
                "page": 1,
            })
            for loc in payload.get("results", []) or []:
                try:
                    lid = int(loc.get("id"))
                except Exception:
                    continue
                if lid in found:
                    # conservar la ciudad más cercana
                    d = dist_km(city["lat"], city["lon"],
                                float(loc["coordinates"]["latitude"]),
                                float(loc["coordinates"]["longitude"]))
                    if d < found[lid]["distance_km"]:
                        found[lid]["city"] = city["name"]
                        found[lid]["distance_km"] = round(d, 2)
                    continue
                coords = loc.get("coordinates") or {}
                lat, lon = coords.get("latitude"), coords.get("longitude")
                if lat is None or lon is None:
                    continue
                sensors = {}
                for s in loc.get("sensors") or []:
                    sid = s.get("id")
                    p = s.get("parameter") or {}
                    pk = param_key(p.get("name"))
                    if sid is None or not pk:
                        continue
                    sensors[int(sid)] = {
                        "sensor_id": int(sid),
                        "parameter": pk,
                        "label": PARAM_LABELS.get(pk, (p.get("displayName") or p.get("name") or pk).upper()),
                        "unit": norm_unit(p.get("units")),
                        "value": None,
                        "ts": None,
                    }
                if not sensors:
                    continue
                d = dist_km(city["lat"], city["lon"], float(lat), float(lon))
                found[lid] = {
                    "id": lid,
                    "name": (loc.get("name") or f"Estación OpenAQ {lid}").strip(),
                    "locality": loc.get("locality"),
                    "country": (loc.get("country") or {}).get("code") or (loc.get("country") or {}).get("name"),
                    "lat": float(lat),
                    "lon": float(lon),
                    "city": city["name"],
                    "distance_km": round(d, 2),
                    "sensors_meta": sensors,
                }
            time.sleep(0.7)
    except Exception as exc:
        write_json(OUT_PATH, empty_doc("error", f"Error consultando catálogo OpenAQ: {exc}", prev_stations))
        print(f"[openaq] error consultando catálogo: {exc}")
        return 0  # el contraste es opcional; no romper el flujo principal

    # Ordenar por cercanía y limitar el número de consultas /latest
    locations = sorted(found.values(), key=lambda x: x["distance_km"])[:MAX_LOCATIONS]
    stations = []
    errors = 0
    for loc in locations:
        sensors = loc["sensors_meta"]
        try:
            latest = api_get(session, key, f"locations/{loc['id']}/latest")
            for row in latest.get("results", []) or []:
                sid = row.get("sensorsId") or row.get("sensors_id")
                try:
                    sid = int(sid)
                except Exception:
                    continue
                if sid not in sensors:
                    continue
                val = row.get("value")
                if val is None or float(val) < 0:
                    continue
                sensors[sid]["value"] = round(float(val), 3)
                sensors[sid]["ts"] = parse_dt(row.get("datetime"))
        except Exception:
            errors += 1
        time.sleep(0.7)

        kept = [s for s in sensors.values() if s["value"] is not None]
        if not kept:
            continue
        kept.sort(key=lambda s: s["parameter"])
        ts_list = [s["ts"] for s in kept if s.get("ts")]
        stations.append({
            "id": loc["id"],
            "name": loc["name"],
            "locality": loc["locality"],
            "country": loc["country"],
            "lat": loc["lat"],
            "lon": loc["lon"],
            "city": loc["city"],
            "distance_km": loc["distance_km"],
            "latest_ts": max(ts_list) if ts_list else None,
            "sensors": [{
                "sensor_id": s["sensor_id"],
                "parameter": s["parameter"],
                "label": s["label"],
                "unit": s["unit"],
                "value": s["value"],
                "ts": s["ts"],
            } for s in kept],
        })

    stations.sort(key=lambda s: (s["city"] or "", s["name"]))
    doc = {
        "generated_utc": now_utc(),
        "source": "OpenAQ v3",
        "source_url": "https://openaq.org/",
        "status": "ok" if stations else "empty",
        "message": ("Instantánea de contraste OpenAQ" if stations
                    else "OpenAQ no devolvió mediciones recientes en las ciudades de estudio."),
        "stations_total": len(stations),
        "stations": stations,
        "errors": errors,
    }
    write_json(OUT_PATH, doc)
    print(f"[openaq] {len(stations)} estaciones de contraste "
          f"({sum(len(s['sensors']) for s in stations)} sensores) → {OUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
