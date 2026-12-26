"""Shared helpers for the GEMStat Chile Live Water Monitor data pipeline."""
from __future__ import annotations

import json
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CACHE = DATA / "cache"
STATIONS_DIR = DATA / "stations"
LIVE_DIR = DATA / "live"
LATEST_DIR = DATA / "latest"
HISTORY_DIR = DATA / "history"

USER_AGENT = (
    "gemstat-chile-monitor/1.0 (static GitHub Pages dashboard; "
    "+https://github.com/)"
)

# Verified keyless endpoints (see SOURCES.md, checked 2026-12-25)
DGA_QUALITY_LAYER = (
    "https://services3.arcgis.com/aSoEm9TBK2shtWjP/arcgis/rest/services/"
    "Estaciones_de_Calidad_de_Aguas/FeatureServer/0/query"
)
DGA_ALERTAS_LAYER = (
    "https://rest-sit.mop.gob.cl/arcgis/rest/services/DGA/ALERTAS/MapServer/0/query"
)
DGA_EMBALSE_LAYER = (
    "https://rest-sit.mop.gob.cl/arcgis/rest/services/DGA/ESTACION_EMBALSE/MapServer/0/query"
)
ZENODO_MAPOCHO_ZIP = (
    "https://zenodo.org/api/records/25573961/files/"
    "mapocho_datos_y_codigo.zip/content"
)


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def http_get(url: str, params: dict | None = None, timeout: int = 90,
             retries: int = 2, stream: bool = False) -> requests.Response:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "*/*"})
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            r = session.get(url, params=params, timeout=timeout, stream=stream)
            r.raise_for_status()
            return r
        except Exception as exc:  # noqa: BLE001 - report and retry
            last_err = exc
            if attempt < retries:
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"GET {url} failed: {last_err}")


def arcgis_query_all(url: str, where: str = "1=1", out_fields: str = "*",
                     geometry: bool = False, page: int = 1000,
                     timeout: int = 90, max_records: int = 20000) -> list[dict]:
    """Page through an ArcGIS REST query endpoint and return features."""
    features: list[dict] = []
    seen: set[str] = set()
    offset = 0
    while offset < max_records:
        params = {
            "where": where,
            "outFields": out_fields,
            "returnGeometry": "true" if geometry else "false",
            "resultRecordCount": page,
            "resultOffset": offset,
            "f": "json",
        }
        if geometry:
            params.update({"outSR": "4326", "geometryPrecision": 6})
        payload = http_get(url, params=params, timeout=timeout).json()
        if "error" in payload:
            raise RuntimeError(f"ArcGIS error: {payload['error']}")
        batch = payload.get("features", [])
        new_batch = []
        for feat in batch:
            attrs = feat.get("attributes", {})
            key = json.dumps(attrs, sort_keys=True, default=str)
            if key in seen:
                continue
            seen.add(key)
            new_batch.append(feat)
        features.extend(new_batch)
        # Some MOP/DGA servers ignore resultOffset and return page 1 again;
        # stop as soon as a page adds nothing new or is not truncated.
        if (not payload.get("exceededTransferLimit") or len(batch) < page
                or not new_batch):
            break
        offset += page
    return features


def short_field(name: str) -> str:
    """ArcGIS prefixed field name -> short alias (text after last dot)."""
    return name.rsplit(".", 1)[-1]


def write_json(path: Path, obj, compact: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if compact:
        text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"),
                          default=str)
    else:
        text = json.dumps(obj, ensure_ascii=False, indent=2, default=str)
    path.write_text(text, encoding="utf-8")


def read_json(path: Path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def strip_accents(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text))
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def norm_name(text: str) -> str:
    """Lower-case, accent-free, single-spaced key used to match parameters."""
    key = strip_accents(text or "").lower().strip()
    for ch in ("(", ")", ".", ",", "  "):
        key = key.replace(ch, " " if ch not in ("(", ")") else "")
    return " ".join(key.split())


# Map laboratory/sensor parameter spellings onto the regulatory names used in
# normas_limites / DS 53 / NCh 1333 (all values are norm_name() keys).
PARAM_ALIASES = {
    "ph terreno": "ph",
    "ph laboratorio": "ph",
    "conductividad electrica terreno": "conductividad especifica",
    "conductividad electrica laboratorio": "conductividad especifica",
    "conductividad especifica": "conductividad especifica",
    "oxigeno disuelto": "oxigeno disuelto",
    "boro total": "boro",
    "boro disuelto": "boro",
    "nitrato": "nitrato n no3",
    "nitrogeno de nitrato": "nitrato n no3",
    "nitrato n no3": "nitrato n no3",
    "dbo5": "dbo5",
    "demanda biologico de oxigeno tras 5 dias de reaccion": "dbo5",
    "solidos disueltos totales laboratorio": "solidos disueltos totales",
    "solidos disueltos totales terreno": "solidos disueltos totales",
    "temperatura": "temperatura del agua",
    "temperatura del agua": "temperatura del agua",
}


def canonical_param(name: str) -> str:
    key = norm_name(name)
    return PARAM_ALIASES.get(key, key)


def load_cities() -> dict:
    cities = read_json(DATA / "cities.json")
    if not cities:
        raise SystemExit("data/cities.json is missing — run scripts/fetch_dga.py "
                         "or restore the committed registry first.")
    return cities


def ensure_dirs() -> None:
    for d in (STATIONS_DIR, LIVE_DIR, LATEST_DIR, HISTORY_DIR):
        d.mkdir(parents=True, exist_ok=True)
