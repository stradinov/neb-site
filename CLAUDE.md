# CLAUDE.md

<!-- neb-profile: none -->

Sitio público de Neb (`https://neb.onibex.tech`): una página estática en español, generada con Python de la biblioteca estándar y publicada en GitHub Pages.

## Estructura

```
src/index.html      plantilla de la página, con marcadores {{ nombre }}
src/assets/         logos, fuentes autoalojadas, ícono
build.py            cifras + plantilla → dist/ (index.html, llms.txt, robots.txt, sitemap.xml)
collect.py          clones de la API de GitHub → fusión en data/clones.json
data/clones.json    historial diario de clones (GitHub lo borra a los 14 días)
tests/              unittest, sin red
```

Este repo es público. El plan aprobado y el registro de cada requerimiento no se versionan aquí (`changes/` está en `.gitignore`): viven en el repo privado de metodología de la organización, igual que los de `neb`.

## Comandos

```bash
py -m unittest discover -s tests          # pruebas (sin red)
py build.py --stats tests/fixtures/stats.json     # construir con datos de ejemplo
py build.py                                # construir con cifras reales (API pública de GitHub)
py -m http.server 8766 --directory dist    # ver el resultado
```

## Reglas

- Sin dependencias: solo biblioteca estándar. Sin framework, sin paso de empaquetado.
- La plantilla no lleva cifras escritas: toda cifra entra por un marcador y `build.py` la valida antes de escribirla.
- La página no hace peticiones a otros hosts al cargar (fuentes autoalojadas, sin analítica, sin widgets).
- El token de tráfico vive solo como secreto del ambiente `traffic` de Actions (`NEB_TRAFFIC_TOKEN`, ambiente restringido a `main`) y solo lo lee el trabajo `collect`. Nunca se escribe en el repo ni en un registro.
- Antes de subir, todo archivo nuevo se revisa contra la visibilidad del repo: nada de infraestructura interna, clientes ni rutas de otros repos.
- Vuelta atrás del dominio: primero se borra el `CNAME neb` de la zona, después se despublica Pages. Nunca al revés.
