#!/usr/bin/env python3
"""Prototipo idea 1: alertas proactivas (digest de nuevas alertas de agua y aire).

Lee los JSON estáticos del monitor, detecta alertas nuevas respecto de un estado
guardado y arma un digest para Telegram / webhook / stdout. Pensado para
ejecutarse como paso adicional de GitHub Actions (ver test/idea1/index.html).

Ejemplos:
  python test/idea1/notify_alerts.py --dry-run
  TELEGRAM_BOT_TOKEN=... TELEGRAM_CHAT_ID=... \
    python test/idea1/notify_alerts.py --channel telegram
  WEBHOOK_URL=https://... python test/idea1/notify_alerts.py --channel webhook

El estado se guarda en test/idea1/state/last_alerts.json (no versionado).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WATER_ALERTS = ROOT / "water_monitor" / "data" / "alerts.json"
AIR_DATA = ROOT / "air_monitor" / "data" / "air.json"
DEFAULT_STATE = Path(__file__).resolve().parent / "state" / "last_alerts.json"

SEV_ORDER = {"alert": 3, "watch": 2, "ok": 1}
SEV_LABEL = {"alert": "🔴 ALERTA", "watch": "🟠 VIGILANCIA", "ok": "OK"}


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def pct_over_limit(a: dict):
    """Exceso porcentual sobre el límite (positivo si lo supera)."""
    p = a.get("pct_over_limit")
    if p is not None:
        try:
            return round(float(p), 2)
        except (TypeError, ValueError):
            pass
    try:
        v = float(a.get("value"))
        l = float(a.get("limit"))
    except (TypeError, ValueError):
        return None
    if l == 0:
        return None
    is_min = a.get("limit_type") in ("min", "baseline_low")
    return round(((l - v) if is_min else (v - l)) / abs(l) * 100, 2)


def alert_key(domain: str, a: dict) -> str:
    raw = "|".join(str(a.get(k, "")) for k in (
        "kind", "station_id", "parameter", "parameter_key", "timestamp",
        "norm", "message",
    ))
    return f"{domain}:{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:16]}"


def collect_alerts(min_severity: str) -> list[dict]:
    min_rank = SEV_ORDER.get(min_severity, 2)
    out: list[dict] = []

    water = load_json(WATER_ALERTS, {})
    for a in water.get("alerts", []):
        if a.get("stale"):
            continue
        sev = a.get("severity") or "watch"
        if SEV_ORDER.get(sev, 0) < min_rank:
            continue
        out.append({
            "domain": "agua",
            "key": alert_key("agua", a),
            "severity": sev,
            "title": a.get("station_name") or a.get("station_id") or "Estación",
            "parameter": a.get("parameter") or a.get("parameter_key") or "",
            "value": a.get("value"),
            "unit": a.get("unit") or "",
            "limit": a.get("limit"),
            "times_limit": a.get("times_limit"),
            "pct_over_limit": pct_over_limit(a),
            "norm": a.get("norm") or "",
            "message": a.get("message") or "",
            "timestamp": a.get("timestamp") or "",
            "city": (a.get("city") or "Santiago"),
        })

    air = load_json(AIR_DATA, {})
    for a in air.get("alerts", []):
        sev = a.get("severity") or "watch"
        if SEV_ORDER.get(sev, 0) < min_rank:
            continue
        out.append({
            "domain": "aire",
            "key": alert_key("aire", a),
            "severity": sev,
            "title": a.get("station_name") or a.get("station_id") or "Estación",
            "parameter": a.get("parameter") or "",
            "value": a.get("value"),
            "unit": a.get("unit") or "",
            "limit": a.get("limit"),
            "times_limit": a.get("times_limit"),
            "pct_over_limit": pct_over_limit(a),
            "norm": a.get("norm") or "",
            "message": (
                f"{a.get('parameter', '')} = {a.get('value')} {a.get('unit', '')} "
                f"vs {a.get('norm', '')}"
            ),
            "timestamp": a.get("timestamp") or "",
            "city": "Aire nacional (SINCA)",
        })
    out.sort(key=lambda x: (-SEV_ORDER.get(x["severity"], 0),
                            -(x.get("times_limit") or 0)))
    return out


def format_digest(new_alerts: list[dict], all_alerts: list[dict], include_watch: bool) -> str:
    lines = [f"🌊🌬️ OpenWAQ Chile — alertas nuevas {now_utc()}", ""]
    if not new_alerts:
        lines.append("Sin alertas nuevas en este ciclo.")
    for a in new_alerts:
        head = f"{SEV_LABEL.get(a['severity'], a['severity'])} · {a['domain'].upper()} · {a['title']}"
        lines.append(head)
        detail = f"  {a['parameter']} = {a['value']} {a['unit']}".rstrip()
        if a.get("limit") is not None:
            detail += f" (límite {a['limit']})"
        if a.get("times_limit"):
            detail += f" ×{a['times_limit']}"
        if a.get("pct_over_limit") is not None:
            pct = float(a["pct_over_limit"])
            pct_txt = f"{pct:.0f}" if abs(pct) >= 1000 else f"{pct:.1f}" if abs(pct) >= 10 else f"{pct:.2f}"
            detail += f" (+{pct_txt}% sobre el límite CR)"
        lines.append(detail)
        if a.get("norm"):
            lines.append(f"  Norma: {a['norm']}")
        if a.get("timestamp"):
            lines.append(f"  Fecha: {a['timestamp']}")
        lines.append("")
    if not include_watch:
        lines.append("(solo alertas; usa --include-watch para incluir vigilancia)")
    counts = {"alert": 0, "watch": 0}
    for a in all_alerts:
        counts[a["severity"]] = counts.get(a["severity"], 0) + 1
    lines.append(
        f"Resumen actual: {counts.get('alert', 0)} alertas · "
        f"{counts.get('watch', 0)} vigilancia · "
        f"{len(new_alerts)} nuevas en este ciclo"
    )
    lines.append("Detalle: https://sergiolucero.github.io/monitores/water_monitor/")
    return "\n".join(lines)


def send_telegram(text: str) -> None:
    import requests

    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        raise SystemExit("faltan TELEGRAM_BOT_TOKEN y/o TELEGRAM_CHAT_ID")
    r = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
        timeout=30,
    )
    r.raise_for_status()


def send_webhook(text: str, alerts: list[dict]) -> None:
    import requests

    url = os.environ.get("WEBHOOK_URL")
    if not url:
        raise SystemExit("falta WEBHOOK_URL")
    r = requests.post(url, json={"text": text, "alerts": alerts}, timeout=30)
    r.raise_for_status()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE)
    parser.add_argument("--channel", choices=["stdout", "telegram", "webhook"],
                        default="stdout")
    parser.add_argument("--min-severity", choices=["watch", "alert"], default="alert",
                        help="severidad mínima (por defecto alert)")
    parser.add_argument("--include-watch", action="store_true",
                        help="incluye vigilancia en el digest")
    parser.add_argument("--all", action="store_true",
                        help="ignora el estado y muestra todas las alertas actuales")
    parser.add_argument("--no-save", action="store_true",
                        help="no actualizar el estado")
    parser.add_argument("--dry-run", action="store_true",
                        help="no envía nada; imprime el digest")
    parser.add_argument("--format", choices=["text", "json"], default="text")
    args = parser.parse_args()

    min_sev = "watch" if args.include_watch else args.min_severity
    alerts = collect_alerts(min_sev)
    state = {} if args.all else load_json(args.state, {})
    seen = set(state.get("keys", []))
    new_alerts = [a for a in alerts if a["key"] not in seen]

    text = format_digest(new_alerts, alerts, args.include_watch)
    payload = {
        "generated_utc": now_utc(),
        "new_count": len(new_alerts),
        "total_count": len(alerts),
        "new_alerts": new_alerts,
        "text": text,
    }

    if args.dry_run or args.channel == "stdout":
        if args.format == "json":
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(text)
    else:
        if args.channel == "telegram":
            send_telegram(text)
        elif args.channel == "webhook":
            send_webhook(text, new_alerts)
        print(f"[idea1] digest enviado por {args.channel}: "
              f"{len(new_alerts)} alertas nuevas / {len(alerts)} activas")

    if not args.no_save and not args.dry_run:
        args.state.parent.mkdir(parents=True, exist_ok=True)
        keys = sorted(seen | {a["key"] for a in alerts})
        args.state.write_text(
            json.dumps({"updated_utc": now_utc(), "keys": keys}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
