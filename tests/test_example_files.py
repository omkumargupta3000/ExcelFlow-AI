"""End-to-end upload of the five actual downloadable example files."""

from decimal import Decimal
from io import BytesIO
from pathlib import Path
from unittest import TestCase

from excelflow.web import create_app

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def file_part(filename):
    return BytesIO((EXAMPLES / filename).read_bytes()), filename


class ExampleFilesTests(TestCase):
    def setUp(self):
        self.client = create_app().test_client()

    def upload(self, filename, companion=None):
        data = {"file": file_part(filename)}
        if companion:
            data["companions"] = file_part(companion)
        result = self.client.post("/api/upload", data=data)
        self.assertEqual(result.status_code, 200, result.get_json())
        return result.get_json()

    def assert_values(self, model, expected, overrides=None):
        response = self.client.post(
            "/api/calculate/" + model["token"],
            json={"outputs": list(expected), "overrides": overrides or {}},
        )
        self.assertEqual(response.status_code, 200)
        for cell in response.get_json()["outputs"]:
            self.assertIsNone(cell["error"], cell)
            self.assertFalse(cell["warnings"], cell)
            self.assertAlmostEqual(cell["value"], float(expected[cell["id"]]), places=6)

    def test_transport(self):
        m = self.upload("transport.xlsx")
        self.assert_values(
            m,
            {
                "Scenario!B9": 18000,
                "Scenario!B10": 585,
                "Scenario!B11": 39785,
                "Scenario!B12": 39.79,
            },
        )
        self.assert_values(
            m,
            {"Scenario!B9": 20000, "Scenario!B11": 41785, "Scenario!B12": 41.79},
            {"Scenario!B5": 100},
        )

    def test_loan(self):
        m = self.upload("loan.xlsx")

        def expected(rate, months):
            monthly = Decimal(str(rate)) / 12
            payment = Decimal(1000000) * monthly / (1 - (1 + monthly) ** (-months))
            return {"Scenario!B6": payment, "Scenario!B7": payment * months - 1000000}

        self.assert_values(m, expected(".09", 60))
        self.assert_values(
            m, expected(".12", 24), {"Scenario!B4": 0.12, "Scenario!B5": 24}
        )

    def test_profit(self):
        m = self.upload("profit.xlsx")
        self.assert_values(
            m,
            {
                "Scenario!B7": 37500,
                "Scenario!B8": 27500,
                "Scenario!B9": 10000,
                "Scenario!B10": Decimal(10000) / 37500,
            },
        )
        self.assert_values(
            m,
            {
                "Scenario!B7": 51000,
                "Scenario!B8": 32000,
                "Scenario!B9": 19000,
                "Scenario!B10": Decimal(19000) / 51000,
            },
            {"Scenario!B3": 170, "Scenario!B4": 300},
        )

    def test_budget_with_and_without_rates(self):
        missing = self.upload("Budget.xlsx")
        self.assertEqual(missing["links"]["required"], ["Rates.xlsx"])
        self.assertEqual(missing["links"]["unresolved"], 4)
        self.assertTrue(all(w["code"] == "#EXTERNAL!" for w in missing["warnings"]))
        supplied = self.upload("Budget.xlsx", "Rates.xlsx")
        self.assertEqual(supplied["links"]["unresolved"], 0)
        self.assert_values(
            supplied,
            {
                "Budget!B2": 10200,
                "Budget!B3": 8050,
                "Budget!B4": 18250,
                "Budget!B5": 15.21,
            },
        )
        self.assert_values(
            supplied,
            {"Budget!B4": 28000, "Budget!B5": 14},
            {
                "Assumptions!B1": 2000,
                "Assumptions!B2": 40,
                "[Rates.xlsx]Rates!B2": 10,
                "[Rates.xlsx]Rates!B3": 200,
            },
        )

    def test_rates_source_only(self):
        m = self.upload("Rates.xlsx")
        self.assertEqual(m["stats"]["formulas"], 0)
        self.assertEqual(m["stats"]["issues"], 0)
        self.assertEqual(m["outputs"], [])
