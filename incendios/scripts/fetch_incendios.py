#!/usr/bin/env python3
"""Monitor de incendios forestales de Chile.

Fuentes oficiales / abiertas:
  * CONAF GEPRIF (ArcGIS): incendios_base (temporada en curso), Boton_Rojo
    (pronóstico de Botón Rojo) y riesgo_dissolve_point (pronóstico de riesgo).
  * NASA FIRMS: focos de calor VIIRS NOAA-20 (South America 24 h y 7 días),
    archivos CSV abiertos sin API key.

Escribe incendios/data/incendios.json.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "incendios" / "data"
UA = "openwaq-incendios-monitor/1.0 (static dashboard; public open data)"
TIMEOUT = 90

CONAF_BASE = "https://services5.arcgis.com/A1ELWse9bRAi2JiV/arcgis/rest/services"
CONAF_INCENDIOS = f"{CONAF_BASE}/incendios_base/FeatureServer/0/query"
CONAF_BOTON_ROJO = f"{CONAF_BASE}/Boton_Rojo/FeatureServer/0/query"
CONAF_RIESGO = f"{CONAF_BASE}/riesgo_dissolve_point/FeatureServer/0/query"
CONAF_REGIONES = f"{CONAF_BASE}/Regiones/FeatureServer/0/query"

FIRMS_BASE = "https://firms.modaps.eosdis.nasa.gov/data/active_fire/noaa-20-viirs-c2/csv"
FIRMS_7D = f"{FIRMS_BASE}/J1_VIIRS_C2_South_America_7d.csv"
FIRMS_24H = f"{FIRMS_BASE}/J1_VIIRS_C2_South_America_24h.csv"

REGION_BY_ORDER = {
    1: "Arica y Parinacota",
    2: "Tarapacá",
    3: "Antofagasta",
    4: "Atacama",
    5: "Coquimbo",
    6: "Valparaíso",
    7: "Metropolitana",
    8: "O'Higgins",
    9: "Maule",
    10: "Ñuble",
    11: "Biobío",
    12: "La Araucanía",
    13: "Los Ríos",
    14: "Los Lagos",
    15: "Aysén",
    16: "Magallanes",
}
REGION_ALIASES = {
    "aysen": "Aysén",
    "aysen del general carlos ibanez del campo": "Aysén",
    "magallanes y de la antartica chilena": "Magallanes",
    "magallanes": "Magallanes",
    "metropolitana de santiago": "Metropolitana",
    "region metropolitana": "Metropolitana",
    "metropolitana": "Metropolitana",
    "libertador general bernardo o higgins": "O'Higgins",
    "o higgins": "O'Higgins",
    "o'higgins": "O'Higgins",
    "bio bio": "Biobío",
    "biobio": "Biobío",
    "la araucania": "La Araucanía",
    "araucania": "La Araucanía",
    "nuble": "Ñuble",
    "los rios": "Los Ríos",
    "los lagos": "Los Lagos",
    "arica y parinacota": "Arica y Parinacota",
    "tarapaca": "Tarapacá",
    "antofagasta": "Antofagasta",
    "atacama": "Atacama",
    "coquimbo": "Coquimbo",
    "valparaiso": "Valparaíso",
    "maule": "Maule",
}

RISK_NAMES = {0: "Nulo", 1: "Bajo", 2: "Medio", 3: "Alto", 4: "Muy alto"}


def strip_accents(s: str) -> str:
    import unicodedata
    return "".join(
        c for c in unicodedata.normalize("NFKD", str(s or ""))
        if not unicodedata.combining(c)
    )


def canon_region(name: str) -> str:
    s = strip_accents(name).lower().strip()
    s = " ".join(s.replace("_", " ").split())
    if s in REGION_ALIASES:
        return REGION_ALIASES[s]
    for key, value in REGION_ALIASES.items():
        if key and (key in s or s in key):
            return value
    # fallback: title-case original
    return str(name or "").strip()


def get_json(url: str, params: dict, attempts: int = 4) -> dict:
    last = None
    for attempt in range(attempts):
        try:
            r = requests.get(url, params=params, timeout=TIMEOUT, headers={"User-Agent": UA})
            r.raise_for_status()
            return r.json()
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < attempts - 1:
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Fallo consultando {url}: {last}")


def get_text(url: str, attempts: int = 4) -> str:
    last = None
    for attempt in range(attempts):
        try:
            r = requests.get(url, timeout=TIMEOUT, headers={"User-Agent": UA})
            r.raise_for_status()
            return r.text
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < attempts - 1:
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Fallo descargando {url}: {last}")


def arcgis_all(url: str, out_fields: str, *, where: str = "1=1", geometry: bool = False,
               out_sr: int | None = None, return_centroid: bool = False) -> list[dict]:
    feats: list[dict] = []
    offset = 0
    while True:
        params = {
            "where": where,
            "outFields": out_fields,
            "returnGeometry": "true" if geometry else "false",
            "f": "json",
            "resultOffset": offset,
            "resultRecordCount": 2000,
        }
        if out_sr:
            params["outSR"] = out_sr
        if return_centroid:
            params["returnCentroid"] = "true"
        d = get_json(url, params)
        if not isinstance(d, dict):
            raise RuntimeError(f"Respuesta ArcGIS inválida de {url}: {str(d)[:200]}")
        if d.get("error"):
            raise RuntimeError(f"Error ArcGIS de {url}: {d['error']}")
        if "features" not in d:
            raise RuntimeError(f"Respuesta ArcGIS sin 'features' de {url}: {str(d)[:200]}")
        page = d.get("features") or []
        feats.extend(page)
        if not d.get("exceededTransferLimit") or not page:
            break
        offset += len(page)
    return feats


def fmt_date_ms(ms: int | None) -> str | None:
    if not ms:
        return None
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime("%Y-%m-%d")


def fmt_dt_ms(ms: int | None) -> str | None:
    if not ms:
        return None
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def point_in_ring(lon: float, lat: float, ring: list) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if ((yi > lat) != (yj > lat)) and (
            lon < (xj - xi) * (lat - yi) / (yj - yi + 1e-12) + xi
        ):
            inside = not inside
        j = i
    return inside


def build_region_index():
    """Devuelve (regiones, index) para atribuir puntos FIRMS a regiones."""
    d = get_json(CONAF_REGIONES, {
        "where": "1=1",
        "outFields": "nom_minrel,reg_saff,reg_order",
        "outSR": 4326,
        "f": "geojson",
        "maxAllowableOffset": 0.002,
    })
    regiones = []
    for ft in d.get("features", []):
        props = ft.get("properties") or {}
        geom = ft.get("geometry") or {}
        order = int(props.get("reg_order") or 0)
        name = REGION_BY_ORDER.get(order) or canon_region(props.get("reg_saff") or props.get("nom_minrel"))
        polys = []
        if geom.get("type") == "Polygon":
            polys = [geom.get("coordinates") or []]
        elif geom.get("type") == "MultiPolygon":
            polys = geom.get("coordinates") or []
        # guardar solo anillos exteriores (el primero de cada polígono)
        rings = [p[0] for p in polys if p and p[0]]
        regiones.append({"name": name, "order": order, "rings": rings})
    regiones.sort(key=lambda r: r["order"])
    return regiones


def region_for_point(lon: float, lat: float, regiones: list[dict]) -> str | None:
    for reg in regiones:
        for ring in reg["rings"]:
            if point_in_ring(lon, lat, ring):
                return reg["name"]
    return None


def load_conaf_fires() -> tuple[list[dict], dict]:
    fields = (
        "id,nombre,estado,num_reg,reg_id,f_inicio,f_control,f_extincion,sup_total,lat,lon,"
        "ambito,snaspe,comuna,provincia,region,reg_order,nom_order"
    )
    feats: list[dict] = []
    for attempt in range(3):
        feats = arcgis_all(CONAF_INCENDIOS, fields)
        if feats:
            break
        if attempt < 2:
            print("  aviso: incendios CONAF devolvió 0 registros; reintentando en 5 s…", flush=True)
            time.sleep(5)
    fires = []
    for ft in feats:
        a = ft.get("attributes") or {}
        lat, lon = a.get("lat"), a.get("lon")
        ha = a.get("sup_total")
        fires.append({
            "id": a.get("id"),
            "nombre": (a.get("nombre") or "Sin nombre").strip(),
            "estado": (a.get("estado") or "Sin estado").strip(),
            "region": canon_region(a.get("region") or ""),
            "comuna": (a.get("comuna") or "").strip(),
            "provincia": (a.get("provincia") or "").strip(),
            "lat": round(float(lat), 5) if lat is not None else None,
            "lon": round(float(lon), 5) if lon is not None else None,
            "ha": round(float(ha or 0), 2),
            "inicio": fmt_date_ms(a.get("f_inicio")),
            "control": fmt_date_ms(a.get("f_control")),
            "extincion": fmt_date_ms(a.get("f_extincion")),
            "ambito": (a.get("ambito") or "").strip() or None,
            "snaspe": (a.get("snaspe") or "").strip() or None,
            "started_ms": a.get("f_inicio") or 0,
        })

    dates = [f["inicio"] for f in fires if f.get("inicio")]
    start = min(dates) if dates else None
    end = max(dates) if dates else None
    season = None
    if start:
        y, m = int(start[:4]), int(start[5:7])
        season = f"{y}-{y + 1}" if m >= 7 else f"{y - 1}-{y}"

    status_counter = Counter(f["estado"] for f in fires)
    ambito_counter = Counter(f["ambito"] or "Sin dato" for f in fires)
    region_rows = []
    for region, group in sorted(
        ((r, [f for f in fires if f["region"] == r]) for r in set(f["region"] for f in fires)),
        key=lambda x: (-len(x[1]), x[0]),
    ):
        region_rows.append({
            "region": region,
            "fires": len(group),
            "ha": round(sum(f["ha"] for f in group), 1),
            "en_combate": sum(1 for f in group if f["estado"] == "En combate"),
            "controlado": sum(1 for f in group if f["estado"] == "Controlado"),
            "extinguido": sum(1 for f in group if f["estado"] == "Extinguido"),
            "communes": len(set(f["comuna"] for f in group if f["comuna"])),
        })

    by_month = defaultdict(lambda: {"fires": 0, "ha": 0.0})
    for f in fires:
        if not f.get("inicio"):
            continue
        key = f["inicio"][:7]
        by_month[key]["fires"] += 1
        by_month[key]["ha"] += f["ha"]
    month_rows = [
        {"month": k, "fires": v["fires"], "ha": round(v["ha"], 1)}
        for k, v in sorted(by_month.items())
    ]

    com_counter: dict[tuple[str, str], dict] = {}
    for f in fires:
        key = (f["region"], f["comuna"] or "Sin comuna")
        row = com_counter.setdefault(key, {"region": f["region"], "comuna": f["comuna"] or "Sin comuna", "fires": 0, "ha": 0.0})
        row["fires"] += 1
        row["ha"] += f["ha"]
    top_communes = sorted(com_counter.values(), key=lambda r: (-r["fires"], -r["ha"]))[:30]
    for r in top_communes:
        r["ha"] = round(r["ha"], 1)

    top_fires = sorted(fires, key=lambda f: (-f["ha"], f["nombre"]))[:15]

    # no guardar started_ms en la salida
    clean_fires = [{k: v for k, v in f.items() if k != "started_ms"} for f in fires]
    clean_fires.sort(key=lambda f: (-f["ha"], f["inicio"] or ""))

    summary = {
        "total": {
            "fires": len(fires),
            "hectares": round(sum(f["ha"] for f in fires), 1),
            "en_combate": status_counter.get("En combate", 0),
            "controlado": status_counter.get("Controlado", 0),
            "extinguido": status_counter.get("Extinguido", 0),
            "conaf": ambito_counter.get("CONAF", 0),
            "empresa": ambito_counter.get("Empresa", 0),
            "with_coords": sum(1 for f in fires if f["lat"] is not None and f["lon"] is not None),
        },
        "season": season,
        "period": {"start": start, "end": end},
        "by_region": region_rows,
        "by_status": [{"estado": k, "fires": v} for k, v in status_counter.most_common()],
        "by_month": month_rows,
        "by_ambito": [{"ambito": k, "fires": v} for k, v in ambito_counter.most_common()],
        "by_commune": top_communes,
        "top_fires": top_fires,
        "fires": clean_fires,
    }
    return clean_fires, summary


def load_boton_rojo() -> dict:
    feats = arcgis_all(CONAF_BOTON_ROJO, "horas,date,reg,prov,com,SUM_br_ha")
    rows = [f.get("attributes") or {} for f in feats]
    dates = sorted(set(str(r.get("date")) for r in rows if r.get("date")))
    regions = sorted(set(canon_region(r.get("reg") or "") for r in rows))
    by_date = []
    for d in dates:
        group = [r for r in rows if str(r.get("date")) == d]
        by_date.append({
            "date": d,
            "records": len(group),
            "communes": len(set((canon_region(r.get("reg") or ""), r.get("com") or "") for r in group)),
        })
    by_region = []
    for reg in regions:
        group = [r for r in rows if canon_region(r.get("reg") or "") == reg]
        by_region.append({
            "region": reg,
            "records": len(group),
            "communes": len(set((r.get("prov") or "", r.get("com") or "") for r in group)),
            "dates": len(set(str(r.get("date")) for r in group if r.get("date"))),
            "max_horas": max((int(r.get("horas") or 0) for r in group), default=0),
        })
    by_region.sort(key=lambda r: (-r["records"], r["region"]))
    com_counter: dict[tuple[str, str], dict] = {}
    for r in rows:
        reg = canon_region(r.get("reg") or "")
        com = (r.get("com") or "Sin comuna").strip()
        key = (reg, com)
        row = com_counter.setdefault(key, {
            "region": reg, "comuna": com, "records": 0, "dates": set(), "max_horas": 0,
        })
        row["records"] += 1
        if r.get("date"):
            row["dates"].add(str(r.get("date")))
        row["max_horas"] = max(row["max_horas"], int(r.get("horas") or 0))
    top = []
    for row in com_counter.values():
        top.append({
            "region": row["region"],
            "comuna": row["comuna"],
            "records": row["records"],
            "days": len(row["dates"]),
            "max_horas": row["max_horas"],
        })
    top.sort(key=lambda r: (-r["records"], -r["days"], r["comuna"]))
    return {
        "dates": dates,
        "n_records": len(rows),
        "n_communes": len(set((canon_region(r.get("reg") or ""), r.get("com") or "") for r in rows)),
        "by_date": by_date,
        "by_region": by_region,
        "top_communes": top[:25],
    }


def load_riesgo() -> dict:
    feats = arcgis_all(CONAF_RIESGO, "risk_value,risk_name,F_reg,F_com,sup_ha")
    rows = [f.get("attributes") or {} for f in feats]
    levels = {i: {"value": i, "name": RISK_NAMES[i], "n": 0, "sup_ha": 0.0} for i in range(5)}
    region_map: dict[str, dict] = {}
    for r in rows:
        try:
            rv = int(r.get("risk_value") or 0)
        except Exception:
            rv = 0
        rv = max(0, min(4, rv))
        sup = float(r.get("sup_ha") or 0)
        reg = canon_region(r.get("F_reg") or "Sin región")
        levels[rv]["n"] += 1
        levels[rv]["sup_ha"] += sup
        row = region_map.setdefault(reg, {
            "region": reg, "n": 0, "sup_ha": 0.0,
            "nulo": 0.0, "bajo": 0.0, "medio": 0.0, "alto": 0.0, "muy_alto": 0.0,
            "n_muy_alto": 0,
        })
        row["n"] += 1
        row["sup_ha"] += sup
        key = ["nulo", "bajo", "medio", "alto", "muy_alto"][rv]
        row[key] += sup
        if rv == 4:
            row["n_muy_alto"] += 1
    by_level = []
    for i in range(5):
        lv = levels[i]
        by_level.append({
            "value": lv["value"], "name": lv["name"], "n": lv["n"],
            "sup_ha": round(lv["sup_ha"], 1),
        })
    by_region = []
    for row in region_map.values():
        row["sup_ha"] = round(row["sup_ha"], 1)
        for k in ("nulo", "bajo", "medio", "alto", "muy_alto"):
            row[k] = round(row[k], 1)
        by_region.append(row)
    by_region.sort(key=lambda r: (-r["muy_alto"], -r["alto"], r["region"]))
    return {
        "n": len(rows),
        "by_level": by_level,
        "by_region": by_region,
    }


def load_firms(regiones: list[dict]) -> dict:
    header_7 = get_text(FIRMS_7D)
    header_24 = get_text(FIRMS_24H)

    def parse_csv(text: str) -> list[dict]:
        lines = [ln for ln in text.replace("\r", "").split("\n") if ln.strip()]
        if not lines:
            return []
        header = [h.strip() for h in lines[0].split(",")]
        out = []
        for line in lines[1:]:
            parts = line.split(",")
            if len(parts) < len(header):
                continue
            row = dict(zip(header, parts))
            try:
                lat = float(row.get("latitude"))
                lon = float(row.get("longitude"))
            except Exception:
                continue
            # bbox Chile continental insular aproximado
            if not (-76.5 <= lon <= -66.0 and -56.5 <= lat <= -17.0):
                continue
            reg = region_for_point(lon, lat, regiones)
            if not reg:
                continue
            try:
                frp = float(row.get("frp") or 0)
            except Exception:
                frp = 0.0
            out.append({
                "lat": round(lat, 5),
                "lon": round(lon, 5),
                "date": row.get("acq_date") or "",
                "time": (row.get("acq_time") or "").zfill(4),
                "sat": row.get("satellite") or "N20",
                "confidence": (row.get("confidence") or "").lower(),
                "frp": round(frp, 2),
                "daynight": (row.get("daynight") or "").upper(),
                "region": reg,
            })
        return out

    pts_7 = parse_csv(header_7)
    pts_24 = parse_csv(header_24)
    key = lambda p: (p["lat"], p["lon"], p["date"], p["time"])
    recent = {key(p) for p in pts_24}
    # deduplicar 7d por coordenada+instante
    uniq = {}
    for p in pts_7:
        k = key(p)
        if k not in uniq:
            uniq[k] = p
    hotspots = list(uniq.values())
    for p in hotspots:
        p["recent"] = key(p) in recent
    hotspots.sort(key=lambda p: (p["date"], p["time"]), reverse=True)

    # métricas
    by_date = Counter(p["date"] for p in hotspots if p["date"])
    by_region = Counter(p["region"] for p in hotspots)
    by_conf = Counter(p["confidence"] or "sin dato" for p in hotspots)
    max_frp = max((p["frp"] for p in hotspots), default=0)
    sum_frp = round(sum(p["frp"] for p in hotspots), 1)

    return {
        "window_days": 7,
        "total": len(hotspots),
        "last_24h": len(pts_24),
        "max_frp": round(max_frp, 2),
        "sum_frp": sum_frp,
        "by_date": [{"date": d, "n": n} for d, n in sorted(by_date.items())],
        "by_region": [{"region": r, "n": n} for r, n in sorted(by_region.items(), key=lambda x: (-x[1], x[0]))],
        "by_confidence": [{"confidence": c, "n": n} for c, n in sorted(by_conf.items(), key=lambda x: (-x[1], x[0]))],
        "hotspots": hotspots,
    }


def write_json_if_changed(path: Path, payload: dict) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    old = None
    if path.exists():
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            old = None

    def comparable(obj):
        if isinstance(obj, dict):
            return {k: comparable(v) for k, v in obj.items() if k != "generated_utc"}
        if isinstance(obj, list):
            return [comparable(v) for v in obj]
        return obj

    if old is not None and comparable(old) == comparable(payload):
        return False
    path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return True


def previous_doc(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def main() -> int:
    DATA.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    target = DATA / "incendios.json"
    prev = previous_doc(target)
    warnings: list[str] = []

    def keep_prev(key: str, current: dict, has_data, label: str) -> dict:
        if has_data(current):
            return current
        old = prev.get(key) if isinstance(prev, dict) else None
        if isinstance(old, dict) and has_data(old):
            msg = f"{label}: la fuente devolvió 0 registros; se conserva la copia anterior."
            warnings.append(msg)
            print(f"  aviso: {msg}", flush=True)
            return old
        return current

    print("Cargando regiones CONAF…", flush=True)
    regiones = build_region_index()
    print("Cargando incendios CONAF…", flush=True)
    fires, conaf = load_conaf_fires()
    print(f"  {conaf['total']['fires']} incendios · {conaf['total']['hectares']} ha", flush=True)
    print("Cargando Botón Rojo…", flush=True)
    boton = load_boton_rojo()
    print(f"  {boton['n_records']} registros · {boton['n_communes']} comunas", flush=True)
    print("Cargando pronóstico de riesgo…", flush=True)
    riesgo = load_riesgo()
    print(f"  {riesgo['n']} puntos", flush=True)
    print("Cargando focos de calor NASA FIRMS…", flush=True)
    firms = load_firms(regiones)
    print(f"  {firms['total']} focos 7d · {firms['last_24h']} en 24h", flush=True)

    # Si una fuente responde vacía de forma anómala, conservar la última sección buena
    conaf = keep_prev("conaf", conaf, lambda c: (c.get("total") or {}).get("fires", 0) > 0, "CONAF incendios")
    boton = keep_prev("boton_rojo", boton, lambda b: (b.get("n_records") or 0) > 0, "CONAF Botón Rojo")
    riesgo = keep_prev("riesgo", riesgo, lambda r: (r.get("n") or 0) > 0, "CONAF riesgo")
    firms = keep_prev("firms", firms, lambda f: (f.get("total") or 0) > 0, "NASA FIRMS")

    payload = {
        "generated_utc": now,
        "title": "Monitor de incendios forestales · CONAF GEPRIF + NASA FIRMS",
        "sources": [
            {
                "id": "conaf_incendios",
                "name": "CONAF GEPRIF · Incendios forestales temporada en curso",
                "url": CONAF_INCENDIOS,
                "layer": "incendios_base",
                "license": "Datos abiertos CONAF (ArcGIS público)",
            },
            {
                "id": "conaf_boton_rojo",
                "name": "CONAF GEPRIF · Botón Rojo",
                "url": CONAF_BOTON_ROJO,
                "layer": "Boton_Rojo",
                "license": "Datos abiertos CONAF (ArcGIS público)",
            },
            {
                "id": "conaf_riesgo",
                "name": "CONAF GEPRIF · Pronóstico de riesgo",
                "url": CONAF_RIESGO,
                "layer": "riesgo_dissolve_point",
                "license": "Datos abiertos CONAF (ArcGIS público)",
            },
            {
                "id": "firms_viirs",
                "name": "NASA FIRMS · VIIRS NOAA-20 NRT South America (24 h y 7 días)",
                "url": FIRMS_7D,
                "license": "NASA FIRMS / LANCE (datos abiertos)",
            },
        ],
        "units": {
            "ha": "hectáreas (sup_total CONAF)",
            "frp": "MW (Fire Radiative Power)",
            "sup_ha": "hectáreas de superficie de pronóstico",
        },
        "notes": [
            "CONAF GEPRIF publica los incendios de la temporada en curso en el servicio ArcGIS incendios_base; los estados son En combate, Controlado y Extinguido.",
            "Botón Rojo corresponde al pronóstico de CONAF para los próximos días; se resume por fecha, región y comuna (sin geometrías).",
            "El pronóstico de riesgo CONAF se resume por nivel (Nulo a Muy alto) y región; no se publican los 6.500 puntos para no saturar el mapa.",
            "NASA FIRMS entrega focos de calor satelitales VIIRS NOAA-20; son detecciones térmicas, no necesariamente incendios confirmados por CONAF.",
            "Los focos FIRMS se filtraron al territorio de las 16 regiones de Chile usando los polígonos regionales de CONAF.",
        ],
        "conaf": conaf,
        "boton_rojo": boton,
        "riesgo": riesgo,
        "firms": firms,
        "warnings": warnings,
    }
    changed = write_json_if_changed(target, payload)
    print(f"incendios.json {'actualizado' if changed else 'sin cambios'}", flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
