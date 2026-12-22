"""Pruebas de collect.py. Sin red: la API se simula."""
import contextlib
import copy
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build  # noqa: E402
import collect  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
HOY = date(2026, 12, 1)
TOKEN = "github_pat_SECRETO_DE_PRUEBA_0123456789"
REAL_FETCH = collect.fetch


def payload():
    return json.loads((FIXTURES / "traffic.json").read_text(encoding="utf-8"))


def empty():
    return {"repo": collect.REPO, "days": {}, "snapshots": {}}


class TestFusion(unittest.TestCase):
    def test_primera_colecta(self):
        store = collect.merge(empty(), payload(), HOY)
        self.assertEqual(sorted(store["days"]), ["2026-11-29", "2026-11-30", "2026-12-01"])
        self.assertEqual(store["days"]["2026-11-30"], {"count": 12, "uniques": 7})
        self.assertEqual(store["snapshots"], {"2026-12-01": {"count": 201, "uniques": 77}})

    def test_corrida_doble_deja_lo_mismo(self):
        once = collect.merge(empty(), payload(), HOY)
        twice = collect.merge(once, payload(), HOY)
        self.assertEqual(collect.dump(once), collect.dump(twice))

    def test_conserva_los_dias_que_salieron_de_la_ventana(self):
        store = collect.merge(empty(), payload(), HOY)
        later = {"count": 50, "uniques": 20,
                 "clones": [{"timestamp": "2026-12-20T00:00:00Z", "count": 5, "uniques": 4}]}
        store = collect.merge(store, later, date(2026, 12, 20))
        self.assertIn("2026-11-29", store["days"])
        self.assertIn("2026-12-20", store["days"])
        self.assertEqual(sorted(store["snapshots"]), ["2026-12-01", "2026-12-20"])

    def test_el_dia_en_curso_crece_y_nunca_baja(self):
        store = collect.merge(empty(), payload(), HOY)
        more = payload()
        more["clones"][2] = {"timestamp": "2026-12-01T00:00:00Z", "count": 9, "uniques": 6}
        store = collect.merge(store, more, HOY)
        self.assertEqual(store["days"]["2026-12-01"], {"count": 9, "uniques": 6})
        less = payload()
        less["clones"][0] = {"timestamp": "2026-11-29T00:00:00Z", "count": 1, "uniques": 1}
        store = collect.merge(store, less, HOY)
        self.assertEqual(store["days"]["2026-11-29"], {"count": 20, "uniques": 9})

    def test_no_modifica_el_historial_recibido(self):
        store = collect.merge(empty(), payload(), HOY)
        before = copy.deepcopy(store)
        collect.merge(store, payload(), date(2026, 12, 2))
        self.assertEqual(store, before)

    def test_respuestas_invalidas(self):
        casos = []
        for cambio in ({"count": -1}, {"count": "201"}, {"uniques": True}, {"uniques": None},
                       {"count": 10**9}, {"clones": "x"}, {"clones": [1]},
                       {"clones": [{"timestamp": "2026-12-01", "count": 1, "uniques": 1}]},
                       {"clones": [{"timestamp": "2026-13-01T00:00:00Z", "count": 1, "uniques": 1}]},
                       {"clones": [{"timestamp": "2026-12-01T00:00:00Z<", "count": 1, "uniques": 1}]},
                       {"clones": [{"timestamp": "2026-12-01T00:00:00Z", "count": 1.5, "uniques": 1}]},
                       {"clones": [{"timestamp": "2026-12-01T00:00:00Z", "count": 1}]},
                       {"clones": [{"timestamp": "2026-12-01T00:00:00Z", "count": 1, "uniques": 1}] * 40}):
            data = payload()
            data.update(cambio)
            casos.append(data)
        casos += [[], "x", None, {"message": "Bad credentials"}]
        for data in casos:
            with self.assertRaises(collect.CollectError, msg=repr(data)[:80]):
                collect.merge(empty(), data, HOY)


class TestArchivo(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data = Path(self._tmp.name) / "data" / "clones.json"

    def run_main(self, *args, env=None, fetch=None):
        out, err = io.StringIO(), io.StringIO()
        patches = [mock.patch.dict(os.environ, env or {}, clear=False)]
        if fetch is not None:
            patches.append(mock.patch.object(collect, "fetch", fetch))
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            code = collect.main(["--data", str(self.data), *args], today=HOY)
        return code, out.getvalue(), err.getvalue()

    def test_escribe_y_la_segunda_corrida_no_cambia_nada(self):
        entrada = str(FIXTURES / "traffic.json")
        code, out, _ = self.run_main("--input", entrada)
        self.assertEqual(code, 0)
        self.assertIn("actualizado", out)
        first = self.data.read_bytes()
        self.assertNotIn(b"\r", first)
        code, out, _ = self.run_main("--input", entrada)
        self.assertEqual(code, 0)
        self.assertIn("sin cambios", out)
        self.assertEqual(self.data.read_bytes(), first)
        self.assertEqual([p.name for p in self.data.parent.iterdir()], ["clones.json"])

    def test_en_seco_no_escribe(self):
        code, out, _ = self.run_main("--input", str(FIXTURES / "traffic.json"), "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("201 clones, 77 únicos", out)
        self.assertFalse(self.data.exists())

    def test_build_lee_lo_que_collect_escribe(self):
        self.run_main("--input", str(FIXTURES / "traffic.json"))
        self.assertEqual(build.load_clones(self.data), {"date": HOY, "since": date(2026, 11, 29), "total": 35})

    def test_el_ejemplo_de_clones_tiene_el_formato_de_collect(self):
        store = collect.load_store(FIXTURES / "clones.json")
        self.assertEqual(collect.dump(store), (FIXTURES / "clones.json").read_text(encoding="utf-8"))

    def test_sin_token_falla_a_la_vista(self):
        with mock.patch.dict(os.environ):
            os.environ.pop(collect.TOKEN_ENV, None)
            code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn(collect.TOKEN_ENV, err)
        self.assertFalse(self.data.exists())

    def test_token_invalido_falla_y_conserva_el_dato_anterior(self):
        self.run_main("--input", str(FIXTURES / "traffic.json"))
        before = self.data.read_bytes()

        def opener_401(request, timeout=None):
            self.assertEqual(request.get_header("Authorization"), "Bearer " + TOKEN)
            self.assertEqual(request.full_url, "https://api.github.com/repos/stradinov/neb/traffic/clones?per=day")
            raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized",
                                         {"X-Secreto": TOKEN}, io.BytesIO(TOKEN.encode()))

        opener = mock.Mock()
        opener.open = opener_401
        code, out, err = self.run_main(env={collect.TOKEN_ENV: TOKEN},
                                       fetch=lambda token: REAL_FETCH(token, opener))
        self.assertEqual(code, 1)
        self.assertIn("401", err)
        self.assertNotIn(TOKEN, out + err)
        self.assertEqual(self.data.read_bytes(), before)
        self.assertEqual(build.load_clones(self.data), {"date": HOY, "since": date(2026, 11, 29), "total": 35})

    def test_la_respuesta_cruda_no_se_imprime(self):
        class Respuesta(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        cruda = json.dumps({"message": "Bad credentials " + TOKEN}).encode()
        opener = mock.Mock()
        opener.open = lambda request, timeout=None: Respuesta(cruda)
        code, out, err = self.run_main(env={collect.TOKEN_ENV: TOKEN},
                                       fetch=lambda token: REAL_FETCH(token, opener))
        self.assertEqual(code, 1)
        self.assertNotIn(TOKEN, out + err)
        self.assertNotIn("Bad credentials", out + err)
        self.assertIn("formato inesperado", err)

    def test_token_con_caracteres_de_control_no_llega_a_la_cabecera(self):
        llamado = mock.Mock()
        for malo in (TOKEN + "\nX-Otro: 1", TOKEN[:10] + "\r\n" + TOKEN[10:], TOKEN + " extra", TOKEN[:10] + "\t" + TOKEN[10:]):
            code, out, err = self.run_main(env={collect.TOKEN_ENV: malo}, fetch=llamado)
            self.assertEqual(code, 1, repr(malo))
            self.assertNotIn(TOKEN, out + err)
            self.assertNotIn(TOKEN[:10], out + err)
        llamado.assert_not_called()

    def test_cabecera_rechazada_no_deja_traza_con_el_token(self):
        opener = mock.Mock()
        opener.open = mock.Mock(side_effect=ValueError("Invalid header value b'Bearer " + TOKEN + "'"))
        code, out, err = self.run_main(env={collect.TOKEN_ENV: TOKEN},
                                       fetch=lambda token: REAL_FETCH(token, opener))
        self.assertEqual(code, 1)
        self.assertNotIn(TOKEN, out + err)

    def test_dia_fuera_de_la_ventana_se_rechaza(self):
        for dia in ("1999-01-01", "2026-11-10", "2026-12-03", "2099-01-01"):
            data = payload()
            data["clones"].append({"timestamp": dia + "T00:00:00Z", "count": 1, "uniques": 1})
            with self.assertRaisesRegex(collect.CollectError, "ventana", msg=dia):
                collect.merge(empty(), data, HOY)
        data = payload()
        data["clones"].append({"timestamp": "2026-11-11T00:00:00Z", "count": 1, "uniques": 1})
        self.assertIn("2026-11-11", collect.merge(empty(), data, HOY)["days"])

    def test_sin_red_falla_sin_filtrar(self):
        opener = mock.Mock()
        opener.open = mock.Mock(side_effect=urllib.error.URLError("fallo con " + TOKEN))
        code, out, err = self.run_main(env={collect.TOKEN_ENV: TOKEN},
                                       fetch=lambda token: REAL_FETCH(token, opener))
        self.assertEqual(code, 1)
        self.assertNotIn(TOKEN, out + err)

    def test_historial_danado_no_se_sobrescribe(self):
        self.data.parent.mkdir(parents=True)
        for texto in ("{", "[]", '{"days": {}, "snapshots": []}', '{"days": {"x": {}}, "snapshots": {}}'):
            self.data.write_text(texto, encoding="utf-8")
            code, _, err = self.run_main("--input", str(FIXTURES / "traffic.json"))
            self.assertEqual(code, 1, texto)
            self.assertEqual(self.data.read_text(encoding="utf-8"), texto)

    def test_no_sigue_redirecciones(self):
        self.assertIsNone(collect._NoRedirect().redirect_request(None, None, 302, "Found", {}, "https://otro.example/"))
        self.assertIsNone(build._NoRedirect().redirect_request(None, None, 302, "Found", {}, "https://otro.example/"))


if __name__ == "__main__":
    unittest.main()
