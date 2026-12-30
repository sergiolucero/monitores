#!/usr/bin/env python3
"""Compila datos abiertos de residuos de Chile desde el portal CKAN del RETC
(Ministerio del Medio Ambiente) en un JSON y CSV estáticos para el monitor.

Fuentes (datosretc.mma.gob.cl, sin clave, licencia ODbL / datos abiertos):
  * Generación municipal de residuos no peligrosos (SINADER, 2014–2025)
  * Generación industrial de residuos no peligrosos (SINADER, 2019–2025)
  * Generación de residuos peligrosos (SIDREP/MINSAL, 2019–2025)
  * Generación de lodos de plantas de tratamiento de aguas servidas (2014–2025)
  * Gestores destinatarios, destinatarios finales e instalaciones de recepción
    y almacenamiento de residuos no peligrosos (últimos años disponibles)
  * Ley REP: cantidades declaradas de productos prioritarios (2022) y listado
    de productores (2024)

Salidas:
  residuos_monitor/data/residuos.json
  residuos_monitor/data/residuos_series.csv
  residuos_monitor/data/residuos_municipal_regiones.csv
  residuos_monitor/data/residuos_municipal_comunas_2025.csv
  residuos_monitor/data/residuos_peligrosos_regiones.csv

Uso:
  python residuos_monitor/scripts/fetch_residuos.py
  python residuos_monitor/scripts/fetch_residuos.py --cache-dir .cache_residuos
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import tempfile
import time
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = Path(__file__).resolve().parent.parent / "data"
OUT_DIR.mkdir(parents=True, exist_ok=True)

CKAN = "https://datosretc.mma.gob.cl/api/3/action"
CKAN_SITE = "https://datosretc.mma.gob.cl"
HEADERS = {
    "User-Agent": "openwaq-monitor/1.0 (residuos endpoint; +https://github.com/sergiolucero/monitores)"
}

DATASETS = {
    "municipal": "generacion-municipal-de-residuos-no-peligrosos",
    "industrial": "residuos",
    "hazardous": "generacion-de-residuos-peligrosos",
    "sludge": "generacion-de-lodos-de-plantas-de-tratamiento-de-aguas-servidas",
    "managers": "gestores-destinatarios-de-residuos-no-peligrosos",
    "irar": "instalacion-de-recepcion-y-almacenamiento-de-residuos-no-peligrosos",
    "destinations": "destinatarios-de-residuos-industriales-no-peligrosos",
    "rep": "productos-prioritarios-rep",
}

# Años a procesar en cada serie. Los archivos anuales del RETC son pesados
# (industrial y peligrosos suman cientos de MB); se cubre una ventana reciente
# representativa y se conserva la serie municipal completa disponible.
YEAR_RANGES = {
    "municipal": range(2014, 2026),
    "industrial": range(2019, 2026),
    "hazardous": range(2019, 2026),
    "sludge": range(2014, 2026),
}

REGION_BY_KEY = {
    "arica y parinacota": "Arica y Parinacota",
    "tarapaca": "Tarapacá",
    "antofagasta": "Antofagasta",
    "atacama": "Atacama",
    "coquimbo": "Coquimbo",
    "valparaiso": "Valparaíso",
    "metropolitana": "Metropolitana",
    "metropolitana de santiago": "Metropolitana",
    "region metropolitana": "Metropolitana",
    "region metropolitana de santiago": "Metropolitana",
    "ohiggins": "O'Higgins",
    "maule": "Maule",
    "nuble": "Ñuble",
    "biobio": "Biobío",
    "bio bio": "Biobío",
    "araucania": "La Araucanía",
    "la araucania": "La Araucanía",
    "los rios": "Los Ríos",
    "los lagos": "Los Lagos",
    "aysen": "Aysén",
    "aysen del general carlos ibanez del campo": "Aysén",
    "aysen del gral carlos ibanez del campo": "Aysén",
    "magallanes": "Magallanes",
    "magallanes y de la antartica chilena": "Magallanes",
    "magallanes y antartica chilena": "Magallanes",
}

PELIGROSIDAD = {
    "toxico cronico": "Tóxico crónico",
    "toxico agudo": "Tóxico agudo",
    "toxico por lixiviacion": "Tóxico por lixiviación",
    "inflamable": "Inflamable",
    "corrosivo": "Corrosivo",
    "reactivo": "Reactivo",
    "infeccioso": "Infeccioso",
}


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log(msg: str) -> None:
    print(f"[residuos] {msg}", flush=True)


def strip_accents(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s))
    return "".join(c for c in s if not unicodedata.combining(c))


def norm_region(value) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "Sin región"
    key = re.sub(r"[^a-z0-9 ]+", " ", strip_accents(value).lower())
    key = re.sub(r"\s+", " ", key).strip()
    if key in REGION_BY_KEY:
        return REGION_BY_KEY[key]
    if "metropolitana" in key:
        return "Metropolitana"
    if "ohiggins" in key or "o higgins" in key:
        return "O'Higgins"
    if "araucania" in key:
        return "La Araucanía"
    if "biobio" in key or "bio bio" in key:
        return "Biobío"
    if "aysen" in key:
        return "Aysén"
    if "magallanes" in key:
        return "Magallanes"
    return str(value).strip().title()


def norm_peligrosidad(value) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "No informada"
    s = str(value).strip()
    if not s or s.lower() == "nan":
        return "No informada"
    parts = []
    for p in re.split(r"[;,]", s):
        p = p.strip()
        if not p:
            continue
        key = re.sub(r"[^a-z0-9 ]+", " ", strip_accents(p).lower())
        key = re.sub(r"\s+", " ", key).strip()
        parts.append(PELIGROSIDAD.get(key, p.title() if p.isupper() else p))
    uniq = sorted(set(parts))
    return "; ".join(uniq) if uniq else "No informada"


def parse_num(value) -> float:
    """Convierte números del RETC (coma decimal, punto decimal, miles)."""
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        try:
            if math.isnan(value):
                return 0.0
        except TypeError:
            pass
        return float(value)
    s = str(value).strip().replace("\xa0", " ")
    if not s or s.lower() in {"nan", "none", "#n/d", "n/d", "-"}:
        return 0.0
    s = s.replace(" ", "")
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    s = re.sub(r"[^0-9.\-]", "", s)
    try:
        return float(s)
    except ValueError:
        return 0.0


def num_series(values) -> pd.Series:
    return values.map(parse_num).astype(float)


def pick(df: pd.DataFrame, *names: str) -> pd.Series | None:
    """Devuelve la primera columna existente (sin distinguir mayúsculas/acentos)."""
    lookup = {}
    for c in df.columns:
        key = strip_accents(str(c)).lower().strip().replace("\ufeff", "")
        lookup.setdefault(key, c)
    for n in names:
        key = strip_accents(n).lower().strip()
        if key in lookup:
            return df[lookup[key]]
    return None


def coalesce(df: pd.DataFrame, *names: str) -> pd.Series:
    out = pd.Series([None] * len(df), index=df.index, dtype=object)
    for n in names:
        s = pick(df, n)
        if s is None:
            continue
        mask = out.isna() | (out.astype(str).str.strip() == "")
        out = out.where(~mask, s)
    return out.fillna("")


def macro_treatment(value) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "Sin clasificar"
    key = re.sub(r"[^a-z ]+", " ", strip_accents(value).lower())
    key = re.sub(r"\s+", " ", key).strip()
    if not key or key == "nan":
        return "Sin clasificar"
    if "eliminacion" in key or key in {"disposicion final"}:
        return "Eliminación"
    if "valorizacion" in key or "reciclaje" in key or "valoracion" in key:
        return "Valorización"
    if "recepcion" in key or "almacenamiento" in key or "recoleccion" in key:
        return "Recepción y almacenamiento"
    return "Otros"


ELIM_KEYWORDS = (
    "relleno", "verteder", "basural", "disposicion final", "area de disposicion",
    "deposito de seguridad", "deposito de cenizas", "sitio de escombros",
    "monorelleno", "mono relleno", "incineracion", "eliminacion",
)
VAL_KEYWORDS = (
    "recicl", "compost", "co procesamiento", "coprosamiento", "reutilizacion",
    "valoriz", "recuperacion de energia", "pirolisis", "pironisis", "punto eco",
)
STORAGE_KEYWORDS = (
    "pretratamiento", "recepcion", "almacenamiento", "transferencia", "acopio",
    "bodega",
)


def macro_treatment_full(t1, t3=None, destination=None) -> str:
    """Clasifica el tratamiento; si falta el nivel 1 usa nivel 3 o el destino."""
    m = macro_treatment(t1)
    if m != "Sin clasificar":
        return m
    for value in (t3, destination):
        if value is None:
            continue
        key = re.sub(r"[^a-z0-9 ]+", " ", strip_accents(value).lower())
        key = re.sub(r"\s+", " ", key).strip()
        if not key or key == "nan":
            continue
        if any(k in key for k in ELIM_KEYWORDS):
            return "Eliminación"
        if any(k in key for k in VAL_KEYWORDS):
            return "Valorización"
        if any(k in key for k in STORAGE_KEYWORDS):
            return "Recepción y almacenamiento"
    return "Sin clasificar"


def split_ler(value) -> tuple[str, str]:
    s = str(value or "").strip()
    if not s or s.lower() == "nan":
        return "", "Sin clasificar (LER no informado)"
    s = s.replace("\ufeff", "")
    if "|" in s:
        code, name = s.split("|", 1)
        return code.strip(), name.strip()
    m = re.match(r"^(\d{2}\s?\d{2}(?:\s?\d{2})?)\s+(.*)$", s)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return "", s


def clean_name(value) -> str:
    s = "" if value is None else str(value)
    if s.lower() == "nan":
        return ""
    return re.sub(r"\s+", " ", s).strip()


def round1(v) -> float:
    try:
        v = float(v)
    except Exception:  # noqa: BLE001
        return 0.0
    if math.isnan(v) or math.isinf(v):
        return 0.0
    return round(v, 1)


def share(part: float, total: float) -> float:
    return round1((part / total) * 100.0) if total else 0.0


def ckan_package(pkg_id: str) -> dict:
    last_exc = None
    for attempt in range(1, 5):
        try:
            r = requests.get(f"{CKAN}/package_show", params={"id": pkg_id}, headers=HEADERS, timeout=60)
            r.raise_for_status()
            js = r.json()
            if not js.get("success"):
                raise RuntimeError(f"CKAN package_show falló para {pkg_id}: {js.get('error')}")
            return js["result"]
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            log(f"reintento {attempt}/4 para package_show {pkg_id}: {exc}")
            time.sleep(2 * attempt)
    raise RuntimeError(f"No se pudo consultar CKAN {pkg_id}: {last_exc}")


def resource_year(name: str) -> int | None:
    """Extrae el año de un recurso, ignorando series combinadas (p. ej. 2014-2017)."""
    s = name or ""
    years = re.findall(r"(?<!\d)(20\d{2})(?!\d)", s)
    if not years:
        return None
    if len(set(years)) > 1:
        return None
    if re.search(r"20\d{2}\s*[-–]\s*20\d{2}", s):
        return None
    return int(years[0])


def resources_for_years(pkg: dict, years: Iterable[int] | None = None) -> dict[int, dict]:
    wanted = set(years) if years is not None else None
    found: dict[int, dict] = {}
    for r in pkg.get("resources", []):
        y = resource_year(r.get("name") or "")
        if y is None:
            continue
        if wanted is not None and y not in wanted:
            continue
        # Preferir CSV/XLSX sobre otros formatos.
        fmt = (r.get("format") or "").upper()
        if fmt not in {"CSV", "XLSX", "XLS"}:
            continue
        if not r.get("url"):
            continue
        found[y] = r
    return dict(sorted(found.items()))


def latest_resource(pkg: dict) -> tuple[int, dict] | None:
    resources = resources_for_years(pkg)
    if not resources:
        return None
    y = max(resources)
    return y, resources[y]


def download(url: str, target_dir: Path) -> Path:
    target_dir.mkdir(parents=True, exist_ok=True)
    filename = re.sub(r"[^A-Za-z0-9._-]+", "_", url.rsplit("/", 1)[-1])
    dest = target_dir / filename
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    tmp = dest.with_suffix(dest.suffix + ".part")
    log(f"descargando {filename} …")
    last_exc = None
    for attempt in range(1, 4):
        try:
            with requests.get(url, headers=HEADERS, timeout=300, stream=True) as r:
                r.raise_for_status()
                with open(tmp, "wb") as fh:
                    for chunk in r.iter_content(chunk_size=1024 * 512):
                        if chunk:
                            fh.write(chunk)
            tmp.replace(dest)
            return dest
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            log(f"reintento {attempt}/3 para {filename}: {exc}")
            time.sleep(2 * attempt)
    raise RuntimeError(f"No se pudo descargar {url}: {last_exc}")


def read_table(path: Path) -> pd.DataFrame:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        raw = path.read_bytes()[:4096]
        encoding = "utf-8-sig"
        try:
            raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            encoding = "latin-1"
        first_line = raw.decode(encoding, errors="ignore").splitlines()[0] if raw else ""
        sep = ";" if first_line.count(";") >= first_line.count(",") else ","
        df = pd.read_csv(path, sep=sep, dtype=str, encoding=encoding, low_memory=False)
    else:
        try:
            xls = pd.ExcelFile(path, engine="calamine")
        except Exception:  # noqa: BLE001
            xls = pd.ExcelFile(path)
        if "Datos" in xls.sheet_names:
            sheet = "Datos"
        elif "Sheet1" in xls.sheet_names:
            sheet = "Sheet1"
        else:
            sheet = xls.sheet_names[0]
        df = pd.read_excel(xls, sheet_name=sheet, dtype=str)
    df.columns = [str(c).replace("\ufeff", "").strip() for c in df.columns]
    return df


# ---------------------------------------------------------------------------
# Agregaciones genéricas
# ---------------------------------------------------------------------------

def group_sum(records, key: str, value_key: str = "tonnes") -> list[dict]:
    totals: dict[str, float] = defaultdict(float)
    if isinstance(records, pd.DataFrame):
        for k, v in records.groupby(records[key].fillna("").astype(str))[value_key].sum().items():
            name = clean_name(k) or "Sin clasificar"
            totals[name] += float(v)
    else:
        for rec in records:
            k = clean_name(rec.get(key)) or "Sin clasificar"
            totals[k] += rec.get(value_key, 0.0)
    return sorted(
        [{"name": k, "tonnes": round1(v)} for k, v in totals.items() if v > 0],
        key=lambda x: x["tonnes"], reverse=True,
    )


def with_share(items: list[dict], total: float, limit: int | None = None) -> list[dict]:
    out = []
    for it in items:
        it = dict(it)
        it["pct"] = share(it.get("tonnes", 0.0), total)
        out.append(it)
    if limit is not None:
        out = out[:limit]
    return out


# ---------------------------------------------------------------------------
# Lectura y normalización de cada flujo
# ---------------------------------------------------------------------------

def normalize_municipal(df: pd.DataFrame, year: int) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    out["year"] = year
    out["region"] = coalesce(df, "region", "region_trazabilidad").map(norm_region)
    out["comuna"] = coalesce(df, "comuna", "comuna_trazabilidad").map(clean_name)
    out["tonnes"] = num_series(coalesce(df, "cantidad_toneladas"))
    t1 = coalesce(df, "tratamiento_n1_name", "tratamiento_nivel_1")
    t3 = coalesce(df, "tratamiento_n3_name", "tratamiento_nivel_3").map(clean_name)
    dest = coalesce(df, "trazabilidad__nombre_establecimiento", "nombre_establecimiento_trazabilidad").map(clean_name)
    out["treatment1"] = pd.Series(
        [macro_treatment_full(a, b, c) for a, b, c in zip(t1, t3, dest)], index=df.index
    )
    out["treatment3"] = t3.replace("", "Sin clasificar")
    ler = coalesce(df, "LER", "ler", "nombre_ler")
    code_ler = pick(df, "ler_codigo")
    if code_ler is not None:
        missing = ler.astype(str).str.strip().isin(["", "nan"])
        combined = code_ler.astype(str).str.strip() + " | " + ler.astype(str).str.strip()
        ler = ler.where(~missing, combined)
    ler_parts = ler.map(split_ler)
    out["ler_code"] = ler_parts.map(lambda x: x[0])
    out["material"] = ler_parts.map(lambda x: x[1])
    out["destination"] = coalesce(df, "trazabilidad__nombre_establecimiento", "nombre_establecimiento_trazabilidad").map(clean_name)
    out["destination"] = out["destination"].replace("", "Sin destino informado")
    out["destination_region"] = coalesce(df, "trazabilidad__region", "region_trazabilidad").map(norm_region)
    out["destination_comuna"] = coalesce(df, "trazabilidad__comuna", "comuna_trazabilidad").map(clean_name)
    out["lat"] = num_series(coalesce(df, "latitud"))
    out["lon"] = num_series(coalesce(df, "longitud"))
    out["month"] = num_series(coalesce(df, "mes")).astype(int)
    out["outlier"] = coalesce(df, "es_outlier").astype(str).str.strip().eq("1")
    return out


def normalize_industrial(df: pd.DataFrame, year: int) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    out["year"] = year
    out["region"] = coalesce(df, "region", "region_trazabilidad").map(norm_region)
    out["comuna"] = coalesce(df, "comuna", "comuna_trazabilidad").map(clean_name)
    out["tonnes"] = num_series(coalesce(df, "cantidad_toneladas"))
    out["treatment1"] = coalesce(df, "tratamiento_n1_name", "tratamiento_nivel_1").map(macro_treatment)
    out["treatment2"] = coalesce(df, "tratamiento_n2_name", "tratamiento_nivel_2").map(clean_name)
    out["treatment2"] = out["treatment2"].replace("", "Sin clasificar")
    out["treatment3"] = coalesce(df, "tratamiento_n3_name", "tratamiento_nivel_3").map(clean_name)
    out["treatment3"] = out["treatment3"].replace("", "Sin clasificar")
    ler = coalesce(df, "LER", "ler", "nombre_ler")
    code_ler = pick(df, "ler_codigo")
    if code_ler is not None:
        missing = ler.astype(str).str.strip().isin(["", "nan"])
        combined = code_ler.astype(str).str.strip() + " | " + ler.astype(str).str.strip()
        ler = ler.where(~missing, combined)
    ler_parts = ler.map(split_ler)
    out["ler_code"] = ler_parts.map(lambda x: x[0])
    out["material"] = ler_parts.map(lambda x: x[1])
    out["rubro"] = coalesce(df, "rubro", "rubro_vu").map(clean_name).replace("", "Sin rubro informado")
    out["facility"] = coalesce(df, "nombre_establecimiento", "razon_social").map(clean_name)
    out["destination"] = coalesce(df, "trazabilidad__nombre_establecimiento", "nombre_establecimiento_trazabilidad").map(clean_name)
    out["destination"] = out["destination"].replace("", "Sin destino informado")
    out["destination_region"] = coalesce(df, "trazabilidad__region", "region_trazabilidad").map(norm_region)
    out["destination_comuna"] = coalesce(df, "trazabilidad__comuna", "comuna_trazabilidad").map(clean_name)
    out["lat"] = num_series(coalesce(df, "latitud"))
    out["lon"] = num_series(coalesce(df, "longitud"))
    return out


def normalize_hazardous(df: pd.DataFrame, year: int) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    out["year"] = year
    out["region"] = coalesce(df, "region").map(norm_region)
    out["comuna"] = coalesce(df, "comuna").map(clean_name)
    qty_ton = pick(df, "cantidad_toneladas")
    if qty_ton is not None:
        out["tonnes"] = num_series(qty_ton)
    else:
        qty = num_series(coalesce(df, "cantidad_transferencia", "cantidad_kilos"))
        unit = coalesce(df, "unidad_abreviacion", "unidad").astype(str).str.lower().str.strip()
        factor = pd.Series(1.0, index=df.index)
        factor = factor.mask(unit.str.contains("kilo|kg"), 0.001)
        factor = factor.mask(unit.str.contains("gramo|^g$"), 1e-6)
        factor = factor.mask(unit.str.contains("tonelada|^t$"), 1.0)
        out["tonnes"] = qty * factor
    out["peligrosidad"] = coalesce(df, "peligrosidad").map(norm_peligrosidad)
    out["type"] = coalesce(df, "tipo_respel", "contaminantes").map(clean_name).replace("", "Sin tipo informado")
    out["rubro"] = coalesce(df, "rubro", "rubro_vu").map(clean_name).replace("", "Sin rubro informado")
    out["state"] = coalesce(df, "estado", "estado_materia").map(lambda v: clean_name(v).lower() or "no informado")
    out["facility"] = coalesce(df, "nombre_establecimiento", "razon_social").map(clean_name)
    out["lat"] = num_series(coalesce(df, "lat", "latitud"))
    out["lon"] = num_series(coalesce(df, "long", "longitud"))
    return out


def normalize_sludge(df: pd.DataFrame, year: int) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    out["year"] = year
    out["region"] = coalesce(df, "region").map(norm_region)
    out["comuna"] = coalesce(df, "comuna").map(clean_name)
    out["tonnes"] = num_series(coalesce(df, "cantidad_toneladas"))
    out["type"] = coalesce(df, "tipo_lodo").map(clean_name).replace("", "Sin tipo informado")
    out["treatment"] = coalesce(df, "tratamiento_nivel_3", "tratamiento_n3_name", "tratamiento_nivel_1").map(clean_name)
    out["treatment"] = out["treatment"].replace("", "Sin clasificar")
    out["facility"] = coalesce(df, "nombre_establecimiento", "razon_social").map(clean_name)
    out["lat"] = num_series(coalesce(df, "latitud", "lat"))
    out["lon"] = num_series(coalesce(df, "longitud", "long"))
    return out


def normalize_facilities(df: pd.DataFrame, year: int) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    out["year"] = year
    out["id"] = coalesce(df, "id_vu").map(clean_name)
    out["region"] = coalesce(df, "region").map(norm_region)
    out["comuna"] = coalesce(df, "comuna").map(clean_name)
    out["tonnes"] = num_series(coalesce(df, "cantidad_toneladas"))
    out["treatment1"] = coalesce(df, "tratamiento_n1_name", "tratamiento_nivel_1").map(macro_treatment)
    out["treatment2"] = coalesce(df, "tratamiento_n2_name", "tratamiento_nivel_2", "tratamiento_n3_name").map(clean_name)
    out["treatment2"] = out["treatment2"].replace("", "Sin clasificar")
    out["facility"] = coalesce(df, "nombre_establecimiento", "razon_social").map(clean_name)
    out["lat"] = num_series(coalesce(df, "latitud", "lat"))
    out["lon"] = num_series(coalesce(df, "longitud", "long"))
    out["month"] = num_series(coalesce(df, "mes")).astype(int)
    return out


# ---------------------------------------------------------------------------
# Series y detalles
# ---------------------------------------------------------------------------

def series_row(df: pd.DataFrame) -> dict:
    total = float(df["tonnes"].sum())
    if "treatment1" in df.columns:
        parts = df.groupby("treatment1")["tonnes"].sum().to_dict()
        valor = float(parts.get("Valorización", 0.0))
        disp = float(parts.get("Eliminación", 0.0))
        storage = float(parts.get("Recepción y almacenamiento", 0.0))
    else:
        valor = disp = storage = 0.0
    other = max(0.0, total - valor - disp - storage)
    row = {
        "year": int(df["year"].iloc[0]),
        "tonnes": round1(total),
        "valorization_tonnes": round1(valor),
        "disposal_tonnes": round1(disp),
        "storage_tonnes": round1(storage),
        "other_tonnes": round1(other),
        "valorization_pct": share(valor, total),
        "disposal_pct": share(disp, total),
        "records": int(len(df)),
    }
    if "comuna" in df:
        row["communes"] = int(df.loc[df["comuna"].astype(str).str.len() > 0, "comuna"].nunique())
    if "facility" in df:
        row["facilities"] = int(df.loc[df["facility"].astype(str).str.len() > 0, "facility"].nunique())
    if "region" in df:
        row["regions"] = int(df["region"].nunique())
    if "outlier" in df:
        row["outlier_rows"] = int(df["outlier"].sum())
    return row


def regional_detail(df: pd.DataFrame, total: float, with_treatments: bool = True) -> list[dict]:
    rows = []
    for region, g in df.groupby("region"):
        t = float(g["tonnes"].sum())
        item = {"region": region, "tonnes": round1(t), "pct": share(t, total)}
        if with_treatments:
            parts = g.groupby("treatment1")["tonnes"].sum().to_dict()
            valor = float(parts.get("Valorización", 0.0))
            disp = float(parts.get("Eliminación", 0.0))
            storage = float(parts.get("Recepción y almacenamiento", 0.0))
            other = max(0.0, t - valor - disp - storage)
            item.update({
                "valorization_tonnes": round1(valor),
                "disposal_tonnes": round1(disp),
                "storage_tonnes": round1(storage),
                "other_tonnes": round1(other),
                "valorization_pct": share(valor, t),
                "disposal_pct": share(disp, t),
            })
        if "comuna" in g:
            item["communes"] = int(g["comuna"].nunique())
        if "facility" in g:
            item["facilities"] = int(g["facility"].nunique())
        if "records" not in item:
            item["records"] = int(len(g))
        rows.append(item)
    rows.sort(key=lambda x: x["tonnes"], reverse=True)
    for i, row in enumerate(rows, 1):
        row["rank"] = i
    return rows


def communes_detail(df: pd.DataFrame, top_dest_key: str = "destination") -> list[dict]:
    sub = df[(df["lat"].between(-56, -17)) & (df["lon"].between(-76, -66))].copy()
    if sub.empty:
        return []
    total = float(sub["tonnes"].sum())
    out = []
    for (region, comuna), g in sub.groupby(["region", "comuna"]):
        if not comuna:
            continue
        t = float(g["tonnes"].sum())
        if t <= 0:
            continue
        parts = g.groupby("treatment1")["tonnes"].sum().to_dict()
        valor = float(parts.get("Valorización", 0.0))
        out.append({
            "region": region,
            "comuna": comuna,
            "lat": round(float(g["lat"].median()), 5),
            "lon": round(float(g["lon"].median()), 5),
            "tonnes": round1(t),
            "pct": share(t, total),
            "valorization_pct": share(valor, t),
        })
    out.sort(key=lambda x: x["tonnes"], reverse=True)
    return out


def by_region_year_detail(df: pd.DataFrame) -> list[dict]:
    rows = []
    for (year, region), g in df.groupby(["year", "region"]):
        t = float(g["tonnes"].sum())
        if "treatment1" in g.columns:
            parts = g.groupby("treatment1")["tonnes"].sum().to_dict()
            valor = float(parts.get("Valorización", 0.0))
            disp = float(parts.get("Eliminación", 0.0))
            storage = float(parts.get("Recepción y almacenamiento", 0.0))
        else:
            valor = disp = storage = 0.0
        rows.append({
            "year": int(year),
            "region": region,
            "tonnes": round1(t),
            "valorization_tonnes": round1(valor),
            "disposal_tonnes": round1(disp),
            "storage_tonnes": round1(storage),
            "other_tonnes": round1(max(0.0, t - valor - disp - storage)),
            "valorization_pct": share(valor, t),
            "disposal_pct": share(disp, t),
            "communes": int(g["comuna"].nunique()) if "comuna" in g else 0,
            "records": int(len(g)),
        })
    rows.sort(key=lambda x: (x["year"], -x["tonnes"]))
    return rows


def facilities_detail(df: pd.DataFrame) -> dict:
    total = float(df["tonnes"].sum())
    by_region = regional_detail(df, total, with_treatments=True)
    by_treatment1 = with_share(group_sum(df, "treatment1"), total)
    by_treatment2 = with_share(group_sum(df, "treatment2"), total, 12)
    # Agregar por instalación (id_vu).
    grouped = df.groupby(["id", "facility"], dropna=False)
    facilities = []
    for (fid, name), g in grouped:
        t = float(g["tonnes"].sum())
        if not name or t <= 0:
            continue
        lat = g.loc[g["lat"].between(-56, -17) & g["lon"].between(-76, -66), "lat"]
        lon = g.loc[g["lat"].between(-56, -17) & g["lon"].between(-76, -66), "lon"]
        fac = {
            "id": str(fid),
            "name": name,
            "region": clean_name(g["region"].mode().iloc[0]) if len(g) else "",
            "comuna": clean_name(g["comuna"].mode().iloc[0]) if len(g) else "",
            "tonnes": round1(t),
            "pct": share(t, total),
            "treatments": [x["name"] for x in group_sum(g.to_dict("records"), "treatment1")[:3]],
        }
        if len(lat):
            fac["lat"] = round(float(lat.median()), 5)
            fac["lon"] = round(float(lon.median()), 5)
        facilities.append(fac)
    facilities.sort(key=lambda x: x["tonnes"], reverse=True)
    return {
        "total_tonnes": round1(total),
        "count": int(df["id"].nunique()),
        "rows": int(len(df)),
        "by_region": by_region,
        "by_treatment1": by_treatment1,
        "by_treatment2": by_treatment2,
        "top": facilities[:60],
        "map": [f for f in facilities if "lat" in f][:250],
    }


def latest_detail(df: pd.DataFrame, year: int, include_map: bool = True, top_n: int = 15) -> dict:
    total = float(df["tonnes"].sum())
    detail = {
        "latest_year": int(year),
        "tonnes": round1(total),
        "records": int(len(df)),
        "by_region": regional_detail(df, total, with_treatments=True),
        "by_treatment1": with_share(group_sum(df, "treatment1"), total),
        "by_treatment3": with_share(group_sum(df, "treatment3"), total, top_n),
        "by_material": with_share(group_sum(df, "material"), total, top_n),
        "by_destination": with_share(group_sum(df, "destination"), total, top_n),
    }
    if "treatment2" in df:
        detail["by_treatment2"] = with_share(group_sum(df, "treatment2"), total, 10)
    if "rubro" in df:
        detail["by_rubro"] = with_share(group_sum(df, "rubro"), total, top_n)
    if include_map:
        detail["communes"] = communes_detail(df)
    # Enriquecer destinos con región/comuna principal.
    dest_meta = (
        df.groupby("destination")
        .agg(region=("destination_region", lambda s: clean_name(s.mode().iloc[0]) if len(s) else ""),
             comuna=("destination_comuna", lambda s: clean_name(s.mode().iloc[0]) if len(s) else ""))
        .to_dict("index")
    )
    for item in detail["by_destination"]:
        meta = dest_meta.get(item["name"], {})
        item["region"] = meta.get("region", "")
        item["comuna"] = meta.get("comuna", "")
    if "month" in df and (df["month"] > 0).any():
        months = []
        for m, g in df[df["month"] > 0].groupby("month"):
            months.append({"month": int(m), "tonnes": round1(float(g["tonnes"].sum()))})
        detail["by_month"] = sorted(months, key=lambda x: x["month"])
    # Materiales con código LER
    ler_codes = {}
    for _, row in df[["ler_code", "material"]].drop_duplicates().iterrows():
        code = clean_name(row["ler_code"])
        if code:
            ler_codes.setdefault(row["material"], code)
    for item in detail["by_material"]:
        item["code"] = ler_codes.get(item["name"], "")
    return detail


def top_facilities(df: pd.DataFrame, top_n: int = 20) -> list[dict]:
    trimmed = df[
        df["facility"].astype(str).str.len().gt(0)
        & df["lat"].between(-56, -17)
        & df["lon"].between(-76, -66)
    ]
    grouped = trimmed.groupby("facility")
    out = []
    for name, g in grouped:
        t = float(g["tonnes"].sum())
        if t <= 0:
            continue
        out.append({
            "name": clean_name(name),
            "region": clean_name(g["region"].mode().iloc[0]),
            "comuna": clean_name(g["comuna"].mode().iloc[0]),
            "lat": round(float(g["lat"].median()), 5),
            "lon": round(float(g["lon"].median()), 5),
            "tonnes": round1(t),
        })
    out.sort(key=lambda x: x["tonnes"], reverse=True)
    return out[:top_n]


def rep_detail(quant_pkg: dict, prod_pkg: dict) -> dict:
    out: dict = {}
    if quant_pkg:
        year, res = quant_pkg
        try:
            path = download(res["url"], CACHE_DIR)
            df = read_table(path)
            prod = coalesce(df, "Producto Prioritario")
            cat = coalesce(df, "Categoría")
            sub = coalesce(df, "Subcategoría")
            tonnes = num_series(coalesce(df, "Toneladas Comercializadas en periodo"))
            m3 = num_series(coalesce(df, "Metros cubicos comercializadas en periodo"))
            units = num_series(coalesce(df, "Unidades Comercializadas en periodo"))
            agg = defaultdict(lambda: {"tonnes": 0.0, "m3": 0.0, "units": 0.0})
            for i in range(len(df)):
                key = (clean_name(prod.iloc[i]), clean_name(cat.iloc[i]) or "-", clean_name(sub.iloc[i]) or "-")
                agg[key]["tonnes"] += float(tonnes.iloc[i])
                agg[key]["m3"] += float(m3.iloc[i])
                agg[key]["units"] += float(units.iloc[i])
            items = [
                {"product": k[0], "category": k[1], "subcategory": k[2],
                 "tonnes": round1(v["tonnes"]), "m3": round1(v["m3"]), "units": round1(v["units"])}
                for k, v in agg.items() if v["tonnes"] > 0 or v["m3"] > 0 or v["units"] > 0
            ]
            items.sort(key=lambda x: x["tonnes"], reverse=True)
            out["quantities"] = {
                "year": year,
                "plotted": False,
                "warning": "El archivo fuente mezcla escalas/unidades en la columna de toneladas; se conserva como referencia y no se grafica.",
                "items": items[:25],
            }
        except Exception as exc:  # noqa: BLE001
            log(f"aviso: no se pudo procesar REP cantidades: {exc}")
    if prod_pkg:
        year, res = prod_pkg
        try:
            path = download(res["url"], CACHE_DIR)
            df = read_table(path)
            prod = coalesce(df, "Producto Prioritario").map(clean_name)
            region = coalesce(df, "region").map(norm_region)
            ids = coalesce(df, "id_vu").map(clean_name)
            by_product = (
                pd.DataFrame({"product": prod, "id": ids})
                .groupby("product")["id"].nunique().sort_values(ascending=False)
            )
            by_region = (
                pd.DataFrame({"region": region, "id": ids})
                .groupby("region")["id"].nunique().sort_values(ascending=False)
            )
            out["producers"] = {
                "year": year,
                "total": int(ids.nunique()),
                "by_product": [{"name": k, "producers": int(v)} for k, v in by_product.items() if k],
                "by_region": [{"region": k, "producers": int(v)} for k, v in by_region.items()],
            }
        except Exception as exc:  # noqa: BLE001
            log(f"aviso: no se pudo procesar REP productores: {exc}")
    return out


# ---------------------------------------------------------------------------
# Escritura de CSV
# ---------------------------------------------------------------------------

def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

CACHE_DIR = Path(tempfile.gettempdir())


def main() -> int:
    global CACHE_DIR
    parser = argparse.ArgumentParser(description="Compila datos abiertos de residuos RETC en JSON/CSV")
    parser.add_argument("--cache-dir", type=Path, default=None, help="Carpeta de caché para descargas")
    args = parser.parse_args()
    if args.cache_dir:
        CACHE_DIR = args.cache_dir
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    log(f"caché de descargas: {CACHE_DIR}")

    packages = {}
    for key, pkg_id in DATASETS.items():
        log(f"consultando CKAN: {pkg_id}")
        packages[key] = ckan_package(pkg_id)

    sources = [
        {"id": "retc_ckan", "name": "RETC – Ventanilla Única (MMA Chile)",
         "url": f"{CKAN_SITE}/", "license": "Datos abiertos / ODbL",
         "note": "Portal CKAN del Registro de Emisiones y Transferencias de Contaminantes."},
        {"id": "sinader", "name": "SINADER – Declaración de residuos no peligrosos",
         "url": f"{CKAN_SITE}/dataset/{DATASETS['municipal']}", "license": "Datos abiertos / ODbL",
         "note": "Generación municipal e industrial, gestores, destinatarios e instalaciones de recepción."},
        {"id": "sidrep", "name": "SIDREP / MINSAL – Residuos peligrosos",
         "url": f"{CKAN_SITE}/dataset/{DATASETS['hazardous']}", "license": "Datos abiertos / ODbL",
         "note": "Generación y transferencia de residuos peligrosos declarados."},
        {"id": "rep", "name": "Ley REP – Productos prioritarios",
         "url": f"{CKAN_SITE}/dataset/{DATASETS['rep']}", "license": "Datos abiertos / ODbL",
         "note": "Cantidades comercializadas y productores declarados bajo la Ley 20.920."},
    ]
    dataset_meta = {}
    for key, pkg in packages.items():
        dataset_meta[key] = {
            "id": pkg.get("name"),
            "title": pkg.get("title"),
            "url": f"{CKAN_SITE}/dataset/{pkg.get('name')}",
            "metadata_modified": pkg.get("metadata_modified"),
            "license": pkg.get("license_title") or "Datos abiertos",
        }

    # --- Municipal, industrial y lodos: un registro DataFrame por año ---------
    frames: dict[str, list[pd.DataFrame]] = {"municipal": [], "industrial": [], "hazardous": [], "sludge": []}

    def load_series(key: str, normalizer) -> None:
        pkg = packages[key]
        resources = resources_for_years(pkg, YEAR_RANGES[key])
        log(f"{key}: {len(resources)} archivos anuales ({min(resources) if resources else '-'}–{max(resources) if resources else '-'})")
        for year, res in resources.items():
            try:
                path = download(res["url"], CACHE_DIR)
                raw = read_table(path)
                df = normalizer(raw, year)
                df = df[df["tonnes"] > 0].copy()
                if df.empty:
                    log(f"  {key} {year}: sin registros con toneladas positivas")
                    continue
                frames[key].append(df)
                log(f"  {key} {year}: {len(df):,} filas · {df['tonnes'].sum():,.0f} t")
            except Exception as exc:  # noqa: BLE001
                log(f"  aviso: falló {key} {year}: {exc}")

    load_series("municipal", normalize_municipal)
    load_series("industrial", normalize_industrial)
    load_series("hazardous", normalize_hazardous)
    load_series("sludge", normalize_sludge)

    if not frames["municipal"] or not frames["industrial"] or not frames["hazardous"] or not frames["sludge"]:
        raise RuntimeError("No se pudieron cargar todos los flujos principales de residuos.")

    municipal = pd.concat(frames["municipal"], ignore_index=True)
    industrial = pd.concat(frames["industrial"], ignore_index=True)
    hazardous = pd.concat(frames["hazardous"], ignore_index=True)
    sludge = pd.concat(frames["sludge"], ignore_index=True)

    series = {
        "municipal": [series_row(g) for _, g in municipal.groupby("year")],
        "industrial": [series_row(g) for _, g in industrial.groupby("year")],
        "hazardous": [series_row(g) for _, g in hazardous.groupby("year")],
        "sludge": [series_row(g) for _, g in sludge.groupby("year")],
    }
    for k in series:
        series[k].sort(key=lambda x: x["year"])

    latest_municipal_year = max(municipal["year"])
    latest_industrial_year = max(industrial["year"])
    latest_hazardous_year = max(hazardous["year"])
    latest_sludge_year = max(sludge["year"])

    municipal_latest = latest_detail(municipal[municipal["year"] == latest_municipal_year], latest_municipal_year)
    industrial_latest = latest_detail(industrial[industrial["year"] == latest_industrial_year], latest_industrial_year, top_n=12)
    # Detalle extra industrial
    ind_last = industrial[industrial["year"] == latest_industrial_year]
    industrial_latest["_tmp"] = None
    industrial_latest["top_facilities"] = top_facilities(ind_last, 20)
    industrial_latest["by_rubro"] = with_share(group_sum(ind_last, "rubro"), industrial_latest["tonnes"], 12)
    industrial_latest.pop("_tmp", None)
    industrial_latest["facilities"] = int(ind_last["facility"].nunique())

    haz_last = hazardous[hazardous["year"] == latest_hazardous_year]
    haz_total = float(haz_last["tonnes"].sum())
    hazardous_latest = {
        "latest_year": latest_hazardous_year,
        "tonnes": round1(haz_total),
        "records": int(len(haz_last)),
        "facilities": int(haz_last["facility"].nunique()),
        "by_region": regional_detail(haz_last, haz_total, with_treatments=False),
        "by_peligrosidad": with_share(group_sum(haz_last, "peligrosidad"), haz_total, 12),
        "by_type": with_share(group_sum(haz_last, "type"), haz_total, 12),
        "by_rubro": with_share(group_sum(haz_last, "rubro"), haz_total, 12),
        "by_state": with_share(group_sum(haz_last, "state"), haz_total, 8),
        "generators": top_facilities(haz_last, 120),
        "top_generators": top_facilities(haz_last, 20),
    }

    sludge_last = sludge[sludge["year"] == latest_sludge_year]
    sludge_total = float(sludge_last["tonnes"].sum())
    sludge_latest = {
        "latest_year": latest_sludge_year,
        "tonnes": round1(sludge_total),
        "records": int(len(sludge_last)),
        "facilities": int(sludge_last["facility"].nunique()),
        "by_region": regional_detail(sludge_last, sludge_total, with_treatments=False),
        "by_type": with_share(group_sum(sludge_last, "type"), sludge_total, 10),
        "by_treatment": with_share(group_sum(sludge_last, "treatment"), sludge_total, 10),
    }

    # --- Infraestructura: gestores, destinatarios finales e IRAR ------------
    facilities = {}
    for key, label in (("managers", "managers"), ("destinations", "destinations"), ("irar", "irar")):
        latest = latest_resource(packages[key])
        if not latest:
            log(f"aviso: sin recursos para {key}")
            continue
        year, res = latest
        try:
            path = download(res["url"], CACHE_DIR)
            df = normalize_facilities(read_table(path), year)
            df = df[df["tonnes"] > 0]
            facilities[label] = {"year": year, **facilities_detail(df)}
            log(f"{key} {year}: {len(df):,} filas · {df['tonnes'].sum():,.0f} t · {df['id'].nunique()} instalaciones")
        except Exception as exc:  # noqa: BLE001
            log(f"aviso: falló {key}: {exc}")

    # REP: cantidades comercializadas (último año con archivo de cantidades) y
    # listado de productores (último año disponible).
    rep_quant_res = None
    for r in packages["rep"].get("resources", []):
        name = r.get("name") or ""
        if "Cantidades" in name and "productos prioritarios" in name.lower():
            y = resource_year(name)
            if y and (rep_quant_res is None or y > rep_quant_res[0]):
                rep_quant_res = (y, r)
    rep_prod_res = None
    for r in packages["rep"].get("resources", []):
        name = r.get("name") or ""
        if "Listado productores" in name:
            y = resource_year(name)
            if y and (rep_prod_res is None or y > rep_prod_res[0]):
                rep_prod_res = (y, r)
    rep = rep_detail(rep_quant_res, rep_prod_res)

    # --- KPIs ---------------------------------------------------------------
    def stream_kpi(rows: list[dict], year_key: bool = True) -> dict:
        row = next((x for x in rows if x["year"] == max(y["year"] for y in rows)), rows[-1])
        return {
            "year": row["year"],
            "tonnes": row["tonnes"],
            "valorization_tonnes": row.get("valorization_tonnes", 0.0),
            "valorization_pct": row.get("valorization_pct", 0.0),
            "disposal_tonnes": row.get("disposal_tonnes", 0.0),
            "disposal_pct": row.get("disposal_pct", 0.0),
            "records": row.get("records", 0),
            "communes": row.get("communes", 0),
            "facilities": row.get("facilities", 0),
        }

    kpis = {
        "latest_year": latest_municipal_year,
        "municipal": stream_kpi(series["municipal"]),
        "industrial": stream_kpi(series["industrial"]),
        "hazardous": stream_kpi(series["hazardous"]),
        "sludge": stream_kpi(series["sludge"]),
    }
    kpis["municipal"]["communes"] = len(municipal_latest.get("communes", []))
    kpis["hazardous"]["facilities"] = hazardous_latest["facilities"]
    kpis["hazardous"]["top_peligrosidad"] = hazardous_latest["by_peligrosidad"][0] if hazardous_latest["by_peligrosidad"] else None
    kpis["sludge"]["facilities"] = sludge_latest["facilities"]
    for label in ("managers", "destinations", "irar"):
        if label in facilities:
            kpis[label] = {
                "year": facilities[label]["year"],
                "tonnes": facilities[label]["total_tonnes"],
                "facilities": facilities[label]["count"],
            }

    # --- Documento final ----------------------------------------------------
    doc = {
        "meta": {
            "title": "Monitor de Residuos Chile · RETC / SINADER / SIDREP",
            "generated_utc": now_utc(),
            "units": "toneladas métricas (t)",
            "sources": sources,
            "datasets": dataset_meta,
            "year_ranges": {k: [min(v), max(v)] for k, v in YEAR_RANGES.items()},
            "notes": [
                "Cifras anuales declaradas al RETC; no son una estimación independiente ni necesariamente comparable entre años por cambios de cobertura y reporte.",
                "La clasificación 'Valorización' incluye reciclaje, compostaje, co-procesamiento y recuperación; 'Eliminación' incluye relleno sanitario, vertedero, basural y otros destinos finales.",
                "La categoría 'Recepción y almacenamiento' corresponde a transferencias intermedias (estaciones de transferencia, plantas de pretratamiento, acopio) y no debe sumarse como destino final.",
                "Los registros marcados como atípicos (es_outlier) por el RETC se conservan en los totales; se informa su conteo en la serie municipal cuando existe el campo.",
                "Residuos peligrosos: el archivo 2025 informa en kilogramos y se convierte a toneladas; años previos ya venían en toneladas.",
                "La ventana de años varía por flujo: municipal 2014–2025; industrial y peligrosos 2019–2025; lodos 2014–2025; infraestructura y REP usan el último año publicado.",
            ],
        },
        "kpis": kpis,
        "series": series,
        "municipal": municipal_latest,
        "industrial": industrial_latest,
        "hazardous": hazardous_latest,
        "sludge": sludge_latest,
        "facilities": facilities,
        "rep": rep,
    }

    out_json = OUT_DIR / "residuos.json"
    with open(out_json, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, separators=(",", ":"))
    log(f"escrito {out_json} ({out_json.stat().st_size/1024:.0f} KB)")

    # CSV de series anuales
    series_rows = []
    for y in sorted({r["year"] for rows in series.values() for r in rows}):
        row = {"year": y}
        for key in ("municipal", "industrial", "hazardous", "sludge"):
            match = next((r for r in series[key] if r["year"] == y), None)
            row[f"{key}_t"] = match["tonnes"] if match else ""
            if key == "municipal" and match:
                row["municipal_valorizacion_pct"] = match["valorization_pct"]
                row["municipal_eliminacion_pct"] = match["disposal_pct"]
        series_rows.append(row)
    write_csv(
        OUT_DIR / "residuos_series.csv",
        series_rows,
        ["year", "municipal_t", "industrial_t", "hazardous_t", "sludge_t",
         "municipal_valorizacion_pct", "municipal_eliminacion_pct"],
    )

    municipal_regional = by_region_year_detail(municipal)
    write_csv(
        OUT_DIR / "residuos_municipal_regiones.csv",
        municipal_regional,
        ["year", "region", "tonnes", "valorization_tonnes", "disposal_tonnes",
         "storage_tonnes", "other_tonnes", "valorization_pct", "disposal_pct",
         "communes", "records"],
    )

    comunas_latest = municipal_latest.get("communes", [])
    write_csv(
        OUT_DIR / "residuos_municipal_comunas_2025.csv",
        [{"year": latest_municipal_year, **row} for row in comunas_latest],
        ["year", "region", "comuna", "tonnes", "pct", "valorization_pct", "lat", "lon"],
    )

    hazardous_regional = by_region_year_detail(hazardous)
    write_csv(
        OUT_DIR / "residuos_peligrosos_regiones.csv",
        hazardous_regional,
        ["year", "region", "tonnes", "records"],
    )

    log("listo")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
