"""Siembra fallas en una copia del repo y comprueba que las pruebas las detectan.

Una falla cuenta como detectada solo si la copia mutada corre el mismo número de
pruebas que la copia sana y alguna falla: un error de importación no cuenta.
"""
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

repo = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent

MUTACIONES = [
    ("cifra literal en la plantilla", "src/index.html",
     '<p class="num">{{ releases }}</p>', '<p class="num">145</p>'),
    ("versión sin validar", "build.py",
     'if not isinstance(version, str) or not VERSION_RE.fullmatch(version):', "if not isinstance(version, str):"),
    ("cifras sin validar", "build.py",
     "if type(value) is not int or not minimum <= value <= MAX_COUNT:", "if False:"),
    ("fecha de versión sin acotar", "build.py",
     "if not FIRST_RELEASE <= version_date <= cutoff + timedelta(days=1):", "if False:"),
    ("hash de la política equivocado", "build.py",
     'hashlib.sha256(scripts[0].encode("utf-8"))', 'hashlib.sha256(b"otro")'),
    ("valores sin escape", "build.py",
     "return ctx[key] if raw_name else escape(ctx[key])", "return ctx[key]"),
    ("JSON-LD sin proteger", "build.py",
     'return text.replace("<", chr(92) + "u003c")', "return text"),
    ("marcador mal escrito sin detectar", "build.py",
     'if "{{" in MARKER_RE.sub("", text):', "if False:"),
    ("marcador de sección apagada sin validar", "build.py",
     "    for match in MARKER_RE.finditer(template):", "    for match in ():"),
    ("fecha futura de clones mostrada", "build.py",
     'if clones["date"] < stats["cutoff"] else ""', 'if clones["date"] != stats["cutoff"] else ""'),
    ("dist a medias tras fallar", "build.py",
     "    stats = validate_stats(stats)\n    ctx = make_context",
     "    out.mkdir(parents=True, exist_ok=True)\n    stats = validate_stats(stats)\n    ctx = make_context"),
    ("temporal ajeno borrado", "build.py",
     "    _clear(tmp)\n", "    shutil.rmtree(tmp, ignore_errors=True)\n"),
    ("directorio ajeno borrado", "build.py",
     "if not out.is_dir() or (any(out.iterdir()) and not (out / DIST_MARK).exists()):", "if False:"),
    ("carpeta del núcleo fuera del diagrama", "src/index.html",
     '<p class="mono cap">tooling/</p>', '<p class="mono cap">tools/</p>'),
    ("carpeta del núcleo fuera de llms.txt", "src/llms.txt",
     "- `workflow/`:", "- workflow:"),
    ("estilo en línea", "src/index.html", '<h1 class="h1">', '<h1 class="h1" style="color:red">'),
    ("recurso de otro host", "src/index.html",
     '<link rel="stylesheet" href="assets/site.css">',
     '<link rel="stylesheet" href="assets/site.css"><link rel="stylesheet" href="HTTPS://fonts.googleapis.com/css2?family=Geist">'),
    ("fusión no idempotente", "collect.py",
     '"count": max(previous["count"], value["count"]),', '"count": previous["count"] + value["count"],'),
    ("token en el mensaje de error", "collect.py",
     'raise CollectError(f"GitHub respondió {error.code} al pedir los clones") from None',
     'raise CollectError(f"GitHub respondió {error.code} con {token}") from None'),
    ("token sin validar antes de la cabecera", "collect.py",
     "if not TOKEN_RE.fullmatch(token):", "if False:"),
    ("cabecera rechazada con traza", "collect.py",
     "except (urllib.error.URLError, OSError, ValueError):", "except (urllib.error.URLError, OSError):"),
    ("respuesta cruda impresa", "collect.py",
     'raise CollectError("formato inesperado en la respuesta de clones")\n    if len',
     'raise CollectError(f"formato inesperado: {payload}")\n    if len'),
    ("día fuera de la ventana aceptado", "collect.py",
     "if not oldest <= date.fromisoformat(day) <= newest:", "if False:"),
    ("historial dañado sobrescrito", "collect.py",
     'raise CollectError(f"{path.name} no se pudo leer; no se sobrescribe") from None',
     'return {"repo": REPO, "days": {}, "snapshots": {}}'),
    ("clones sin validar al construir", "build.py",
     'total += _count(entry.get("count"), "days")', 'total += entry.get("count")'),
    ("acumulado que se queda con un solo día", "build.py",
     'total += _count(entry.get("count"), "days")', 'total = _count(entry.get("count"), "days")'),
    ("acumulado sin tope", "build.py",
     '"total": _count(total, "days")}', '"total": total}'),
    ("fecha de inicio que no es el primer día", "build.py",
     '"since": _date(min(days), "days")', '"since": _date(max(days), "days")'),
]


def run(cwd: Path) -> tuple[bool, int]:
    """Corre las pruebas. Devuelve (pasaron, cuántas corrieron)."""
    result = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"],
                            cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    ran = re.search(r"^Ran ([0-9]+) tests?", result.stderr, re.M)
    return result.returncode == 0, int(ran.group(1)) if ran else 0


sin_detectar = []
with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp) / "base"
    shutil.copytree(repo, base, ignore=shutil.ignore_patterns(".git", "dist", "dist.tmp", "__pycache__"))
    ok, total = run(base)
    if not ok or total == 0:
        sys.exit("la copia sin mutar debe pasar todas sus pruebas")
    print(f"copia sana: {total} pruebas en verde")
    for nombre, archivo, viejo, nuevo in MUTACIONES:
        copia = Path(tmp) / "mut"
        if copia.exists():
            shutil.rmtree(copia)
        shutil.copytree(base, copia)
        ruta = copia / archivo
        texto = ruta.read_text(encoding="utf-8")
        if texto.count(viejo) != 1:
            print(f"NO APLICA     {nombre}: el texto a mutar aparece {texto.count(viejo)} veces")
            sin_detectar.append(nombre)
            continue
        ruta.write_text(texto.replace(viejo, nuevo), encoding="utf-8", newline="\n")
        ok, ran = run(copia)
        if ok:
            estado = "SIN DETECTAR "
        elif ran != total:
            estado = "NO CORRIÓ    "
        else:
            estado = "detectada    "
        print(estado + " " + nombre)
        if estado.strip() != "detectada":
            sin_detectar.append(nombre)

print(f"{len(MUTACIONES) - len(sin_detectar)} de {len(MUTACIONES)} fallas sembradas detectadas")
sys.exit(1 if sin_detectar else 0)
