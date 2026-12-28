"""Utilidades compartidas del flujo de datos de Cosechas (impacto minería)."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent          # .../cosechas
REPO = ROOT.parent                                      # .../monitores
DATA = ROOT / "data"

USER_AGENT = (
    "openwaq-cosechas-monitor/1.0 (static dashboard; public open data)"
)

# Regiones del Valle Central de Chile en el Censo Agropecuario (CIREN/ODEPA)
REGIONES = (
    "Región de Valparaíso",
    "Región Metropolitana de Santiago",
    "Región del Libertador General Bernardo O'Higgins",
)
REGION_SHORT = {
    "Región de Valparaíso": "Valparaíso",
    "Región Metropolitana de Santiago": "Metropolitana",
    "Región del Libertador General Bernardo O'Higgins": "O'Higgins",
}

CIREN_AGRO = (
    "https://esri.ciren.cl/server/rest/services/IDEMINAGRI/"
    "CENSO_AGROPECUARIO/MapServer"
)
CIREN_RIEGO = (
    "https://esri.ciren.cl/server/rest/services/IDEMINAGRI/"
    "INFRAESTRUCTURA_DE_RIEGO_CIREN/MapServer"
)
DGA_QUALITY_LAYER = (
    "https://services3.arcgis.com/aSoEm9TBK2shtWjP/arcgis/rest/services/"
    "Estaciones_de_Calidad_de_Aguas/FeatureServer/0/query"
)

# Cuencas del estudio (códigos DGA): Aconcagua, Maipo-Mapocho, Rapel (Cachapoal)
CUENCAS = {"054": "Río Aconcagua", "057": "Río Maipo-Mapocho", "060": "Río Rapel (Cachapoal)"}


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def http_get(url: str, params: dict | None = None, timeout: int = 90,
             retries: int = 2) -> requests.Response:
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            r = requests.get(url, params=params, timeout=timeout,
                             headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
            r.raise_for_status()
            return r
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            if attempt < retries:
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"GET {url} falló: {last_err}")


def arcgis_page(url: str, params: dict, page: int = 500,
                max_records: int = 40000) -> list[dict]:
    """Recorre paginado un MapServer/FeatureServer/query y devuelve las features."""
    features: list[dict] = []
    offset = 0
    while offset < max_records:
        q = dict(params)
        q.update({"resultOffset": offset, "resultRecordCount": page, "f": "json"})
        payload = http_get(url, params=q, timeout=120).json()
        if "error" in payload:
            raise RuntimeError(f"ArcGIS: {payload['error']}")
        batch = payload.get("features", [])
        features.extend(batch)
        if (not payload.get("exceededTransferLimit") or len(batch) < page):
            break
        offset += len(batch)
    return features


def write_json(path: Path, obj, compact: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if compact:
        text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str)
    else:
        text = json.dumps(obj, ensure_ascii=False, indent=2, default=str)
    path.write_text(text, encoding="utf-8")


def read_json(path: Path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json_if_changed(path: Path, obj, stamp_key: str = "generated_utc",
                          compact: bool = True) -> bool:
    """Escribe el JSON solo si el contenido cambió, ignorando la marca de tiempo.

    Evita commits vacíos en las ejecuciones automáticas horarias cuando la
    fuente no cambió. Devuelve True si reescribió el archivo.
    """
    existing = read_json(path)
    if isinstance(existing, dict) and isinstance(obj, dict):
        ex_cmp = {k: v for k, v in existing.items() if k != stamp_key}
        obj_cmp = {k: v for k, v in obj.items() if k != stamp_key}
        if ex_cmp == obj_cmp:
            return False
    elif existing == obj:
        return False
    write_json(path, obj, compact=compact)
    return True


def ring_centroid(rings: list[list[list[float]]]) -> tuple[float | None, float | None]:
    """Centroide aproximado del anillo más grande (promedio de vértices)."""
    if not rings:
        return None, None
    ring = max(rings, key=len)
    if not ring:
        return None, None
    lon = sum(p[0] for p in ring) / len(ring)
    lat = sum(p[1] for p in ring) / len(ring)
    return round(lat, 5), round(lon, 5)
