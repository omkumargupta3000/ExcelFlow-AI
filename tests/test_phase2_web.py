"""Phase 2 public-facing safety and linked-cell diagnostics."""

from io import BytesIO
from unittest import TestCase
from unittest.mock import patch
from openpyxl import Workbook
from excelflow.web import create_app
from excelflow.demo import sample


def bytes_of(book):
    f = BytesIO()
    book.save(f)
    return f.getvalue()


class Phase2WebTests(TestCase):
    def test_uploaded_linked_range_warnings_reach_results_and_assistant(self):
        primary = Workbook()
        s = primary.active
        s.title = "Main"
        s["A1"] = "Partial cost"
        s["B1"] = "=SUM('[Rates.xlsx]Rates'!B1:B5)"
        s["A2"] = "Total cost"
        s["B2"] = "=B1*2"
        s["A3"] = "Calculated cost"
        s["B3"] = "=IFERROR(B2,0)"
        linked = Workbook()
        l = linked.active
        l.title = "Rates"
        l["B1"] = 10
        l["B4"] = 20
        client = create_app().test_client()
        r = client.post(
            "/api/upload",
            data={
                "file": (BytesIO(bytes_of(primary)), "Budget.xlsx"),
                "companions": (BytesIO(bytes_of(linked)), "Rates.xlsx"),
            },
        )
        self.assertEqual(r.status_code, 200)
        model = r.get_json()
        cells = {x["id"]: x for x in model["cells"]}
        for cell in ("Main!B1", "Main!B2", "Main!B3"):
            self.assertIsNone(cells[cell]["error"])
            self.assertTrue(
                any(
                    w["message"] == "3 of 5 linked cells are empty"
                    for w in cells[cell]["warnings"]
                )
            )
        self.assertEqual(cells["Main!B1"]["value"], 30)
        self.assertEqual(cells["Main!B2"]["value"], 60)
        self.assertEqual(cells["Main!B3"]["value"], 60)
        self.assertEqual(model["links"]["unresolved"], 0)
        self.assertTrue(any(w["severity"] == "warning" for w in model["warnings"]))
        payload = {"outputs": ["Main!B2"], "overrides": {}}
        response = client.post("/api/calculate/" + model["token"], json=payload)
        self.assertEqual(response.status_code, 200)
        output = response.get_json()["outputs"][0]
        self.assertEqual(output["value"], 60)
        self.assertEqual(
            output["warnings"][0]["message"], "3 of 5 linked cells are empty"
        )
        agent = client.post(
            "/api/assistant/" + model["token"], json={**payload, "action": "explain"}
        )
        self.assertEqual(agent.status_code, 200)
        self.assertIn("3 of 5 linked cells are empty", agent.get_json()["answer"])
        self.assertIn("incomplete", agent.get_json()["answer"])

    def test_upload_rate_limit_by_session_and_peer(self):
        app = create_app()
        app.config.update(UPLOAD_RATE_PER_SESSION=2, UPLOAD_RATE_PER_IP=3)
        client = app.test_client()
        data = sample("transport")

        def upload(c):
            return c.post("/api/upload", data={"file": (BytesIO(data), "test.xlsx")})

        self.assertEqual(upload(client).status_code, 200)
        self.assertEqual(upload(client).status_code, 200)
        limited = upload(client)
        self.assertEqual(limited.status_code, 429)
        self.assertGreater(int(limited.headers["Retry-After"]), 0)
        alternate = app.test_client()
        self.assertEqual(upload(alternate).status_code, 200)
        self.assertEqual(upload(alternate).status_code, 429)

    def test_rate_window_expiration(self):
        app = create_app()
        app.config.update(
            UPLOAD_RATE_PER_SESSION=1, UPLOAD_RATE_PER_IP=1, UPLOAD_RATE_WINDOW=1
        )
        client = app.test_client()
        with patch("excelflow.web.monotonic", return_value=1000):
            self.assertEqual(client.post("/api/demo/transport").status_code, 200)
            self.assertEqual(client.post("/api/demo/loan").status_code, 429)
        with patch("excelflow.web.monotonic", return_value=1002):
            self.assertEqual(client.post("/api/demo/loan").status_code, 200)

    def test_secure_cookies_only_production_and_csp_unchanged(self):
        for production in (False, True):
            with patch.dict(
                "os.environ",
                {"RENDER": "true" if production else "", "EXCELFLOW_PRODUCTION": ""},
            ):
                client = create_app().test_client()
                r = client.get(
                    "/",
                    base_url=(
                        "https://example.test" if production else "http://localhost"
                    ),
                )
                cookie = r.headers.get("Set-Cookie", "")
                self.assertEqual("; Secure" in cookie, production)
                self.assertIn("HttpOnly", cookie)
                self.assertIn("SameSite=Lax", cookie)
                self.assertIn("script-src 'self'", r.headers["Content-Security-Policy"])
                self.assertNotIn("unsafe-eval", r.headers["Content-Security-Policy"])
