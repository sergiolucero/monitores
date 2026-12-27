#!/usr/bin/env python3
"""Motor de umbrales y anomalías para el Monitor de Agua GEMStat Chile.

Evalúa la última lectura de cada estación contra:
  1. Límites normativos chilenos (DS 53/2013 por zona, NCh 1333 riego)
  2. Líneas base históricas (percentiles DGA 2020-2025 por estación o cuenca;
     marca > media + 2σ o fuera de p05..p95)
  3. Alertas oficiales de la Red Hidrométrica DGA

Reescribe data/latest/<city>.json (agrega estado/alertas de estación + KPI de
ciudad), data/alerts.json y data/stations_geo.json.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from common import (
    DATA,
    HISTORY_DIR,
    LATEST_DIR,
    load_cities,
    now_utc,
    read_json,
    write_json,
)

SEVERITY_RANK = {"alert": 3, "watch": 2, "ok": 1, "nodata": 0}


def pct_over_limit(value, limit, limit_type=None):
    """Porcentaje de exceso (o déficit, si el límite es mínimo) sobre el límite."""
    try:
        v, l = float(value), float(limit)
    except (TypeError, ValueError):
        return None
    if l == 0:
        return None
    if limit_type in ("min", "baseline_low"):
        pct = (l - v) / abs(l) * 100
    else:
        pct = (v - l) / abs(l) * 100
    return round(pct, 2)


def compatible_units(reading_unit: str, limit_unit: str) -> bool:
    a = (reading_unit or "").lower().replace("µ", "u")
    b = (limit_unit or "").lower().replace("µ", "u")
    if not a or not b:
        return True
    for token in ("ug", "nmp", "%", "mv", "ph"):
        if token == "ph":
            continue
        if (token in a) != (token in b):
            return False
    return True


def build_limit_index(limits: list[dict]) -> dict[tuple, list[dict]]:
    idx: dict[tuple, list[dict]] = {}
    for lim in limits:
        idx.setdefault((lim["key"], lim["norm"], lim["area"]), []).append(lim)
    return idx


def applicable_limits(idx, key: str, ds53_area) -> list[dict]:
    out = []
    for (k, norm, area), entries in idx.items():
        if k != key:
            continue
        if norm.startswith("NCh"):
            out.extend(entries)
        elif norm.startswith("DS 53") and ds53_area and area == ds53_area:
            out.extend(entries)
    return out


def evaluate_reading(rd: dict, st: dict, idx, baseline: dict | None):
    """Return (severity, alert_dict) for one reading."""
    value = rd.get("value")
    if value is None:
        return "nodata", None
    key = rd.get("parameter_key")
    unit = rd.get("unit")
    censored = bool(rd.get("censored"))

    # --- 1. regulatory limits ------------------------------------------------
    best = None
    for lim in applicable_limits(idx, key, st.get("ds53_area")):
        if not compatible_units(unit, lim.get("unit")):
            continue
        hi, lo = lim.get("max"), lim.get("min")
        exceeded, times = False, None
        if hi is not None and value > hi:
            exceeded = True
            times = value / hi if hi else None
        elif lo is not None and value < lo:
            exceeded = True
            times = lo / value if value else None
        if not exceeded:
            continue
        sev = "watch" if censored else "alert"
        alert = {
            "severity": sev,
            "kind": "regulatory",
            "station_id": st["id"],
            "station_name": st["name"],
            "lat": st.get("lat"),
            "lon": st.get("lon"),
            "parameter": rd.get("parameter"),
            "parameter_key": key,
            "unit": unit,
            "value": value,
            "limit": hi if (hi is not None and value > hi) else lo,
            "limit_type": "max" if (hi is not None and value > hi) else "min",
            "norm": lim["norm"],
            "area": lim.get("area"),
            "times_limit": round(times, 2) if times else None,
            "pct_over_limit": pct_over_limit(
                value,
                hi if (hi is not None and value > hi) else lo,
                "max" if (hi is not None and value > hi) else "min",
            ),
            "timestamp": rd.get("timestamp"),
            "source": rd.get("source"),
            "censored": censored,
            "message": (
                f"{rd.get('parameter')} = {value} {unit or ''}"
                f" ({'límite de reporte' if censored else 'medido'}) vs "
                f"{lim['norm']} {'máx' if value > (hi or 0) else 'mín'} "
                f"{hi if hi is not None and value > hi else lo} {lim.get('unit') or ''}"
            ),
        }
        rank = (SEVERITY_RANK[sev], times or 0)
        if best is None or rank > best[0]:
            best = (rank, sev, alert)
    if best is not None:
        return best[1], best[2]

    # official DGA hydrometric alert flag
    if rd.get("hydrometric_alert"):
        return "alert", {
            "severity": "alert",
            "kind": "hydrometric_alert",
            "station_id": st["id"],
            "station_name": st["name"],
            "lat": st.get("lat"),
            "lon": st.get("lon"),
            "parameter": rd.get("parameter"),
            "parameter_key": key,
            "unit": unit,
            "value": value,
            "limit": rd.get("alert_code"),
            "limit_type": "alert_threshold",
            "norm": "capa de alertas DGA Red Hidrométrica",
            "times_limit": None,
            "pct_over_limit": pct_over_limit(value, rd.get("alert_code"), "max"),
            "timestamp": rd.get("timestamp"),
            "source": rd.get("source"),
            "message": (f"Alerta hidrométrica DGA activa en {st['name']} "
                        f"({rd.get('parameter')} = {value} {unit or ''}, "
                        f"índice de alerta {rd.get('alert_index')})"),
        }

    # --- 2. historical anomaly ----------------------------------------------
    base = None
    if baseline:
        base = ((baseline.get("by_station") or {}).get(str(st["id"]), {})
                .get(key))
        if base is None:
            param = (baseline.get("parameters") or {}).get(key) or {}
            base = param.get("dga")
    if base and value is not None:
        mean, sd = base.get("mean"), base.get("sd")
        p05, p95 = base.get("p05"), base.get("p95")
        hi = (mean + 2 * sd) if (mean is not None and sd) else p95
        lo = (mean - 2 * sd) if (mean is not None and sd) else p05
        if hi is not None and value > hi:
            return "watch", {
                "severity": "watch",
                "kind": "anomaly",
                "station_id": st["id"],
                "station_name": st["name"],
                "lat": st.get("lat"), "lon": st.get("lon"),
                "parameter": rd.get("parameter"), "parameter_key": key,
                "unit": unit, "value": value, "limit": round(hi, 4),
                "limit_type": "baseline_high", "norm": "línea base DGA 2020-2025",
                "times_limit": round(value / hi, 2) if hi else None,
                "pct_over_limit": pct_over_limit(value, hi, "max"),
                "timestamp": rd.get("timestamp"), "source": rd.get("source"),
                "message": (f"{rd.get('parameter')} = {value} {unit or ''} "
                            f"sobre la banda histórica (media+2σ / p95 = {round(hi, 4)})"),
            }
        if lo is not None and value < lo:
            return "watch", {
                "severity": "watch",
                "kind": "anomaly",
                "station_id": st["id"],
                "station_name": st["name"],
                "lat": st.get("lat"), "lon": st.get("lon"),
                "parameter": rd.get("parameter"), "parameter_key": key,
                "unit": unit, "value": value, "limit": round(lo, 4),
                "limit_type": "baseline_low", "norm": "línea base DGA 2020-2025",
                "times_limit": round(lo / value, 2) if value else None,
                "pct_over_limit": pct_over_limit(value, lo, "min"),
                "timestamp": rd.get("timestamp"), "source": rd.get("source"),
                "message": (f"{rd.get('parameter')} = {value} {unit or ''} "
                            f"bajo la banda histórica (media-2σ / p05 = {round(lo, 4)})"),
            }
    return "ok", None


def evaluate_city(doc: dict, idx, baseline: dict) -> tuple[dict, list[dict]]:
    city = doc["city"]
    stations = doc.get("stations", [])

    # Hora de referencia: lectura de laboratorio/sensor no histórica más nueva
    # (las marcas de tiempo hidrométricas son "ahora" y ocultarían un registro
    # de laboratorio desactualizado).
    ref_ts = None
    hydro_ts = None
    for st in stations:
        for rd in st.get("readings") or []:
            ts = rd.get("timestamp")
            if not ts:
                continue
            if rd.get("source") == "live_dga_hidrometrica":
                if hydro_ts is None or ts > hydro_ts:
                    hydro_ts = ts
            elif not rd.get("historical"):
                if ref_ts is None or ts > ref_ts:
                    ref_ts = ts
    if ref_ts is None:
        ref_ts = hydro_ts
    ref_dt = None
    if ref_ts:
        try:
            ref_dt = datetime.fromisoformat(ref_ts.replace("Z", "+00:00"))
        except ValueError:
            ref_dt = None
    stale_cutoff = ((ref_dt - timedelta(days=30)).isoformat(timespec="seconds")
                    if ref_dt else None)
    active_cutoff = ((ref_dt - timedelta(days=3)).isoformat(timespec="seconds")
                     if ref_dt else None)

    alerts: list[dict] = []
    all_alerts: list[dict] = []
    counts = {"alert": 0, "watch": 0, "ok": 0, "stale": 0, "nodata": 0}
    live_n = lab_n = 0
    latest_ts = None

    for st in stations:
        readings = st.get("readings") or []
        st_alerts: list[dict] = []
        worst = "nodata"
        if readings:
            worst = "stale"
            for rd in readings:
                sev, alert = evaluate_reading(rd, st, idx, baseline)
                ts = rd.get("timestamp")
                is_hydro = rd.get("source") == "live_dga_hidrometrica"
                stale = False
                if is_hydro:
                    stale = bool(hydro_ts and ts and ts < (
                        (datetime.fromisoformat(hydro_ts.replace("Z", "+00:00"))
                         - timedelta(days=2)).isoformat(timespec="seconds")))
                elif stale_cutoff and ts:
                    stale = ts < stale_cutoff
                elif stale_cutoff and not ts:
                    stale = True
                rd["status"] = sev
                rd["stale"] = stale
                if sev in ("alert", "watch") and alert:
                    alert["stale"] = stale
                    alert["city"] = city.get("id")
                    st_alerts.append(alert)
                    all_alerts.append(alert)
                if not stale:
                    if SEVERITY_RANK.get(sev, 0) > SEVERITY_RANK.get(worst, 0) or worst == "stale":
                        worst = sev
            st_alerts.sort(key=lambda a: (
                a["stale"], -SEVERITY_RANK[a["severity"]],
                -(a.get("times_limit") or 0)), reverse=False)
            st["n_alerts"] = sum(1 for a in st_alerts
                                 if a["severity"] == "alert" and not a["stale"])
            st["n_watch"] = sum(1 for a in st_alerts
                                if a["severity"] == "watch" and not a["stale"])
            st["alerts"] = st_alerts[:6]
        else:
            st["n_alerts"] = 0
            st["n_watch"] = 0
            st["alerts"] = []
        st["status"] = worst if readings else "nodata"
        counts[st["status"]] = counts.get(st["status"], 0) + 1
        ts = st.get("latest_ts")
        if ts and (latest_ts is None or ts > latest_ts):
            latest_ts = ts
        if st["status"] in ("nodata", "stale"):
            continue
        if st.get("has", {}).get("sensor") or any(
                r.get("source") == "live_dga_hidrometrica" for r in readings):
            live_n += 1
        elif any(r.get("source") == "gemstat_validated" for r in readings):
            lab_n += 1

    def is_active(a):
        if a.get("stale"):
            return False
        if a.get("kind") == "hydrometric_alert":
            return True
        ts = a.get("timestamp")
        return bool(ts and active_cutoff and ts >= active_cutoff)

    fresh = [a for a in all_alerts if not a.get("stale")]
    active_alerts = [a for a in fresh
                     if a["severity"] == "alert" and is_active(a)]
    active_watch = [a for a in fresh
                    if a["severity"] == "watch" and is_active(a)]
    fresh.sort(key=lambda a: (SEVERITY_RANK[a["severity"]],
                              1 if is_active(a) else 0,
                              a.get("times_limit") or 0,
                              a.get("timestamp") or ""), reverse=True)

    if active_alerts:
        status = "alert"
    elif active_watch:
        status = "watch"
    elif counts["ok"]:
        status = "ok"
    elif counts["stale"]:
        status = "stale"
    else:
        status = "nodata"

    station_status = {}
    for st in stations:
        station_status[st["status"]] = station_status.get(st["status"], 0) + 1

    doc["kpis"] = {
        "basin_status": status,
        "active_alerts": len(active_alerts),
        "active_watch": len(active_watch),
        "total_flags": len(fresh),
        "stations_total": len(stations),
        "stations_live": live_n,
        "stations_lab": lab_n,
        "stations_by_status": station_status,
        "last_reading_ts": latest_ts,
        "reference_ts": ref_ts,
        "active_window_start": active_cutoff,
        "stale_cutoff": stale_cutoff,
        "updated_utc": now_utc(),
        "focus_parameters": city.get("focus", []),
    }
    doc["alerts"] = fresh[:80]
    doc["alerts_total"] = len(fresh)
    doc["alerts_stale"] = len(all_alerts) - len(fresh)
    return doc, all_alerts


def main() -> int:
    registry = load_cities()
    standards = read_json(DATA / "standards.json", {"limits": []})
    baseline = read_json(HISTORY_DIR / "baseline_stats.json", {})
    idx = build_limit_index(standards.get("limits", []))

    summary = {
        "generated_utc": now_utc(),
        "cities": {},
        "alerts": [],
        "recent_exceedances": read_json(
            HISTORY_DIR / "recent_exceedances.json", {"items": []}),
    }
    docs = []
    for city in registry["cities"]:
        path = LATEST_DIR / f"{city['id']}.json"
        doc = read_json(path)
        if not doc:
            print(f"[alerts] se omite {city['id']}: sin datos latest")
            continue
        doc, alerts = evaluate_city(doc, idx, baseline)
        write_json(path, doc)
        docs.append(doc)
        summary["cities"][city["id"]] = doc["kpis"]
        summary["alerts"].extend(alerts[:40])
        k = doc["kpis"]
        print(f"[alerts] {city['id']}: estado={k['basin_status']} "
              f"active={k['active_alerts']} watch={k['active_watch']} "
              f"stations={k['stations_total']} live={k['stations_live']}")

    summary["alerts"].sort(
        key=lambda a: (SEVERITY_RANK[a["severity"]],
                       a.get("times_limit") or 0), reverse=True)
    summary["alerts"] = summary["alerts"][:150]
    write_json(DATA / "alerts.json", summary)

    # refresh GeoJSON statuses
    from build_static_data import build_geojson
    all_docs = []
    for city in registry["cities"]:
        existing = read_json(LATEST_DIR / f"{city['id']}.json")
        if existing:
            all_docs.append(existing)
    write_json(DATA / "stations_geo.json", build_geojson(all_docs))
    print("[alerts] se escribió data/alerts.json y se refrescó data/stations_geo.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
