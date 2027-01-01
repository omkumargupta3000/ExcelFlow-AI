from math import isclose
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import xml.etree.ElementTree as ET
import json, unittest
from openpyxl import Workbook
from .fixtures import build_cases, bytes_of
from excelflow.engine import Engine, FormulaError
from excelflow.model import open_safe, RoleModel, inspect_engine
from excelflow.web import create_app, CACHE, CACHE_TTL, LOCK, MemoryUploadRequest
from excelflow.demo import sample


def q(addr):
    return tuple(addr.rsplit("!", 1)) if "!" in addr else ("Plan", addr)


def equivalent(test, found, expected):
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        test.assertTrue(
            isinstance(found, (int, float))
            and isclose(found, expected, rel_tol=1e-8, abs_tol=1e-7),
            f"got {found!r}, expected {expected!r}",
        )
    else:
        test.assertEqual(found, expected)


class EngineTests(unittest.TestCase):
    def test_twenty_workbooks_two_scenarios_each(self):
        count = 0
        checks = 0
        for name, wb, baseline, changes, expected in build_cases():
            engine = Engine(open_safe(bytes_of(wb)))
            for desc, overrides, oracle in [
                ("baseline", {}, baseline),
                ("changed", {q(k): v for k, v in changes.items()}, expected),
            ]:
                with self.subTest(workbook=name, scenario=desc):
                    calc = engine.calculate(overrides)
                    for addr, want in oracle.items():
                        equivalent(self, calc.cell(q(addr)), want)
                        checks += 1
                    count += 1
        print(
            f"\nWorkbook oracle benchmark: 20 workbooks, {count} scenarios, {checks} verified output comparisons"
        )

    def test_graph_matches_formula_references(self):
        e = Engine(open_safe(sample("transport")))
        self.assertEqual(
            e.deps[("Scenario", "B9")],
            {("Scenario", "B3"), ("Scenario", "B4"), ("Scenario", "B5")},
        )
        self.assertIn(("Scenario", "B9"), e.rev[("Scenario", "B3")])
        self.assertIn(("Scenario", "B9"), e.deps[("Scenario", "B11")])

    def test_errors_not_silent(self):
        w = Workbook()
        s = w.active
        for cell, value in [
            ("A1", "=A2"),
            ("A2", "=A1"),
            ("B1", "=1/0"),
            ("B2", '=INDIRECT("A1")'),
            ("B3", '=IFERROR(INDIRECT("A1"),99)'),
            ("B4", "=IFERROR(1/0,12)"),
            ("B5", "=NOTREAL(10)"),
            ("B6", "=IF(FALSE,1/0,7)"),
        ]:
            s[cell] = value
        e = Engine(w)
        v = e.calculate()
        for addr, want in [
            ("A1", "#CYCLE!"),
            ("B1", "#DIV/0!"),
            ("B2", "#UNSUPPORTED!"),
            ("B3", "#UNSUPPORTED!"),
            ("B5", "#UNSUPPORTED!"),
        ]:
            with self.subTest(addr=addr):
                with self.assertRaises(FormulaError) as ctx:
                    v.cell((s.title, addr))
                self.assertEqual(ctx.exception.code, want)
        self.assertEqual(v.cell((s.title, "B4")), 12)
        self.assertEqual(v.cell((s.title, "B6")), 7)

    def test_reject_invalid_payload(self):
        with self.assertRaises(ValueError):
            open_safe(b"not a spreadsheet")

    def test_trained_model(self):
        role = RoleModel()
        self.assertTrue(role.info["trained"])
        self.assertGreater(role.info["holdout_f1_macro"], 0.75)
        records = inspect_engine(Engine(open_safe(sample("transport"))), role)
        self.assertTrue(any(c["role"] == "input" for c in records.values()))
        self.assertTrue(any(c["role"] == "output" for c in records.values()))
        self.assertTrue(all(c["confidence"] is not None for c in records.values()))


class WebTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.client = self.app.test_client()

    def test_home_upload_calculate_and_assistant(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/health").status_code, 200)
        m = self.client.post(
            "/api/upload",
            data={"file": (BytesIO(sample("transport")), "transport.xlsx")},
        ).get_json()
        self.assertIn("token", m)
        self.assertEqual(m["stats"]["formulas"], 4)
        self.assertTrue(m["ml"]["trained"])
        ids = ["Scenario!B11", "Scenario!B12"]
        tok = m["token"]
        r = self.client.post(
            "/api/calculate/" + tok,
            json={"outputs": ids, "overrides": {"Scenario!B5": 100}},
        )
        self.assertEqual(r.status_code, 200)
        out = r.get_json()["outputs"]
        self.assertAlmostEqual(out[0]["value"], 41785)
        self.assertAlmostEqual(out[1]["value"], 41.79)
        response = self.client.post(
            "/api/assistant/" + tok,
            json={
                "outputs": ids,
                "overrides": {},
                "question": "Explain formulas",
                "allowExternal": False,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["mode"], "local")
        self.assertIn("SUM", response.get_json()["answer"])
        outsider = self.app.test_client()
        self.assertEqual(
            outsider.post("/api/calculate/" + tok, json={"outputs": ids}).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                "/api/calculate/" + tok,
                json={"outputs": ids, "overrides": {"Scenario!B11": 123}},
            ).status_code,
            400,
        )
        self.assertEqual(self.client.delete("/api/workbook/" + tok).status_code, 200)
        self.assertEqual(
            self.client.post(
                "/api/calculate/" + tok, json={"outputs": ids}
            ).status_code,
            404,
        )

    def test_upload_each_synthetic_case_via_api(self):
        for name, wb, base, changes, expected in build_cases():
            with self.subTest(workbook=name):
                m = self.client.post(
                    "/api/upload",
                    data={"file": (BytesIO(bytes_of(wb)), name + ".xlsx")},
                ).get_json()
                self.assertIn("token", m)
                token = m["token"]
                r = self.client.post(
                    "/api/calculate/" + token,
                    json={
                        "outputs": ["!".join(q(k)) for k in expected],
                        "overrides": {"!".join(q(k)): v for k, v in changes.items()},
                    },
                )
                self.assertEqual(r.status_code, 200)
                vals = {x["id"]: x for x in r.get_json()["outputs"]}
                for a, v in expected.items():
                    found = vals["!".join(q(a))]
                    self.assertIsNone(found["error"])
                    equivalent(self, found["value"], v)
                self.client.delete("/api/workbook/" + token)

    def test_bad_uploads(self):
        for name in ["test.pptx", "test.xlsx"]:
            self.assertEqual(
                self.client.post(
                    "/api/upload", data={"file": (BytesIO(b"not a workbook"), name)}
                ).status_code,
                400,
            )

    def test_upload_limits_and_format_rejections(self):
        for name in ["test.pptx", "test.xls", "test.xlsm", "test.csv", "test.pdf"]:
            self.assertEqual(
                self.client.post(
                    "/api/upload", data={"file": (BytesIO(sample("transport")), name)}
                ).status_code,
                400,
            )
        self.assertEqual(
            self.client.post(
                "/api/upload",
                data={"file": (BytesIO(b"x" * (5 * 1024 * 1024 + 1)), "oversize.xlsx")},
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/api/upload",
                data={"file": (BytesIO(b"x" * (7 * 1024 * 1024)), "oversize.xlsx")},
            ).status_code,
            413,
        )
        bad = BytesIO()
        with ZipFile(bad, "w", compression=ZIP_DEFLATED) as z:
            z.writestr("too-large.xml", b"x" * (46 * 1024 * 1024))
        self.assertEqual(
            self.client.post(
                "/api/upload", data={"file": (BytesIO(bad.getvalue()), "expanded.xlsx")}
            ).status_code,
            400,
        )
        for path in ["xl/vbaProject.bin", "xl/externalLinks/externalLink1.xml"]:
            bad = BytesIO()
            with ZipFile(BytesIO(sample("transport"))) as src, ZipFile(bad, "w") as dst:
                for info in src.infolist():
                    dst.writestr(info, src.read(info.filename))
                dst.writestr(path, b"test")
            self.assertEqual(
                self.client.post(
                    "/api/upload",
                    data={"file": (BytesIO(bad.getvalue()), "invalid.xlsx")},
                ).status_code,
                400,
            )

    def test_memory_only_and_cache_expiration(self):
        self.assertIs(self.app.request_class, MemoryUploadRequest)
        m = self.client.post("/api/demo/transport").get_json()
        token = m["token"]
        with LOCK:
            self.assertIn(token, CACHE)
            self.assertNotIn("data", CACHE[token])
            CACHE[token]["created"] -= CACHE_TTL + 1
        r = self.client.post(
            "/api/calculate/" + token, json={"outputs": ["Scenario!B11"]}
        )
        self.assertEqual(r.status_code, 404)
        with LOCK:
            self.assertNotIn(token, CACHE)

    def test_api_formula_errors_visible(self):
        w = Workbook()
        w.active["A1"] = '=INDIRECT("B3")'
        w.active["A2"] = "=1/0"
        m = self.client.post(
            "/api/upload", data={"file": (BytesIO(bytes_of(w)), "errors.xlsx")}
        ).get_json()
        self.assertEqual(m["stats"]["issues"], 2)
        r = self.client.post(
            "/api/calculate/" + m["token"], json={"outputs": ["Sheet!A1", "Sheet!A2"]}
        ).get_json()["outputs"]
        self.assertEqual([x["error"]["code"] for x in r], ["#UNSUPPORTED!", "#DIV/0!"])
        self.assertEqual([x["value"] for x in r], [None, None])

    def test_saved_excel_baseline_check(self):
        original = BytesIO(sample("transport"))
        edited = BytesIO()
        ns = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        with ZipFile(original) as src, ZipFile(edited, "w") as dst:
            for info in src.infolist():
                data = src.read(info.filename)
                if info.filename == "xl/worksheets/sheet1.xml":
                    root = ET.fromstring(data)
                    for cell in root.findall(".//x:c", ns):
                        if cell.get("r") in ("B9", "B10"):
                            cell.find("x:v", ns).text = (
                                "18000" if cell.get("r") == "B9" else "1"
                            )
                    data = ET.tostring(root, encoding="utf-8")
                dst.writestr(info, data)
        m = self.client.post(
            "/api/upload",
            data={"file": (BytesIO(edited.getvalue()), "cached-test.xlsx")},
        ).get_json()
        self.assertEqual(m["cacheCheck"]["matched"], 1)
        self.assertEqual(m["cacheCheck"]["different"], 1)
        self.assertEqual(m["cacheCheck"]["missing"], 2)
        self.assertEqual(m["cacheCheck"]["examples"][0]["cell"], "Scenario!B10")

    def test_samples(self):
        for kind, outputs in [("transport", 4), ("loan", 2), ("profit", 4)]:
            r = self.client.post("/api/demo/" + kind, json={})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.get_json()["stats"]["formulas"], outputs)
            self.assertEqual(r.get_json()["stats"]["issues"], 0)


if __name__ == "__main__":
    unittest.main()
