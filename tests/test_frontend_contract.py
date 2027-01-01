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

    def test_microinteraction_controls_preserve_native_semantics(self):
        doc = ElementAudit()
        doc.feed(create_app().test_client().get("/").get_data(as_text=True))
        self.assertEqual(doc.ids["tab-glider"][1]["aria-hidden"], "true")
        self.assertIn("hidden", doc.ids["upload-skeleton"][1])
        self.assertEqual(doc.ids["search"][1]["type"], "search")
        trigger = doc.ids["reset-values"][1]
        self.assertEqual(trigger["aria-controls"], "reset-confirmation")
        self.assertEqual(trigger["aria-expanded"], "false")
        self.assertIn("hidden", doc.ids["reset-confirmation"][1])
        self.assertEqual(doc.ids["confirm-reset"][0], "button")
        self.assertEqual(doc.ids["cancel-reset"][0], "button")
        self.assertEqual(doc.ids["recalculate"][1]["type"], "submit")
        self.assertEqual(doc.ids["ask-assistant"][1]["type"], "submit")

    def test_motion_code_is_local_and_reduced_motion_respected(self):
        static = Path(__file__).resolve().parents[1] / "excelflow" / "static"
        js = (static / "studio.js").read_text()
        motion = (static / "motion.js").read_text()
        css = (static / "studio.css").read_text()
        self.assertIn('from "./motion.js"', js)
        for source in (js, motion):
            self.assertNotRegex(source, r"\beval\s*\(")
            self.assertNotIn(".innerHTML", source)
        self.assertIn('prefers-reduced-motion: reduce', css)
        self.assertIn('prefers-reduced-motion: reduce', motion)
        self.assertIn('(hover: hover) and (pointer: fine)', motion)
        self.assertIn('samples.length * 20', js)
