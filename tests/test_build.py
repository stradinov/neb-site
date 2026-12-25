"""Pruebas de build.py. Sin red: las cifras salen de tests/fixtures."""
import base64
import contextlib
import hashlib
import io
import json
import re
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
# Cifras escritas en el diseño original: ninguna debe llegar a la página.
LITERALES_DEL_DISENO = ("8.7.0", ">145<", ">217<", ">95<", "Las 145", "5 dic 2026", "6 de diciembre de 2026")


def stats(**changes):
    data = json.loads((FIXTURES / "stats.json").read_text(encoding="utf-8"))
    data.update(changes)
    return data


class BuildCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.out = Path(self._tmp.name) / "dist"

    def build(self, data=None, clones=True, **kwargs):
        loaded = build.load_clones(FIXTURES / "clones.json") if clones is True else clones
        build.build(data or stats(), loaded, self.out, **kwargs)
        return (self.out / "index.html").read_text(encoding="utf-8")


class TestPagina(BuildCase):
    def test_cifras_en_la_pagina(self):
        page = self.build()
        for esperado in ("v9.9.9 · 30 nov 2026 · licencia MIT",
                         '<p class="num">9.9.9</p>',
                         "Versión actual, del 30 de noviembre de 2026",
                         '<p class="num">321</p>',
                         '<p class="num">1,654</p>',
                         '<p class="num">15</p>',
                         "Total de descargas y actualizaciones desde el 30 de noviembre de 2026. No equivale a personas",
                         "Corte: 1 de diciembre de 2026.",
                         "Las 321 versiones de Neb",
                         "Las 321 versiones, con el detalle",
                         "© 2026 Onibex"):
            self.assertIn(esperado, page)

    def test_sin_marcadores_ni_cifras_del_diseno(self):
        page = self.build()
        self.assertNotIn("{{", page)
        llms = (self.out / "llms.txt").read_text(encoding="utf-8")
        self.assertNotIn("{{", llms)
        for literal in LITERALES_DEL_DISENO:
            self.assertNotIn(literal, page)
            self.assertNotIn(literal, llms)

    def test_introduccion_y_carpetas_del_nucleo(self):
        page = self.build()
        llms = (self.out / "llms.txt").read_text(encoding="utf-8")
        self.assertIn('<section id="que-es"', page)
        self.assertIn('href="#que-es"', page)
        self.assertLess(page.index('id="que-es"'), page.index('id="problema"'))
        self.assertIn("## Qué es Neb", llms)
        for carpeta in ("general/", "methodology/", "process/", "workflow/", "tooling/"):
            self.assertIn(f'<p class="mono cap">{carpeta}</p>', page)
            self.assertIn(f"`{carpeta}`", llms)

    def test_la_plantilla_no_lleva_cifras_escritas(self):
        template = (ROOT / "src" / "index.html").read_text(encoding="utf-8")
        for literal in LITERALES_DEL_DISENO:
            self.assertNotIn(literal, template)
        self.assertNotRegex(template, r'class="num">[0-9]')

    def test_llms_y_json_ld_llevan_las_mismas_cifras(self):
        page = self.build()
        llms = (self.out / "llms.txt").read_text(encoding="utf-8")
        for esperado in ("Versión actual: 9.9.9, del 30 de noviembre de 2026",
                         "desde junio de 2026: 321",
                         "Commits en la rama principal: 1,654",
                         "al 1 de diciembre de 2026: 15. No equivale a personas",
                         "Corte: 1 de diciembre de 2026.",
                         "robot@onibex.com"):
            self.assertIn(esperado, llms)
        block = re.search(r'<script type="application/ld\+json">(.*?)</script>', page, re.S).group(1)
        data = json.loads(block)
        self.assertEqual(data["@type"], "SoftwareSourceCode")
        self.assertEqual(data["version"], "9.9.9")
        self.assertEqual(data["dateModified"], "2026-11-30")
        self.assertEqual(data["url"], "https://neb.onibex.tech/")

    def test_archivos_de_salida(self):
        self.build()
        names = sorted(p.name for p in self.out.iterdir())
        self.assertEqual(names, [build.DIST_MARK, "assets", build.GOOGLE_FILE, "index.html", "llms.txt", "robots.txt",
                                 "sitemap.xml"])
        self.assertEqual((self.out / build.GOOGLE_FILE).read_bytes(),
                         b"google-site-verification: google39c106832f86ad7a.html")
        self.assertIn("Sitemap: https://neb.onibex.tech/sitemap.xml", (self.out / "robots.txt").read_text())
        sitemap = (self.out / "sitemap.xml").read_text()
        self.assertIn("<loc>https://neb.onibex.tech/</loc><lastmod>2026-12-01</lastmod>", sitemap)
        for asset in ("site.css", "icon.svg", "onibex-logo-blanco.png",
                      "fonts/geist-latin.woff2", "fonts/geist-mono-latin.woff2"):
            self.assertTrue((self.out / "assets" / asset).is_file(), asset)

    def test_ambiente_de_revision(self):
        page = self.build(base_url="https://stradinov.github.io/neb-site/", noindex=True)
        self.assertIn('<meta name="robots" content="noindex">', page)
        self.assertIn('<link rel="canonical" href="https://stradinov.github.io/neb-site/">', page)
        self.assertEqual((self.out / "robots.txt").read_text(), "User-agent: *\nDisallow: /\n")
        self.assertFalse((self.out / "sitemap.xml").exists())

    def test_sin_noindex_por_omision(self):
        self.assertNotIn("noindex", self.build())


class TestEstrellas(BuildCase):
    def test_el_encabezado_no_lleva_boton_de_estrella(self):
        page = self.build()
        encabezado = page[page.index("<header"):page.index("</header>")]
        self.assertNotIn("github.com", encabezado)
        self.assertNotIn("strella", encabezado)
        self.assertNotIn("Estrella en GitHub", page)
        self.assertEqual(page.count("Dar una estrella"), 2)


class TestClones(BuildCase):
    def test_sin_colecta_no_hay_cifra_de_clones(self):
        page = self.build(clones=None)
        self.assertNotIn("Total de descargas", page)
        self.assertNotIn("descargas al", page)
        self.assertNotIn("Total de descargas", (self.out / "llms.txt").read_text(encoding="utf-8"))

    def test_la_cifra_es_el_acumulado_del_historial(self):
        self.assertEqual(build.load_clones(FIXTURES / "clones.json"),
                         {"date": build.date(2026, 12, 1), "since": build.date(2026, 11, 30), "total": 15})
        page = self.build()
        for ausente in ("Clones únicos", "últimos 14 días", '<p class="num">77</p>', '<p class="num">201</p>'):
            self.assertNotIn(ausente, page)
        llms = (self.out / "llms.txt").read_text(encoding="utf-8")
        self.assertIn("- Total de descargas y actualizaciones (clones del repositorio) del 30 de noviembre de 2026 "
                      "al 1 de diciembre de 2026: 15. No equivale a personas", llms)
        self.assertNotIn("Clones únicos", llms)

    def test_el_acumulado_suma_los_dias_que_ya_salieron_de_la_ventana(self):
        dias = {f"2026-{mes:02d}-{dia:02d}": {"count": 100, "uniques": 1}
                for mes in (10, 11) for dia in range(1, 31)}
        path = Path(self._tmp.name) / "clones.json"
        path.write_text(json.dumps({"days": dias, "snapshots": {"2026-12-01": {"count": 5, "uniques": 1}}}),
                        encoding="utf-8")
        clones = build.load_clones(path)
        self.assertEqual(clones, {"date": build.date(2026, 12, 1), "since": build.date(2026, 10, 1), "total": 6000})
        page = self.build(clones=clones)
        self.assertIn('<p class="num">6,000</p>', page)
        self.assertIn("desde el 1 de octubre de 2026", page)

    def test_historial_sin_dias_no_muestra_cifra(self):
        path = Path(self._tmp.name) / "clones.json"
        path.write_text('{"days": {}, "snapshots": {"2026-12-01": {"count": 0, "uniques": 0}}}', encoding="utf-8")
        self.assertIsNone(build.load_clones(path))

    def test_colecta_atrasada_muestra_su_fecha(self):
        page = self.build(stats(cutoff="2026-12-05"))
        self.assertIn("Corte: 5 de diciembre de 2026; descargas al 1 de diciembre de 2026.", page)

    def test_colecta_al_dia_no_repite_fecha(self):
        self.assertNotIn("descargas al", self.build())

    def test_colecta_posterior_al_corte_no_muestra_fecha_futura(self):
        page = self.build(stats(cutoff="2026-11-30"))
        self.assertIn("Corte: 30 de noviembre de 2026.", page)
        self.assertNotIn("descargas al", page)

    def test_archivo_inexistente(self):
        self.assertIsNone(build.load_clones(self.out / "no-existe.json"))

    def test_archivo_danado_detiene(self):
        foto = '"snapshots": {"2026-12-01": {"count": 1, "uniques": 1}}'
        for texto in ("{", "[]", '{"snapshots": []}', "{" + foto + "}", '{"days": [], ' + foto + "}",
                      '{"days": {"2026-12-01": {"count": "77"}}, ' + foto + "}",
                      '{"days": {"2026-12-01": {"count": true}}, ' + foto + "}",
                      '{"days": {"2026-12-01": {"uniques": 7}}, ' + foto + "}",
                      '{"days": {"2026-12-01": 7}, ' + foto + "}",
                      '{"days": {"ayer": {"count": 7}}, ' + foto + "}",
                      '{"days": {"2026-12-01": {"count": 7}}, "snapshots": {"ayer": {"count": 7}}}',
                      '{"days": {"2026-11-30": {"count": 9000000}, "2026-12-01": {"count": 9000000}}, ' + foto + "}"):
            path = Path(self._tmp.name) / "clones.json"
            path.write_text(texto, encoding="utf-8")
            with self.assertRaises(build.BuildError, msg=texto):
                build.load_clones(path)


class TestDatosHostiles(BuildCase):
    def assert_falla(self, data):
        with self.assertRaises(build.BuildError):
            build.build(data, None, self.out)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.out.with_name("dist.tmp").exists())

    def test_version_hostil(self):
        for version in ("8.11.0<script>", "8.11", "8.11.0\n", " 8.11.0", "v8.11.0", "8.11.0-rc1", "", None, 8,
                        "８.11.0", "1.2.3.4"):
            self.assert_falla(stats(version=version))

    def test_cifras_hostiles(self):
        for campo in ("releases", "commits"):
            for valor in ("12", 1.5, -1, True, None, 10**9, "<b>1</b>"):
                self.assert_falla(stats(**{campo: valor}))
        self.assert_falla(stats(releases=0))
        self.assert_falla(stats(commits=0))

    def test_fechas_hostiles(self):
        for campo in ("version_date", "cutoff"):
            for valor in ("2026-13-01", "2026-12-01T00:00:00Z", "1 dic", "", None, 20261201, "2026-12-01<"):
                self.assert_falla(stats(**{campo: valor}))

    def test_cifras_que_no_son_objeto(self):
        self.assert_falla([1, 2])
        self.assert_falla("8.11.0")

    def test_url_base_hostil(self):
        for url in ("http://neb.onibex.tech/", "https://neb.onibex.tech", "https://x/\"><script>", "javascript:alert(1)/"):
            with self.assertRaises(build.BuildError):
                build.build(stats(), None, self.out, base_url=url)
            self.assertFalse(self.out.exists())

    def test_main_falla_y_no_deja_dist(self):
        build.build(stats(), None, self.out)
        bad = Path(self._tmp.name) / "stats.json"
        bad.write_text(json.dumps(stats(version="8.11.0<script>")), encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = build.main(["--stats", str(bad), "--out", str(self.out), "--clones", str(self.out / "x.json")])
        self.assertEqual(code, 1)
        self.assertIn("versión inválida", err.getvalue())
        self.assertFalse(self.out.exists())

    def test_no_borra_un_directorio_ajeno(self):
        self.out.mkdir()
        (self.out / "importante.txt").write_text("x")
        with self.assertRaises(build.BuildError):
            build.build(stats(), None, self.out)
        self.assertTrue((self.out / "importante.txt").exists())

    def test_json_ld_no_puede_cerrar_el_script(self):
        data = build.validate_stats(stats())
        data["version"] = "</script><script>alert(1)</script>"
        text = build.json_ld(data, "https://neb.onibex.tech/")
        self.assertNotIn("<", text)
        self.assertEqual(json.loads(text)["version"], "</script><script>alert(1)</script>")

    def test_render_escapa_los_valores(self):
        out = build.render("<p>{{ x }}</p>{{{ x }}}", {"x": "<b>&\"'"})
        self.assertEqual(out, "<p>&lt;b&gt;&amp;&quot;&#x27;</p><b>&\"'")

    def test_render_rechaza_marcadores_desconocidos_o_mal_escritos(self):
        for template in ("{{ nada }}", "{{{ nada }}}", "{{#nada}}x{{/nada}}"):
            with self.assertRaisesRegex(build.BuildError, "desconocid", msg=template):
                build.render(template, {"x": "1"})
        for template in ("{{version}}", "{{x}}", "{{ x }} {{ X }}", "{{#x}}a{{#x}}b{{/x}}c{{/x}}", "{{#x}}sin cierre"):
            with self.assertRaisesRegex(build.BuildError, "mal escrito", msg=template):
                build.render(template, {"x": "1", "version": "1"})

    def test_render_valida_los_marcadores_de_una_seccion_apagada(self):
        with self.assertRaisesRegex(build.BuildError, "desconocid"):
            build.render("{{#apagada}}{{ nada }}{{/apagada}}", {"apagada": ""})
        self.assertEqual(build.render("a{{#apagada}}{{ x }}{{/apagada}}b", {"apagada": "", "x": "1"}), "ab")

    def test_no_borra_un_temporal_ajeno(self):
        tmp = self.out.with_name("dist.tmp")
        tmp.mkdir()
        (tmp / "importante.txt").write_text("x")
        with self.assertRaises(build.BuildError):
            build.build(stats(), None, self.out)
        self.assertTrue((tmp / "importante.txt").exists())

    def test_fecha_de_version_fuera_de_rango(self):
        for valor in ("0001-01-01", "2026-06-01", "2026-12-03", "9999-12-31"):
            self.assert_falla(stats(version_date=valor))
        build.validate_stats(stats(version_date="2026-06-02"))
        build.validate_stats(stats(version_date="2026-12-02"))


class TestPoliticaDeContenido(BuildCase):
    def test_hash_del_script_de_copiar(self):
        page = self.build()
        scripts = re.findall(r"<script>(.*?)</script>", page, re.S)
        self.assertEqual(len(scripts), 1)
        digest = base64.b64encode(hashlib.sha256(scripts[0].encode("utf-8")).digest()).decode()
        csp = re.search(r'http-equiv="Content-Security-Policy" content="([^"]*)"', page).group(1)
        csp = csp.replace("&#x27;", "'")
        self.assertIn(f"script-src 'sha256-{digest}'", csp)
        self.assertIn("default-src 'self'", csp)
        self.assertNotIn("unsafe", csp)

    def test_la_politica_va_antes_de_cualquier_recurso(self):
        page = self.build()
        self.assertLess(page.index("Content-Security-Policy"), page.index("<link"))
        self.assertLess(page.index("Content-Security-Policy"), page.index("<script"))

    def test_sin_estilos_ni_manejadores_en_linea(self):
        page = self.build()
        self.assertNotRegex(page, r"\sstyle=")
        self.assertNotIn("<style", page)
        self.assertNotRegex(page, r"\son[a-z]+=")
        self.assertNotIn("javascript:", page)

    def test_sin_recursos_de_otros_hosts(self):
        page = self.build()
        # Todo lo que el navegador carga solo: cualquier etiqueta que no sea un enlace <a>.
        tags = [t for t in re.findall(r"<[a-z][^>]*>", page, re.I) if not re.match(r"<a\s", t, re.I)]
        loaded = []
        for tag in tags:
            if re.search(r'rel=["\']?canonical', tag, re.I):
                continue
            loaded += re.findall(r'\b(?:href|src|srcset|data|poster|action)\s*=\s*["\']?([^"\'\s>]+)', tag, re.I)
        self.assertEqual(sorted(set(loaded)), ["assets/fonts/geist-latin.woff2", "assets/icon.svg",
                                               "assets/onibex-logo-blanco.png", "assets/site.css"])
        for tag in tags:
            if "<meta" in tag and re.search(r'property="og:url"|name="description"', tag):
                continue
            if re.search(r'rel=["\']?canonical', tag, re.I):
                continue
            self.assertNotRegex(tag, r"(?i)https?:|=\s*[\"']?//", tag)
        css = (self.out / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertNotRegex(css, r"url\(\s*['\"]?(?:https?:)?//")
        self.assertNotIn("@import", css)

    def test_plantilla_con_dos_scripts_falla(self):
        with self.assertRaises(build.BuildError):
            build.content_policy("<script>a()</script><script>b()</script>")
        with self.assertRaises(build.BuildError):
            build.content_policy("<p>sin script</p>")


class TestEnlaces(BuildCase):
    def test_contacto_y_destinos(self):
        page = self.build()
        self.assertIn('href="mailto:robot@onibex.com"', page)
        self.assertEqual(re.findall(r'href="mailto:([^"]+)"', page), ["robot@onibex.com"])
        hosts = set(re.findall(r'<a [^>]*href="https://([^/"]+)', page))
        self.assertEqual(hosts, {"github.com", "www.onibex.com"})
        self.assertIn("https://raw.githubusercontent.com/stradinov/neb/main/INSTALL.md</span>", page)

    def test_anclas_internas_existen(self):
        page = self.build()
        ids = set(re.findall(r'\sid="([^"]+)"', page))
        for anchor in re.findall(r'href="#([^"]+)"', page):
            self.assertIn(anchor, ids)


class TestCifrasDeLaApi(unittest.TestCase):
    """fetch_stats con una API simulada."""

    def fake(self, link='<https://api.github.com/repositories/1/commits?sha=main&per_page=1&page=226>; rel="last"',
             version=b"8.12.0\n", names=None, stamp="2026-12-07T07:52:32Z"):
        names = names if names is not None else ["1.0.0.md", "8.12.0.md", "README.md", "8.x.md"]

        def get(path, accept="application/vnd.github+json"):
            if "contents/VERSION" in path:
                self.assertEqual(accept, "application/vnd.github.raw")
                return version, {}
            if "path=VERSION" in path:
                return json.dumps([{"commit": {"committer": {"date": stamp}}}]).encode(), {}
            if "contents/changelog.d" in path:
                return json.dumps([{"name": n} for n in names]).encode(), {}
            if "commits?sha=main&per_page=1" in path:
                return b"[{}]", ({"Link": link} if link else {})
            self.fail(f"petición inesperada a la API: {path}")
        return get

    def test_cifras(self):
        now = datetime(2026, 12, 8, 3, 0, tzinfo=build.timezone.utc)
        got = build.fetch_stats(self.fake(), now)
        self.assertEqual(got, {"version": "8.12.0", "version_date": "2026-12-07", "releases": 2,
                               "commits": 226, "cutoff": "2026-12-07"})
        build.validate_stats(got)

    def test_fecha_de_version_en_hora_del_centro_de_mexico(self):
        got = build.fetch_stats(self.fake(stamp="2026-12-07T03:00:00Z"))
        self.assertEqual(got["version_date"], "2026-12-06")

    def test_un_solo_commit_sin_cabecera_link(self):
        self.assertEqual(build.fetch_stats(self.fake(link=None))["commits"], 1)

    def test_per_page_no_se_confunde_con_page(self):
        link = '<https://api.github.com/x?per_page=5&sha=main>; rel="last"'
        self.assertEqual(build.fetch_stats(self.fake(link=link))["commits"], 1)

    def test_fecha_de_commit_extrema(self):
        with self.assertRaises(build.BuildError):
            build.fetch_stats(self.fake(stamp="0001-01-01T00:00:00Z"))

    def test_formato_inesperado(self):
        def get(path, accept=""):
            return b"{}", {}
        with self.assertRaises(build.BuildError):
            build.fetch_stats(get)

    def test_version_hostil_de_la_api_no_pasa_la_validacion(self):
        got = build.fetch_stats(self.fake(version=b"8.12.0<script>"))
        with self.assertRaises(build.BuildError):
            build.validate_stats(got)

    def test_tope_de_la_api_de_contenidos(self):
        with self.assertRaises(build.BuildError):
            build.fetch_stats(self.fake(names=["1.0.0.md"] * 1000))


if __name__ == "__main__":
    unittest.main()
