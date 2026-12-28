#!/usr/bin/env python3
"""Genera test/idea4/data/event.json para la reproducción animada del episodio
Los Bronces / Estero San Francisco (ventana 25 nov – 20 dic 2026).

Fuente: data/santiago.duckdb (tablas wq_sma_2026, wq_event_summary) y
water_monitor/data/hydrology.json (cadena de estaciones).
Uso: python test/idea4/build_event_data.py
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "water_monitor" / "scripts"))
from common import canonical_param, norm_name  # noqa: E402

try:
    import duckdb
except ImportError:
    duckdb = None

DUCKDB_PATH = ROOT / "water_monitor" / "data" / "santiago.duckdb"
HYDRO = ROOT / "water_monitor" / "data" / "hydrology.json"
OUT = Path(__file__).resolve().parent / "data" / "event.json"
OUT.parent.mkdir(parents=True, exist_ok=True)

EVENT_START = "2026-11-25"
EVENT_END = "2026-12-20"
BASELINE_START = "2026-09-01"
BASELINE_END = "2026-11-24"

PARAM_ORDER = [
    "Cobre Total", "Manganeso Total", "Cobre Disuelto", "Manganeso Disuelto",
    "Hierro Total", "Arsénico Total", "Zinc Total", "Sulfato",
    "pH (laboratorio)", "pH (terreno)", "Oxígeno Disuelto",
    "Conductividad Eléctrica (terreno)", "Sólidos Disueltos Totales (laboratorio)",
]
PARAM_LABEL = {
    "cobre total": "Cobre total", "manganeso total": "Manganeso total",
    "cobre disuelto": "Cobre disuelto", "manganeso disuelto": "Manganeso disuelto",
    "hierro total": "Hierro total", "arsenico total": "Arsénico total",
    "zinc total": "Zinc total", "sulfato": "Sulfato", "ph": "pH",
    "oxigeno disuelto": "Oxígeno disuelto",
    "conductividad especifica": "Conductividad específica",
    "solidos disueltos totales": "Sólidos disueltos totales",
}


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def main() -> int:
    if duckdb is None or not DUCKDB_PATH.exists():
        print("[idea4] ERROR: falta duckdb o data/santiago.duckdb")
        return 1
    con = duckdb.connect(str(DUCKDB_PATH), read_only=True)

    def rows(sql: str) -> list[dict]:
        rel = con.sql(sql)
        cols = [c if isinstance(c, str) else c[0] for c in rel.columns]
        return [dict(zip(cols, r)) for r in rel.fetchall()]

    start_row = rows("SELECT min(fecha) AS d FROM wq_sma_2026")[0]
    DATA_START = str(start_row["d"])[:10] if start_row and start_row["d"] is not None else "2026-01-09"

    all_sma = rows(f"""
        SELECT codigo, punto, max(lat) AS lat, max(lon) AS lon, count(*) AS n
        FROM wq_sma_2026
        WHERE fecha BETWEEN DATE '{DATA_START}' AND DATE '{EVENT_END}'
        GROUP BY 1,2 ORDER BY n DESC
    """)
    stations = []
    station_map = {}
    for r in all_sma:
        sid = str(r["codigo"])
        st = {
            "id": sid, "name": r["punto"] or sid,
            "lat": float(r["lat"]) if r["lat"] is not None else None,
            "lon": float(r["lon"]) if r["lon"] is not None else None,
            "n": int(r["n"]),
        }
        stations.append(st)
        station_map[sid] = st

    raw = rows(f"""
        SELECT codigo, punto, fecha, hora, parametro, unidad,
               TRY_CAST(valor AS DOUBLE) AS v, COALESCE(bajo_ld, 0) AS censored
        FROM wq_sma_2026
        WHERE fecha BETWEEN DATE '{DATA_START}' AND DATE '{EVENT_END}'
          AND TRY_CAST(valor AS DOUBLE) IS NOT NULL
        ORDER BY codigo, parametro, fecha, hora
    """)
    wanted = {norm_name(p) for p in PARAM_ORDER}
    grouped: dict[tuple[str, str], dict] = {}
    param_meta: dict[str, dict] = {}
    for r in raw:
        pname = (r["parametro"] or "").strip()
        if norm_name(pname) not in wanted:
            continue
        key = canonical_param(pname)
        unit = (r["unidad"] or "").strip()
        sid = str(r["codigo"])
        ts = f"{r['fecha']}T{(str(r['hora'])[:8] if r['hora'] else '00:00:00')}"
        skey = (sid, pname)
        entry = grouped.setdefault(skey, {
            "station_id": sid, "param_key": key, "parameter": pname,
            "label": PARAM_LABEL.get(key, pname), "unit": unit,
            "points": [],
        })
        entry["points"].append([ts, float(r["v"]), 1 if r["censored"] else 0])
        meta = param_meta.setdefault(key, {
            "key": key, "label": PARAM_LABEL.get(key, pname), "unit": unit,
            "parameters": [], "n_points": 0,
        })
        if pname not in meta["parameters"]:
            meta["parameters"].append(pname)
        meta["n_points"] += 1

    series = list(grouped.values())
    for s in series:
        s["points"].sort(key=lambda p: p[0])
    series.sort(key=lambda s: (s["label"], s["station_id"]))

    # hitos del episodio (los hitos de evento usan solo la ventana del evento)
    event_raw = [r for r in raw if str(r["fecha"]) >= EVENT_START]
    milestones = [
        {
            "date": DATA_START, "label": "Inicio de la serie 2026",
            "detail": f"Primer registro SMA 2026 disponible en wq_sma_2026; contexto pre-evento hasta {BASELINE_END}.",
        },
        {
            "date": EVENT_START, "label": "Inicio ventana del evento",
            "detail": f"Registro de fiscalización SMA ({EVENT_START} → {EVENT_END}).",
        },
    ]
    cu_rows = [r for r in event_raw if (r["parametro"] or "").strip().lower() == "cobre total" and r["v"] is not None]
    mn_rows = [r for r in event_raw if (r["parametro"] or "").strip().lower() == "manganeso total" and r["v"] is not None]
    ph_rows = [r for r in event_raw if norm_name(r["parametro"] or "") in ("ph laboratorio", "ph terreno") and r["v"] is not None]

    def first_over(rs, limit):
        ov = [r for r in rs if float(r["v"]) > limit]
        if not ov:
            return None
        return min(ov, key=lambda r: (str(r["fecha"]), str(r["hora"] or "")))

    def peak(rs):
        return max(rs, key=lambda r: float(r["v"])) if rs else None

    pre_cu_rows = [r for r in raw if str(r["fecha"]) < EVENT_START and (r["parametro"] or "").strip().lower() == "cobre total" and r["v"] is not None]
    pcu_pre = peak(pre_cu_rows)
    if pcu_pre:
        milestones.append({
            "date": str(pcu_pre["fecha"]),
            "label": "Máximo pre-evento de cobre total",
            "detail": f"{pcu_pre['punto']}: {pcu_pre['v']} mg/L ({float(pcu_pre['v'])/0.2:.0f}× NCh 1333)",
        })
    fo = first_over(cu_rows, 0.2)
    if fo:
        milestones.append({
            "date": str(fo["fecha"]),
            "label": "Primera superación de cobre (NCh 1333)",
            "detail": f"{fo['punto']}: {fo['v']} mg/L > 0.2 mg/L",
        })
    pcu = peak(cu_rows)
    if pcu:
        milestones.append({
            "date": str(pcu["fecha"]),
            "label": "Pico de cobre total",
            "detail": f"{pcu['punto']}: {pcu['v']} mg/L ({float(pcu['v'])/0.2:.0f}× NCh 1333)",
        })
    pmn = peak(mn_rows)
    if pmn:
        milestones.append({
            "date": str(pmn["fecha"]),
            "label": "Pico de manganeso total",
            "detail": f"{pmn['punto']}: {pmn['v']} mg/L",
        })
    if ph_rows:
        low = min(ph_rows, key=lambda r: float(r["v"]))
        milestones.append({
            "date": str(low["fecha"]),
            "label": "pH mínimo registrado",
            "detail": f"{low['punto']}: pH {low['v']}",
        })
    # nuevos informes SMA (muestreos) como hitos de fiscalización
    rep_rows = rows(f"""
        SELECT fecha, min(informe) AS informe, count(*) AS n
        FROM wq_sma_2026
        WHERE fecha BETWEEN DATE '{EVENT_START}' AND DATE '{EVENT_END}'
          AND informe IS NOT NULL AND trim(informe) <> ''
        GROUP BY fecha ORDER BY fecha
    """)
    seen_reports = set()
    for r in rep_rows:
        rep = str(r["informe"])
        if rep in seen_reports:
            continue
        seen_reports.add(rep)
        if len(seen_reports) <= 6:
            milestones.append({
                "date": str(r["fecha"]), "label": f"Informe SMA {rep}",
                "detail": f"{r['n']} determinaciones en la fecha",
            })
    milestones.append({
        "date": EVENT_END, "label": "Fin ventana del evento",
        "detail": "Última fecha de la instantánea curada.",
    })
    milestones.sort(key=lambda m: m["date"])

    summaries = []
    for r in rows("SELECT * FROM wq_event_summary ORDER BY parametro"):
        key = canonical_param(r["parametro"] or "")
        if key in param_meta:
            summaries.append({
                "key": key, "parameter": r["parametro"], "unit": r["unidad"],
                "n_pre": r["n_pre"], "median_pre": r["median_pre"],
                "n_event": r["n_event"], "median_event": r["median_event"],
                "max_event": r["max_event"],
                "pct_censored_event": r["pct_censored_event"],
            })

    coverage = {
        "pre_points": sum(1 for s in series for pt in s["points"] if str(pt[0])[:10] < EVENT_START),
        "event_points": sum(1 for s in series for pt in s["points"] if str(pt[0])[:10] >= EVENT_START),
        "pre_stations": len({s["station_id"] for s in series if any(str(pt[0])[:10] < EVENT_START for pt in s["points"])}),
        "event_stations": len({s["station_id"] for s in series if any(str(pt[0])[:10] >= EVENT_START for pt in s["points"])}),
    }
    hydro = json.loads(HYDRO.read_text(encoding="utf-8")) if HYDRO.exists() else {}
    doc = {
        "generated_utc": now_utc(),
        "title": "Episodio Los Bronces / Estero San Francisco — noviembre–diciembre 2026",
        "event_window": {"start": EVENT_START, "end": EVENT_END},
        "baseline_window": {"start": BASELINE_START, "end": BASELINE_END},
        "series_window": {"start": DATA_START, "end": EVENT_END},
        "coverage": coverage,
        "source": "Registro curado Mapocho, tabla wq_sma_2026 (Zenodo 10.5281/zenodo.25573961, CC-BY-4.0)",
        "notes": [
            "La serie incluye todas las mediciones SMA 2026 disponibles de los parámetros seleccionados, desde el primer registro (2026-01-09) hasta la ventana del evento; la ventana pre-evento del resumen es 2026-09-01 a 2026-11-24.",
            "Cada punto es una determinación de laboratorio; los valores con censored=1 son límites de reporte (bajo_ld).",
            "Solo 5 puntos SMA tienen coordenadas en la tabla original; el resto se muestra en tablas/gráficos.",
            "Los hitos de informe SMA se derivan del campo informe de wq_sma_2026; no reemplazan la ficha oficial de fiscalización.",
        ],
        "parameters": sorted(param_meta.values(), key=lambda p: (
            PARAM_ORDER.index(next((x for x in PARAM_ORDER if canonical_param(x) == p["key"]), ""))
            if any(canonical_param(x) == p["key"] for x in PARAM_ORDER) else 99,
            p["label"])),
        "stations": stations,
        "series": series,
        "summaries": summaries,
        "milestones": milestones,
        "chain": hydro.get("chain", []),
        "substances": hydro.get("substances", []),
    }
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")),
                   encoding="utf-8")
    print(f"[idea4] {len(series)} series, {len(stations)} estaciones, "
          f"{len(milestones)} hitos, {doc['coverage']['pre_points']} puntos pre-evento + "
          f"{doc['coverage']['event_points']} del evento -> {OUT.relative_to(ROOT)} "
          f"({OUT.stat().st_size/1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
