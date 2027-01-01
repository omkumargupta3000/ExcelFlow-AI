"""Regression checks for the upload-first frontend's accessible initial state."""

from html.parser import HTMLParser
from pathlib import Path
from unittest import TestCase
from excelflow.web import create_app


class ElementAudit(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = {}
        self.tab_targets = []
        self.scripts = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            if attrs["id"] in self.ids:
                raise AssertionError(f"Duplicate ID {attrs['id']}")
            self.ids[attrs["id"]] = (tag, attrs)
        if "data-page" in attrs:
            self.tab_targets.append(attrs["data-page"])
        if tag == "script":
            self.scripts.append(attrs.get("src", ""))


class FrontendContractTests(TestCase):
    def test_initial_navigation_and_assistant_hidden_and_upload_first(self):
        response = create_app().test_client().get("/")
        self.assertEqual(response.status_code, 200)
        doc = ElementAudit()
        doc.feed(response.get_data(as_text=True))
        for element in (
            "nav",
            "model-actions",
            "agent-dock",
            "agent-toggle",
            "expired-state",
        ):
            self.assertIn("hidden", doc.ids[element][1])
        self.assertEqual(
            doc.tab_targets, ["calculator", "analysis", "graph", "workspace"]
        )
        for page in doc.tab_targets:
            self.assertIn(page, doc.ids)
        self.assertEqual(doc.ids["file"][0], "input")
        self.assertEqual(doc.ids["file"][1]["type"], "file")
        self.assertEqual(doc.ids["agent-toggle"][1]["aria-controls"], "agent-dock")
        self.assertEqual(doc.ids["agent-toggle"][1]["aria-expanded"], "false")
        self.assertTrue(
            doc.scripts and all(src.startswith("/static/") for src in doc.scripts)
        )
        self.assertIn("script-src 'self'", response.headers["Content-Security-Policy"])

    def test_frontend_uses_no_eval_or_untrusted_innerhtml(self):
        source = (
            Path(__file__).resolve().parents[1] / "excelflow" / "static" / "studio.js"
        )
        js = source.read_text()
        self.assertNotRegex(js, r"\beval\s*\(")
        self.assertNotRegex(js, r"\bnew\s+Function\s*\(")
        self.assertNotIn(".innerHTML", js)
