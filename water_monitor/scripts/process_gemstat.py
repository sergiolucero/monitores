#!/usr/bin/env python3
"""Procesa una exportación CSV de GEMStat hacia data/history/gemstat_baseline.json.

GEMStat (gemstat.org/data) requires a free login for the Data Portal and its
custom data request; there is no anonymous API (see SOURCES.md). This script
therefore consumes a CSV export you download manually and place at:

    data/raw/gemstat_chl.csv

It auto-detects common GEMStat export column names (station, parameter,
value, unit, date, country/station code) and computes percentile bands per
parameter for Chilean stations. The monthly workflow runs it only if the file
exists; otherwise the DGA 2020-2025 + SMA 2026 baseline is used unchanged.
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from common import (
    DATA,
    HISTORY_DIR,
    canonical_param,
    now_utc,
    write_json,
)

COLUMN_ALIASES = {
    "station": ["station", "station_name", "stationname", "nombre", "site"],
    "station_id": ["station_id", "stationid", "gemstat_id", "codigo", "code"],
    "parameter": ["parameter", "parameter_name", "variable", "parametro"],
    "value": ["value", "result", "valor", "mean", "measurement"],
    "unit": ["unit", "units", "unidad"],
    "date": ["date", "datetime", "sample_date", "fecha", "time"],
    "country": ["country", "country_name", "pais"],
}


def pick_columns(fieldnames: list[str]) -> dict[str, str]:
    lower = {f.strip().lower(): f for f in fieldnames if f}
    mapping = {}
    for key, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            if alias in lower:
                mapping[key] = lower[alias]
                break
    return mapping


def percentile(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return float("nan")
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    k = (len(sorted_vals) - 1) * p
    f = int(k)
    c = min(f + 1, len(sorted_vals) - 1)
    return sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default=str(DATA / "raw" / "gemstat_chl.csv"))
    parser.add_argument("--output",
                        default=str(HISTORY_DIR / "gemstat_baseline.json"))
    args = parser.parse_args()

    src = Path(args.input)
    if not src.exists():
        print(f"[gemstat] {src} no encontrado — se omite. El portal de GEMStat requiere "
              "a login; download the Chile (CHL) export and re-run.")
        return 0

    grouped: dict[str, dict[str, list[float]]] = {}
    labels: dict[str, str] = {}
    stations: set[str] = set()
    with src.open(encoding="utf-8-sig", newline="") as fh:
        sample = fh.read(4096)
        fh.seek(0)
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        reader = csv.DictReader(fh, dialect=dialect)
        cols = pick_columns(reader.fieldnames or [])
        if "parameter" not in cols or "value" not in cols:
            print(f"[gemstat] no se pudieron detectar las columnas de parámetro/valor en "
                  f"{reader.fieldnames}", file=sys.stderr)
            return 1
        for row in reader:
            if cols.get("country"):
                country = (row.get(cols["country"]) or "").lower()
                if country and "chile" not in country and country not in ("chl", "cl"):
                    continue
            raw_val = (row.get(cols["value"]) or "").strip().replace(",", ".")
            try:
                val = float(raw_val)
            except ValueError:
                continue
            param = (row.get(cols["parameter"]) or "").strip()
            if not param:
                continue
            unit = (row.get(cols["unit"]) or "").strip() if cols.get("unit") else ""
            key = canonical_param(param)
            labels.setdefault(key, param)
            grouped.setdefault(key, {}).setdefault(unit, []).append(val)
            if cols.get("station_id"):
                sid = (row.get(cols["station_id"]) or "").strip()
                if sid:
                    stations.add(sid)

    parameters = {}
    for key, by_unit in grouped.items():
        unit, vals = max(by_unit.items(), key=lambda kv: len(kv[1]))
        vals.sort()
        n = len(vals)
        mean = sum(vals) / n
        var = sum((v - mean) ** 2 for v in vals) / n
        parameters[key] = {
            "label": labels.get(key, key),
            "unit": unit,
            "n": n,
            "p05": round(percentile(vals, 0.05), 5),
            "p25": round(percentile(vals, 0.25), 5),
            "p50": round(percentile(vals, 0.50), 5),
            "p75": round(percentile(vals, 0.75), 5),
            "p95": round(percentile(vals, 0.95), 5),
            "mean": round(mean, 5),
            "sd": round(var ** 0.5, 5),
        }

    doc = {
        "generated_utc": now_utc(),
        "source_file": src.name,
        "sources": ["GEMStat (UNEP GEMS/Water) Chilean stations, manual export"],
        "stations_seen": len(stations),
        "parameters": parameters,
    }
    out = Path(args.output)
    write_json(out, doc)
    print(f"[gemstat] {len(parameters)} parámetros de {len(stations)} estaciones "
          f"-> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
