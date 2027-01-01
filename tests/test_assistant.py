from io import BytesIO
from unittest import TestCase
from unittest.mock import patch
from excelflow.web import create_app
from excelflow.demo import linked_sample


class AgentTests(TestCase):
    def setUp(self):
        self.client = create_app().test_client()
        self.model = self.client.post("/api/demo/transport").get_json()
        self.token = self.model["token"]
        self.params = {
            "outputs": ["Scenario!B11", "Scenario!B12"],
            "inputs": ["Scenario!B5"],
            "overrides": {},
        }

    def reply(self, **kw):
        r = self.client.post("/api/assistant/" + self.token, json={**self.params, **kw})
        self.assertEqual(r.status_code, 200)
        return r.get_json()

    def test_explicit_what_if_runs_real_calculator_and_does_not_mutate(self):
        r = self.reply(action="what_if", input="Scenario!B5", value=100)
        self.assertEqual(r["mode"], "local")
        self.assertEqual([x["value"] for x in r["results"]], [41785, 41.79])
        self.assertEqual(r["proposedOverride"], {"Scenario!B5": 100})
        self.assertEqual(
            [x["tool"] for x in r["steps"]],
            ["calculate", "select", "calculate", "compare"],
        )
        again = self.client.post(
            "/api/calculate/" + self.token, json=self.params
        ).get_json()
        self.assertEqual([x["value"] for x in again["outputs"]], [39785, 39.79])

    def test_natural_what_if_resolves_label_and_percentage(self):
        r = self.reply(question="What if diesel price increases by 10%?")
        self.assertAlmostEqual(r["proposedOverride"]["Scenario!B5"], 99)
        self.assertEqual([x["value"] for x in r["results"]], [41585, 41.59])
        r = self.reply(question="What if diesel price decreases by 20%?")
        self.assertEqual(r["proposedOverride"]["Scenario!B5"], 72)
        self.assertEqual(r["results"][0]["value"], 36185)

    def test_sensitivity_runs_five_scenarios(self):
        r = self.reply(action="sensitivity", input="Scenario!B5", target="Scenario!B11")
        self.assertEqual(len(r["scenarioRows"]), 5)
        self.assertEqual(
            [round(x["outputs"][0]["value"]) for x in r["scenarioRows"]],
            [36185, 37985, 39785, 41585, 43385],
        )

    def test_no_guessing_unconfirmed_input_or_value(self):
        r = self.reply(question="What if mileage increases by 10%?")
        self.assertTrue(r["needsInput"])
        self.assertNotIn("proposedOverride", r)
        r = self.reply(
            action="what_if",
            input="Scenario!B5",
            question="What if diesel price changes?",
        )
        self.assertTrue(r["needsValue"])
        self.assertNotIn("proposedOverride", r)
        self.assertNotIn("results", self.reply(question="Tell me a joke"))

    def test_trace_and_saved_value_report(self):
        r = self.reply(action="trace")
        self.assertIn("Diesel price", r["answer"])
        self.assertEqual(r["steps"][-1]["tool"], "trace")
        r = self.reply(action="verify")
        self.assertIn("Missing cached results: 4", r["answer"])

    def test_no_external_key_does_not_make_network_request(self):
        with patch.dict(
            "os.environ",
            {
                "EXCELFLOW_AI_BASE_URL": "",
                "EXCELFLOW_AI_API_KEY": "",
                "EXCELFLOW_AI_MODEL": "",
            },
        ), patch("excelflow.web.urllib.request.urlopen") as net:
            r = self.reply(action="explain", allowExternal=True)
            self.assertEqual(r["mode"], "local")
            net.assert_not_called()


class LinkedApiTests(TestCase):
    def setUp(self):
        self.client = create_app().test_client()
        self.main, self.linked = linked_sample()

    def upload(self, with_linked=True, filename="Rates.xlsx"):
        data = {"file": (BytesIO(self.main), "Budget.xlsx")}
        if with_linked:
            data["companions"] = (BytesIO(self.linked), filename)
        response = self.client.post("/api/upload", data=data)
        self.assertEqual(response.status_code, 200)
        return response.get_json()

    def test_missing_companion_blocks_downstream_values(self):
        result = self.upload(False)
        self.assertEqual(result["links"]["unresolved"], 4)
        self.assertIn("Rates.xlsx", result["links"]["required"])
        self.assertTrue(all(w["code"] == "#EXTERNAL!" for w in result["warnings"]))
        self.assertTrue(any("Rates.xlsx" in w["message"] for w in result["warnings"]))
        result = self.upload(True, "Wrong.xlsx")
        self.assertEqual(result["links"]["unresolved"], 4)

    def test_linked_upload_and_recomputed_cross_file_outputs(self):
        result = self.upload()
        self.assertEqual(result["links"]["supplied"], ["Rates.xlsx"])
        self.assertEqual(result["links"]["unresolved"], 0)
        vals = {c["id"]: c["value"] for c in result["cells"]}
        self.assertEqual(vals["Budget!B4"], 18250)
        self.assertAlmostEqual(vals["Budget!B5"], 15.21)
        self.assertNotIn("[Rates.xlsx]Rates!B2", result["outputs"])
        response = self.client.post(
            "/api/calculate/" + result["token"],
            json={
                "outputs": ["Budget!B4", "Budget!B5"],
                "overrides": {
                    "Assumptions!B1": 2000,
                    "Assumptions!B2": 40,
                    "[Rates.xlsx]Rates!B2": 10,
                    "[Rates.xlsx]Rates!B3": 200,
                },
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [x["value"] for x in response.get_json()["outputs"]], [28000, 14]
        )

    def test_duplicate_companion_names_rejected(self):
        response = self.client.post(
            "/api/upload",
            data={
                "file": (BytesIO(self.main), "Budget.xlsx"),
                "companions": [
                    (BytesIO(self.linked), "Rates.xlsx"),
                    (BytesIO(self.linked), "rates.xlsx"),
                ],
            },
        )
        self.assertEqual(response.status_code, 400)
