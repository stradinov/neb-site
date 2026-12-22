# neb-site

Sitio público de [Neb](https://github.com/stradinov/neb), la metodología de trabajo para Claude Code: <https://neb.onibex.tech>.

Una sola página estática en español. La genera `build.py` con Python de la biblioteca estándar, sin dependencias ni framework, y la publica GitHub Pages.

## Cómo funciona

| Pieza | Qué hace |
|---|---|
| `src/index.html`, `src/llms.txt` | Plantillas. Las cifras entran por marcadores `{{ nombre }}`; ninguna va escrita |
| `src/assets/` | Hoja de estilos, fuentes Geist y Geist Mono autoalojadas (licencia OFL), logo e ícono |
| `build.py` | Lee las cifras de la API pública de GitHub, las valida y escribe `dist/` |
| `collect.py` | Lee los clones del repositorio y los fusiona en `data/clones.json` |
| `data/clones.json` | Historial diario de clones. GitHub solo conserva 14 días; esta es la única copia |
| `.github/workflows/publish.yml` | Cada día, y en cada `push` a `main`: colecta, confirma los datos, construye y publica |

Las cifras de la página (versión, fecha, versiones publicadas, commits) se consultan en cada construcción y no se guardan. El total de descargas y actualizaciones es la suma de los clones diarios del historial, desde su primer día; la página muestra la fecha de la última colecta cuando no coincide con la fecha de corte.

La página no hace peticiones a otros hosts al cargar: sin analítica, sin fuentes externas, sin widgets.

## Uso local

```bash
py -m unittest discover -s tests                 # pruebas, sin red
py build.py --stats tests/fixtures/stats.json    # construir con cifras de ejemplo
py build.py                                      # construir con las cifras reales
py -m http.server 8766 --directory dist          # verla en http://localhost:8766
py tests/mutaciones.py                           # sembrar fallas y comprobar que las pruebas las detectan
```

Colecta sin token, a partir de una respuesta ya descargada:

```bash
gh api "repos/stradinov/neb/traffic/clones?per=day" > respuesta.json
py collect.py --input respuesta.json --dry-run
```

## Seguridad

- **Datos externos.** Todo lo que llega de la API se valida antes de escribirse: la versión contra un patrón estricto, las cifras como enteros, las fechas como fechas. Si algo no valida, la construcción falla y no queda `dist/`.
- **Política de contenido.** GitHub Pages no permite fijar cabeceras, así que la política va en un `<meta>`: `default-src 'self'` y un único script en línea admitido por su hash. No hay estilos en línea.
- **Token de tráfico.** El secreto `NEB_TRAFFIC_TOKEN` es un token de acceso personal detallado, limitado al repositorio `stradinov/neb`, con el permiso «Administration: read» (GitHub no ofrece uno menor para el tráfico) y sin vencimiento: se revoca a mano en la cuenta. Se guarda como secreto del ambiente `traffic`, restringido a la rama `main`, y solo lo lee el trabajo `collect`; los trabajos que construyen y publican no lo reciben. `collect.py` no imprime el token, las cabeceras ni la respuesta cruda, y no sigue redirecciones.
- **Si la colecta falla** (token revocado, API caída), el flujo queda marcado con error y la página se publica con el último dato guardado.
- **Dominio.** Para retirar el sitio, primero se borra el registro `CNAME neb` de la zona y después se despublica Pages. En el orden inverso, otra cuenta podría reclamar el subdominio.

## Licencia

MIT. Las fuentes Geist y Geist Mono se distribuyen bajo la SIL Open Font License 1.1 (`src/assets/fonts/OFL-*.txt`).

Contacto: <robot@onibex.com>
