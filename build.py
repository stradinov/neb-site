"""Genera el sitio de Neb: cifras + plantilla -> dist/.

Sin dependencias. Las cifras salen de la API pública de GitHub (o de un archivo
con --stats) y se validan antes de escribir nada: si una no valida, no hay dist/.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import os
import re
import shutil
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = "stradinov/neb"
API = "https://api.github.com"
BASE_URL = "https://neb.onibex.tech/"
# Centro de México, sin horario de verano desde 2022: las fechas de la página van en esta hora.
TZ = timezone(timedelta(hours=-6))
MAX_COUNT = 10_000_000
DIST_MARK = ".neb-site-dist"
GOOGLE_FILE = "google39c106832f86ad7a.html"  # verificación de Search Console; se copia tal cual
FIRST_RELEASE = date(2026, 6, 2)  # Neb 1.0.0

VERSION_RE = re.compile(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}")
DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
BASE_URL_RE = re.compile(r"https://[a-z0-9.-]+/(?:[A-Za-z0-9._~-]+/)*")
LAST_PAGE_RE = re.compile(r'[?&]page=([0-9]+)[^>]*>;\s*rel="last"')
SECTION_RE = re.compile(r"\{\{#([a-z_]+)\}\}(.*?)\{\{/\1\}\}", re.S)
MARKER_RE = re.compile(r"\{\{\{ ([a-z_]+) \}\}\}|\{\{ ([a-z_]+) \}\}")
SCRIPT_RE = re.compile(r"<script>(.*?)</script>", re.S)

MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre")
MESES_CORTOS = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")

DESCRIPCION = ("Plugin de código abierto para Claude Code: los agentes de IA trabajan con la metodología "
               "del equipo, con fases, puntos de aprobación y registros trazables.")


class BuildError(Exception):
    """La construcción no puede continuar; no se escribe dist/."""


# ---------------------------------------------------------------- cifras

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Un redireccionamiento llevaría la cabecera de autorización a otro destino."""

    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _get(path: str, accept: str = "application/vnd.github+json"):
    headers = {
        "Accept": accept,
        "User-Agent": "neb-site-build",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(API + path, headers=headers)
    try:
        with _OPENER.open(request, timeout=30) as response:
            return response.read(), response.headers
    except urllib.error.HTTPError as error:
        raise BuildError(f"GitHub respondió {error.code} en {path}") from None
    except (urllib.error.URLError, OSError):
        raise BuildError(f"sin respuesta de GitHub en {path}") from None


def fetch_stats(get=_get, now: datetime | None = None) -> dict:
    """Lee de la API pública las cifras de actividad de stradinov/neb."""
    now = now or datetime.now(TZ)
    try:
        raw, _ = get(f"/repos/{REPO}/contents/VERSION?ref=main", "application/vnd.github.raw")
        version = raw.decode("utf-8", "replace").strip()

        body, _ = get(f"/repos/{REPO}/commits?sha=main&path=VERSION&per_page=1")
        stamp = json.loads(body)[0]["commit"]["committer"]["date"]
        version_date = datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(TZ).date()

        body, _ = get(f"/repos/{REPO}/contents/changelog.d?ref=main")
        names = [entry["name"] for entry in json.loads(body)]
        if len(names) >= 1000:
            raise BuildError("changelog.d llegó al tope de 1000 entradas de la API de contenidos")
        releases = sum(1 for name in names if name.endswith(".md") and VERSION_RE.fullmatch(name[:-3]))

        body, headers = get(f"/repos/{REPO}/commits?sha=main&per_page=1")
        last = LAST_PAGE_RE.search(headers.get("Link") or "")
        commits = int(last.group(1)) if last else len(json.loads(body))
    except BuildError:
        raise
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, OverflowError):
        raise BuildError("la API de GitHub devolvió un formato inesperado") from None
    return {
        "version": version,
        "version_date": version_date.isoformat(),
        "releases": releases,
        "commits": commits,
        "cutoff": now.astimezone(TZ).date().isoformat(),
    }


def _count(value, name: str, minimum: int = 0) -> int:
    if type(value) is not int or not minimum <= value <= MAX_COUNT:
        raise BuildError(f"cifra inválida en «{name}»")
    return value


def _date(value, name: str) -> date:
    if not isinstance(value, str) or not DATE_RE.fullmatch(value):
        raise BuildError(f"fecha inválida en «{name}»")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise BuildError(f"fecha inválida en «{name}»") from None


def validate_stats(stats) -> dict:
    """Devuelve las cifras ya validadas; cualquier valor fuera de formato detiene la construcción."""
    if not isinstance(stats, dict):
        raise BuildError("las cifras no son un objeto")
    version = stats.get("version")
    if not isinstance(version, str) or not VERSION_RE.fullmatch(version):
        raise BuildError("versión inválida")
    version_date = _date(stats.get("version_date"), "version_date")
    cutoff = _date(stats.get("cutoff"), "cutoff")
    # La fecha del commit la escribe quien hace el commit: se acota a la vida del proyecto.
    if not FIRST_RELEASE <= version_date <= cutoff + timedelta(days=1):
        raise BuildError("la fecha de la versión está fuera de rango")
    return {
        "version": version,
        "version_date": version_date,
        "releases": _count(stats.get("releases"), "releases", 1),
        "commits": _count(stats.get("commits"), "commits", 1),
        "cutoff": cutoff,
    }


def load_clones(path: Path) -> dict | None:
    """Acumulado del historial diario guardado por collect.py, o None si todavía no hay colecta.

    «total» suma los clones de todos los días del historial, «since» es su primer día
    y «date», el día de la última colecta.
    """
    if not path.exists():
        return None
    try:
        store = json.loads(path.read_text(encoding="utf-8"))
        days, snapshots = store["days"], store["snapshots"]
        if not isinstance(days, dict) or not isinstance(snapshots, dict):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        raise BuildError(f"{path.name} no tiene el formato esperado") from None
    if not days or not snapshots:
        return None
    for key in snapshots:
        _date(key, "snapshots")
    total = 0
    for key, entry in days.items():
        _date(key, "days")
        if not isinstance(entry, dict):
            raise BuildError(f"{path.name} no tiene el formato esperado")
        total += _count(entry.get("count"), "days")
    return {"date": _date(max(snapshots), "snapshots"), "since": _date(min(days), "days"),
            "total": _count(total, "days")}


# ---------------------------------------------------------------- plantilla

def _long(day: date) -> str:
    return f"{day.day} de {MESES[day.month - 1]} de {day.year}"


def _short(day: date) -> str:
    return f"{day.day} {MESES_CORTOS[day.month - 1]} {day.year}"


def _n(value: int) -> str:
    return f"{value:,}"


def make_context(stats: dict, clones: dict | None, base_url: str, noindex: bool) -> dict:
    ctx = {
        "version": stats["version"],
        "version_date_short": _short(stats["version_date"]),
        "version_date_long": _long(stats["version_date"]),
        "releases": _n(stats["releases"]),
        "commits": _n(stats["commits"]),
        "cutoff_long": _long(stats["cutoff"]),
        "year": str(stats["cutoff"].year),
        "canonical": base_url,
        "noindex": "1" if noindex else "",
        "clones": "",
        "clones_total": "",
        "clones_since_long": "",
        "clones_date_long": "",
        "clones_stale": "",
    }
    if clones:
        ctx["clones"] = "1"
        ctx["clones_total"] = _n(clones["total"])
        ctx["clones_since_long"] = _long(clones["since"])
        ctx["clones_date_long"] = _long(clones["date"])
        ctx["clones_stale"] = "1" if clones["date"] < stats["cutoff"] else ""
    return ctx


def render(template: str, ctx: dict, escape=html.escape) -> str:
    """Resuelve secciones {{#x}}…{{/x}}, marcadores {{ x }} (con escape) y {{{ x }}} (sin escape)."""

    def section(match):
        name = match.group(1)
        if name not in ctx:
            raise BuildError(f"sección desconocida en la plantilla: {name}")
        return match.group(2) if ctx[name] else ""

    def marker(match):
        raw_name, name = match.group(1), match.group(2)
        key = raw_name or name
        if key not in ctx:
            raise BuildError(f"marcador desconocido en la plantilla: {key}")
        return ctx[key] if raw_name else escape(ctx[key])

    # Los nombres se validan sobre la plantilla completa: una sección apagada no esconde un error.
    for match in MARKER_RE.finditer(template):
        if (match.group(1) or match.group(2)) not in ctx:
            raise BuildError(f"marcador desconocido en la plantilla: {match.group(1) or match.group(2)}")
    text = SECTION_RE.sub(section, template)
    if "{{" in MARKER_RE.sub("", text):
        raise BuildError("la plantilla tiene un marcador mal escrito")
    return MARKER_RE.sub(marker, text)


def json_ld(stats: dict, base_url: str) -> str:
    data = {
        "@context": "https://schema.org",
        "@type": "SoftwareSourceCode",
        "name": "Neb",
        "description": DESCRIPCION,
        "url": base_url,
        "codeRepository": f"https://github.com/{REPO}",
        "license": "https://opensource.org/licenses/MIT",
        "version": stats["version"],
        "dateModified": stats["version_date"].isoformat(),
        "inLanguage": "es",
        "author": {"@type": "Organization", "name": "Onibex", "url": "https://www.onibex.com"},
    }
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    # Un «<» dentro de los datos no debe poder cerrar el bloque <script>.
    return text.replace("<", chr(92) + "u003c")


def content_policy(template: str) -> str:
    """Política de contenido con el hash del único script en línea de la plantilla."""
    scripts = SCRIPT_RE.findall(template)
    if len(scripts) != 1 or "{{" in scripts[0]:
        raise BuildError("la plantilla debe llevar exactamente un script en línea, sin marcadores")
    digest = base64.b64encode(hashlib.sha256(scripts[0].encode("utf-8")).digest()).decode("ascii")
    return (f"default-src 'self'; script-src 'sha256-{digest}'; object-src 'none'; "
            "base-uri 'none'; form-action 'none'")


# ---------------------------------------------------------------- salida

def _clear(out: Path) -> None:
    """Borra dist/ solo si lo creó este generador."""
    if not out.exists():
        return
    if not out.is_dir() or (any(out.iterdir()) and not (out / DIST_MARK).exists()):
        raise BuildError(f"{out} existe y no lo creó este generador; no se toca")
    shutil.rmtree(out)


def build(stats, clones: dict | None, out: Path, base_url: str = BASE_URL,
          noindex: bool = False, src: Path | None = None) -> dict:
    """Valida, renderiza en memoria y solo entonces escribe dist/. Devuelve el contexto usado."""
    src = src or ROOT / "src"
    if not BASE_URL_RE.fullmatch(base_url):
        raise BuildError("la URL base debe ser https, en minúsculas y terminar en «/»")
    stats = validate_stats(stats)
    ctx = make_context(stats, clones, base_url, noindex)

    template = (src / "index.html").read_text(encoding="utf-8")
    ctx["csp"] = content_policy(template)
    ctx["jsonld"] = json_ld(stats, base_url)
    files = {
        "index.html": render(template, ctx),
        "llms.txt": render((src / "llms.txt").read_text(encoding="utf-8"), ctx, escape=str),
    }
    if noindex:
        files["robots.txt"] = "User-agent: *\nDisallow: /\n"
    else:
        files["robots.txt"] = f"User-agent: *\nAllow: /\n\nSitemap: {base_url}sitemap.xml\n"
        files["sitemap.xml"] = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            f"<url><loc>{html.escape(base_url)}</loc><lastmod>{stats['cutoff'].isoformat()}</lastmod></url>\n"
            "</urlset>\n"
        )

    tmp = out.with_name(out.name + ".tmp")
    _clear(out)
    _clear(tmp)
    tmp.mkdir(parents=True)
    (tmp / DIST_MARK).write_text("", encoding="utf-8")
    shutil.copytree(src / "assets", tmp / "assets")
    shutil.copyfile(src / GOOGLE_FILE, tmp / GOOGLE_FILE)
    for name, text in files.items():
        (tmp / name).write_text(text, encoding="utf-8", newline="\n")
    tmp.rename(out)
    return ctx


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Genera el sitio de Neb en dist/.")
    parser.add_argument("--stats", type=Path, help="archivo JSON con las cifras (sin red)")
    parser.add_argument("--clones", type=Path, default=ROOT / "data" / "clones.json")
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--base-url", default=BASE_URL)
    parser.add_argument("--noindex", action="store_true", help="para el ambiente de revisión")
    args = parser.parse_args(argv)
    try:
        if args.stats:
            try:
                stats = json.loads(args.stats.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise BuildError(f"no se pudo leer {args.stats}") from None
        else:
            stats = fetch_stats()
        clones = load_clones(args.clones)
        ctx = build(stats, clones, args.out, args.base_url, args.noindex)
    except BuildError as error:
        print(f"construcción: {error}", file=sys.stderr)
        try:
            _clear(args.out)
        except BuildError:
            pass
        return 1
    clones_text = (f"{ctx['clones_total']} descargas desde el {ctx['clones_since_long']} (al {ctx['clones_date_long']})"
                   if ctx["clones"] else "descargas sin dato")
    print(f"construcción: Neb {ctx['version']} ({ctx['version_date_long']}) · {ctx['releases']} versiones · "
          f"{ctx['commits']} commits · {clones_text} · corte {ctx['cutoff_long']} · salida: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
