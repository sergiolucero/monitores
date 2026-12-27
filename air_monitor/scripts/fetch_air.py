#!/usr/bin/env python3
"""Obtiene la calidad del aire oficial en tiempo real de SINCA (MMA Chile) -> air_monitor/data/air.json.

SINCA no requiere clave: https://sinca.mma.gob.cl/index.php/json/listadomapa2k19/
devuelve las ~121 estaciones del país con series horarias por contaminante.
"""
from __future__ import annotations

import html
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT_PATH = DATA / "air.json"

SINCA_URL = "https://sinca.mma.gob.cl/index.php/json/listadomapa2k19/"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
HTTP_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Accept-Language": "es-CL,es;q=0.9,en;q=0.8",
    "Referer": "https://sinca.mma.gob.cl/",
    "X-Requested-With": "XMLHttpRequest",
    "Connection": "keep-alive",
}

PARAM_NAMES = {
    "0001": "SO2",
    "0003": "NO2",
    "0004": "CO",
    "0008": "O3",
    "PM25": "PM2.5",
    "PM10": "PM10",
}
PARAM_KEYS = {
    "PM2.5": "pm25", "PM10": "pm10", "NO2": "no2",
    "SO2": "so2", "CO": "co", "O3": "o3",
}
PARAM_ORDER = ["pm25", "pm10", "no2", "so2", "co", "o3"]
PARAM_LABEL = {
    "pm25": "PM2.5", "pm10": "PM10", "no2": "NO2",
    "so2": "SO2", "co": "CO", "o3": "O3",
}
# WHO 2021 24-hour guideline expressed in the native SINCA unit
# (µg/m³ for PM; ppb for NO2/O3/SO2; ppm for CO).
GUIDELINES = {
    "pm25": {"limit": 15.0, "unit": "µg/m³", "label": "Guía OMS 2021 24 h 15 µg/m³"},
    "pm10": {"limit": 45.0, "unit": "µg/m³", "label": "Guía OMS 2021 24 h 45 µg/m³"},
    "no2": {"limit": 13.0, "unit": "ppb", "label": "Guía OMS 2021 24 h 25 µg/m³ (≈13 ppb)"},
    "so2": {"limit": 15.0, "unit": "ppb", "label": "Guía OMS 2021 24 h 40 µg/m³ (≈15 ppb)"},
    "co": {"limit": 3.5, "unit": "ppm", "label": "Guía OMS 2021 24 h 4 mg/m³ (≈3.5 ppm)"},
    "o3": {"limit": 51.0, "unit": "ppb", "label": "Guía OMS 2021 8 h 100 µg/m³ (≈51 ppb)"},
}

UNIT_ALIAS = {
    "µg/m3": "µg/m³", "mg/m3": "mg/m³",
    "ppbv": "ppb", "ppmv": "ppm",
}

# Focus cities shared with the water monitor
FOCUS_CITIES = [
    ("santiago", "Santiago", "Metropolitana"),
    ("antofagasta", "Antofagasta", "Antofagasta"),
    ("valparaiso", "Valparaíso", "Valparaíso"),
    ("la_serena", "La Serena / Coquimbo", "Coquimbo"),
    ("concepcion", "Concepción", "Biobío"),
    ("puerto_montt", "Puerto Montt", "Los Lagos"),
]

# ICAP bands (Chile DS 12/2021 index, 0-500+)
def icap_band(icap: float | None) -> str | None:
    if icap is None:
        return None
    if icap >= 300:
        return "Preemergencia"
    if icap >= 200:
        return "Emergencia"
    if icap >= 150:
        return "Alerta"
    if icap >= 100:
        return "Regular"
    return "Bueno"


def icap_status(icap: float | None) -> str:
    if icap is None:
        return "ok"
    if icap >= 150:
        return "alert"
    if icap >= 100:
        return "watch"
    return "ok"


def now_utc() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_row(raw_html: str) -> tuple[float | None, str | None, float | None]:
    flat = (str(raw_html or "")
            .replace("&micro;", "µ").replace("&#8260;", "/")
            .replace("&micro;", "µ").replace("<sup>3</sup>", "3")
            .replace("</strong>", " ").replace("&nbsp;", " "))
    text = html.unescape(re.sub(r"<[^>]+>", " ", flat))
    text = re.sub(r"\s+", " ", text).strip()
    m = re.search(r"([\d.,]+)\s*(µg/m3|mg/m3|ppmv|ppbv)", text)
    conc = float(m.group(1).replace(",", ".")) if m else None
    unit = m.group(2) if m else None
    mi = re.search(r"(\d+(?:[.,]\d+)?)\s*ICAG?S?O?\d?", text)
    icap = float(mi.group(1).replace(",", ".")) if mi else None
    return conc, unit, icap


def fetch_sinca() -> list:
    last_exc = None
    for attempt in range(3):
        try:
            r = requests.get(SINCA_URL, headers=HTTP_HEADERS, timeout=120)
            r.raise_for_status()
            return r.json()
        except Exception as exc:
            last_exc = exc
            if attempt < 2:
                time.sleep(5 * (attempt + 1))
    raise last_exc


def normalize_region(s: str | None) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def build(data: list) -> dict:
    stations = []
    region_counts: dict[str, int] = {}
    all_ts: list[str] = []

    for st in data:
        region = normalize_region(st.get("region"))
        lat, lon = st.get("latitud"), st.get("longitud")
        if lat is None or lon is None:
            continue
        params: dict[str, dict] = {}

        for rt in st.get("realtime") or []:
            code = rt.get("code")
            pname = PARAM_NAMES.get(code, code)
            key = PARAM_KEYS.get(pname)
            if not key:
                continue
            rows = []
            for row in (rt.get("info") or {}).get("rows") or []:
                c = row.get("c") or []
                if len(c) < 2:
                    continue
                ts = c[0].get("v")
                raw_html = c[3].get("v") if len(c) > 3 else ""
                conc, unit, icap_doc = parse_row(raw_html)
                unit = UNIT_ALIAS.get(unit, unit)
                if conc is None:
                    conc = c[1].get("v")
                icap_val = icap_doc
                if icap_val is None and isinstance(c[1].get("v"), (int, float)):
                    # c[1] is the plotted ICAP index for particulates
                    if key in ("pm25", "pm10", "so2"):
                        icap_val = c[1].get("v")
                if ts is None or conc is None:
                    continue
                rows.append({
                    "ts": str(ts)[:16],
                    "v": round(float(conc), 3),
                    "icap": icap_val,
                    "color": c[2].get("v") if len(c) > 2 else None,
                })
            if not rows:
                continue
            rows.sort(key=lambda r: r["ts"])
            latest = rows[-1]
            recent = rows[-24:]
            vals = [r["v"] for r in recent if r["v"] is not None]
            mean24 = round(sum(vals) / len(vals), 2) if vals else None
            icap_latest = latest.get("icap")
            # for PM/SO2 fall back to max recent ICAP if latest missing
            params[key] = {
                "key": key,
                "label": PARAM_LABEL[key],
                "unit": latest.get("unit") or _unit_for(key),
                "latest_value": latest["v"],
                "latest_ts": latest["ts"],
                "icap": icap_latest,
                "icap_band": icap_band(icap_latest),
                "level_color": latest.get("color"),
                "mean_24h": mean24,
                "n_hours": len(recent),
                "min_24h": min(vals) if vals else None,
                "max_24h": max(vals) if vals else None,
                "series": [[r["ts"], r["v"]] for r in rows[-48:]],
            }
            all_ts.append(latest["ts"])

        if not params:
            continue

        # status: worst ICAP band among PM/SO2; gases watch if 24h mean > WHO
        status = "ok"
        worst_icap = None
        worst_param = None
        alerts = []
        for key in PARAM_ORDER:
            p = params.get(key)
            if not p:
                continue
            if p["icap"] is not None:
                if worst_icap is None or p["icap"] > worst_icap:
                    worst_icap = p["icap"]
                    worst_param = key
            g = GUIDELINES[key]
            if p["mean_24h"] is not None and p["mean_24h"] > g["limit"]:
                ratio = p["mean_24h"] / g["limit"]
                sev = "alert" if (key in ("pm25", "pm10") and p["mean_24h"] > g["limit"] * 1.5) else "watch"
                if p["icap"] is not None and p["icap"] >= 150:
                    sev = "alert"
                alerts.append({
                    "station_id": str(st.get("key")),
                    "station_name": st.get("nombre"),
                    "parameter": p["label"],
                    "key": key,
                    "value": p["mean_24h"],
                    "limit": g["limit"],
                    "unit": p["unit"],
                    "times_limit": round(ratio, 2),
                    "pct_over_limit": round((ratio - 1) * 100, 2),
                    "severity": sev,
                    "kind": "who_24h",
                    "norm": g["label"],
                    "timestamp": p["latest_ts"],
                    "icap": p["icap"],
                })
            if p["icap"] is not None and p["icap"] >= 100:
                sev = "alert" if p["icap"] >= 150 else "watch"
                if not any(a["key"] == key for a in alerts):
                    alerts.append({
                        "station_id": str(st.get("key")),
                        "station_name": st.get("nombre"),
                        "parameter": p["label"],
                        "key": key,
                        "value": p["latest_value"],
                        "limit": None,
                        "unit": p["unit"],
                        "times_limit": None,
                        "pct_over_limit": None,
                        "severity": sev,
                        "kind": "sinca_icap",
                        "norm": f"SINCA ICAP {p['icap']:.0f} ({p['icap_band']})",
                        "timestamp": p["latest_ts"],
                        "icap": p["icap"],
                    })
            if p["icap"] is not None:
                stt = icap_status(p["icap"])
                if stt == "alert":
                    status = "alert"
                elif stt == "watch" and status == "ok":
                    status = "watch"
        if any(a["severity"] == "alert" for a in alerts):
            status = "alert"
        elif any(a["severity"] == "watch" for a in alerts) and status == "ok":
            status = "watch"

        latest_ts = max(p["latest_ts"] for p in params.values())
        station = {
            "id": str(st.get("key")),
            "name": re.sub(r"\s+", " ", str(st.get("nombre") or "")).strip(),
            "comuna": st.get("comuna"),
            "region": region,
            "network": st.get("red"),
            "lat": float(lat),
            "lon": float(lon),
            "status": status,
            "worst_icap": worst_icap,
            "worst_param": worst_param,
            "latest_ts": latest_ts,
            "parameters": {k: params[k] for k in PARAM_ORDER if k in params},
            "alerts": alerts,
        }
        stations.append(station)
        region_counts[region] = region_counts.get(region, 0) + 1

    # national KPIs
    pm25_means = [s["parameters"]["pm25"]["mean_24h"]
                  for s in stations
                  if "pm25" in s["parameters"] and s["parameters"]["pm25"]["mean_24h"] is not None]
    above_who = [s for s in stations
                 if "pm25" in s["parameters"]
                 and s["parameters"]["pm25"]["mean_24h"] is not None
                 and s["parameters"]["pm25"]["mean_24h"] > 15]
    worst_station = max(stations, key=lambda s: (s["worst_icap"] or -1), default=None)
    all_alerts = [a for s in stations for a in s["alerts"]]

    regions = []
    for name in sorted(region_counts):
        regions.append({"id": slug(name), "name": name, "stations": region_counts[name]})

    cities = []
    for cid, name, needle in FOCUS_CITIES:
        match = [s for s in stations if needle.lower() in s["region"].lower()]
        cities.append({
            "id": cid, "name": name, "region_match": needle,
            "stations": len(match),
            "alerts": sum(1 for s in match for a in s["alerts"] if a["severity"] == "alert"),
            "status": _worst_status(match),
        })

    return {
        "generated_utc": now_utc(),
        "source": "SINCA (MMA Chile) – calidad del aire oficial en tiempo real",
        "source_url": "https://sinca.mma.gob.cl/",
        "kpis": {
            "stations_total": len(stations),
            "stations_reporting": len(stations),
            "regions": len(regions),
            "worst_icap": worst_station["worst_icap"] if worst_station else None,
            "worst_icap_station": worst_station["name"] if worst_station else None,
            "pm25_mean_24h": round(sum(pm25_means) / len(pm25_means), 1) if pm25_means else None,
            "pm25_stations": len(pm25_means),
            "above_who_pm25": len(above_who),
            "active_alerts": sum(1 for a in all_alerts if a["severity"] == "alert"),
            "active_watch": sum(1 for a in all_alerts if a["severity"] == "watch"),
            "latest_ts": max(all_ts) if all_ts else None,
        },
        "guidelines": GUIDELINES,
        "regions": regions,
        "cities": cities,
        "stations": stations,
        "alerts": sorted(all_alerts, key=lambda a: (
            -{"alert": 2, "watch": 1}.get(a["severity"], 0),
            -(a["times_limit"] or 0))),
    }


def _unit_for(key: str, raw_unit=None) -> str:
    if key in ("pm25", "pm10"):
        return "µg/m³"
    if key == "co":
        return "ppm"
    return "ppb"


def _worst_status(stations: list[dict]) -> str:
    if not stations:
        return "nodata"
    if any(s["status"] == "alert" for s in stations):
        return "alert"
    if any(s["status"] == "watch" for s in stations):
        return "watch"
    return "ok"


def slug(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def main() -> int:
    DATA.mkdir(parents=True, exist_ok=True)
    try:
        raw = fetch_sinca()
        doc = build(raw)
        OUT_PATH.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")),
                            encoding="utf-8")
        k = doc["kpis"]
        print(f"[air] {k['stations_reporting']} estaciones, {k['regions']} regiones, "
              f"peor ICAP {k['worst_icap']} ({k['worst_icap_station']}), "
              f"{k['active_alerts']} alertas / {k['active_watch']} vigilancia, "
              f"último {k['latest_ts']} -> {OUT_PATH.relative_to(Path.cwd()) if OUT_PATH.is_relative_to(Path.cwd()) else OUT_PATH}")
        return 0
    except Exception as exc:  # keep the last good committed JSON on failure
        print(f"[air] fallo de descarga: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
