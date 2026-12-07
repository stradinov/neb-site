"""Colecta los clones de stradinov/neb y los fusiona en data/clones.json.

GitHub solo conserva 14 días de tráfico: este archivo es la única copia del historial.
El token llega por la variable NEB_TRAFFIC_TOKEN y nunca se imprime; tampoco las
cabeceras ni la respuesta cruda.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = "stradinov/neb"
API = "https://api.github.com"
TOKEN_ENV = "NEB_TRAFFIC_TOKEN"
# Misma hora que build.py: centro de México, sin horario de verano.
TZ = timezone(timedelta(hours=-6))
MAX_COUNT = 10_000_000
MAX_DAYS = 31
WINDOW_DAYS = 20  # la ventana de la API es de 14 días; margen por zona horaria y retrasos
TOKEN_RE = re.compile(r"[A-Za-z0-9_]{1,255}")

DAY_RE = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})T00:00:00Z")
DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class CollectError(Exception):
    """La colecta no puede continuar; data/clones.json no se toca."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Un redireccionamiento llevaría el token a otro destino."""

    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def fetch(token: str, opener=_OPENER) -> dict:
    request = urllib.request.Request(
        f"{API}/repos/{REPO}/traffic/clones?per=day",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + token,
            "User-Agent": "neb-site-collect",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with opener.open(request, timeout=30) as response:
            body = response.read()
    except urllib.error.HTTPError as error:
        raise CollectError(f"GitHub respondió {error.code} al pedir los clones") from None
    except (urllib.error.URLError, OSError, ValueError):
        # ValueError incluye una cabecera rechazada por http.client, cuyo mensaje citaría el token.
        raise CollectError("sin respuesta de GitHub al pedir los clones") from None
    try:
        return json.loads(body)
    except ValueError:
        raise CollectError("la respuesta de GitHub no es JSON") from None


def _count(value) -> int:
    if type(value) is not int or not 0 <= value <= MAX_COUNT:
        raise CollectError("cifra inválida en los datos de clones")
    return value


def _entry(value) -> dict:
    if not isinstance(value, dict):
        raise CollectError("formato inesperado en los datos de clones")
    return {"count": _count(value.get("count")), "uniques": _count(value.get("uniques"))}


def _day(value) -> str:
    if not isinstance(value, str) or not DATE_RE.fullmatch(value):
        raise CollectError("fecha inválida en los datos de clones")
    try:
        date.fromisoformat(value)
    except ValueError:
        raise CollectError("fecha inválida en los datos de clones") from None
    return value


def parse_payload(payload, today: date) -> tuple[dict, dict]:
    """Valida la respuesta de la API. Devuelve (total de 14 días, días)."""
    oldest, newest = today - timedelta(days=WINDOW_DAYS), today + timedelta(days=1)
    if not isinstance(payload, dict) or not isinstance(payload.get("clones"), list):
        raise CollectError("formato inesperado en la respuesta de clones")
    if len(payload["clones"]) > MAX_DAYS:
        raise CollectError("la respuesta de clones trae más días de los esperados")
    days = {}
    for item in payload["clones"]:
        if not isinstance(item, dict) or not isinstance(item.get("timestamp"), str):
            raise CollectError("formato inesperado en la respuesta de clones")
        match = DAY_RE.fullmatch(item["timestamp"])
        if not match:
            raise CollectError("fecha inesperada en la respuesta de clones")
        day = _day(match.group(1))
        # La API solo habla de los últimos 14 días: una fecha fuera de esa ventana no es suya.
        if not oldest <= date.fromisoformat(day) <= newest:
            raise CollectError("la respuesta de clones trae una fecha fuera de la ventana")
        days[day] = _entry(item)
    return _entry(payload), days


def load_store(path: Path) -> dict:
    """Lee el historial; si no existe, empieza vacío. Un archivo dañado detiene la colecta."""
    if not path.exists():
        return {"repo": REPO, "days": {}, "snapshots": {}}
    try:
        store = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise CollectError(f"{path.name} no se pudo leer; no se sobrescribe") from None
    if (not isinstance(store, dict) or not isinstance(store.get("days"), dict)
            or not isinstance(store.get("snapshots"), dict)):
        raise CollectError(f"{path.name} no tiene el formato esperado; no se sobrescribe")
    return {
        "repo": REPO,
        "days": {_day(key): _entry(value) for key, value in store["days"].items()},
        "snapshots": {_day(key): _entry(value) for key, value in store["snapshots"].items()},
    }


def merge(store: dict, payload, today: date) -> dict:
    """Fusiona una respuesta en el historial. Repetirla el mismo día deja el mismo resultado."""
    total, days = parse_payload(payload, today)
    merged = {key: dict(value) for key, value in store["days"].items()}
    for key, value in days.items():
        previous = merged.get(key, {"count": 0, "uniques": 0})
        # El conteo de un día solo crece: se conserva el mayor por si la ventana lo trae recortado.
        merged[key] = {
            "count": max(previous["count"], value["count"]),
            "uniques": max(previous["uniques"], value["uniques"]),
        }
    snapshots = {key: dict(value) for key, value in store["snapshots"].items()}
    snapshots[today.isoformat()] = total
    return {"repo": REPO, "days": merged, "snapshots": snapshots}


def dump(store: dict) -> str:
    return json.dumps(store, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None, today: date | None = None) -> int:
    parser = argparse.ArgumentParser(description="Colecta los clones de stradinov/neb.")
    parser.add_argument("--data", type=Path, default=ROOT / "data" / "clones.json")
    parser.add_argument("--input", help="respuesta de la API ya descargada (archivo o «-»); no usa el token")
    parser.add_argument("--dry-run", action="store_true", help="valida y resume, sin escribir")
    args = parser.parse_args(argv)
    today = today or datetime.now(TZ).date()
    try:
        if args.input:
            try:
                text = sys.stdin.read() if args.input == "-" else Path(args.input).read_text(encoding="utf-8")
                payload = json.loads(text)
            except (OSError, ValueError):
                raise CollectError("la entrada no es JSON legible") from None
        else:
            token = os.environ.get(TOKEN_ENV, "").strip()
            if not token:
                raise CollectError(f"falta la variable {TOKEN_ENV}")
            if not TOKEN_RE.fullmatch(token):
                raise CollectError(f"{TOKEN_ENV} trae caracteres que un token no lleva")
            payload = fetch(token)
        before = load_store(args.data)
        after = merge(before, payload, today)
    except CollectError as error:
        print(f"colecta: {error}", file=sys.stderr)
        return 1
    total = after["snapshots"][today.isoformat()]
    summary = (f"colecta: {len(after['days'])} días en el historial; últimos 14 días: "
               f"{total['count']} clones, {total['uniques']} únicos")
    text = dump(after)
    if args.dry_run:
        print(summary + " (en seco, sin escribir)")
    elif args.data.exists() and args.data.read_text(encoding="utf-8") == text:
        print(summary + f"; {args.data.name} sin cambios")
    else:
        args.data.parent.mkdir(parents=True, exist_ok=True)
        tmp = args.data.with_name(args.data.name + ".tmp")
        tmp.write_text(text, encoding="utf-8", newline="\n")
        tmp.replace(args.data)
        print(summary + f"; {args.data.name} actualizado")
    return 0


if __name__ == "__main__":
    sys.exit(main())
