"""Natural-language scenario and goal-seek API regressions."""

from decimal import Decimal, ROUND_HALF_UP
from unittest import TestCase
from excelflow.web import create_app


def displayed_cost(distance, mileage, diesel, wage, allowance):
    """Independent transport workbook oracle using Decimal and its written policy."""
    D = lambda value: Decimal(str(value))
    d, m, p, w, a = map(D, [distance, mileage, diesel, wage, allowance])
    fuel = d / m * p
    esi = w * D("0.0325") if w < D(21000) else D(0)
    total = fuel + w + a + esi
    return total, (total / d).quantize(D(".01"), rounding=ROUND_HALF_UP)


class NaturalScenariosTests(TestCase):
    def setUp(self):
        self.client = create_app().test_client()
        self.model = self.client.post("/api/demo/transport").get_json()
        self.token = self.model["token"]
        self.base = {"inputs": self.model["inputs"], "outputs": self.model["outputs"], "overrides": {}}

    def ask(self, question, **overrides):
        r = self.client.post("/api/assistant/" + self.token, json={**self.base, "question": question, **overrides})
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()

    def values(self, result):
        return {r["id"]: r["value"] for r in result["results"]}

    def assert_unchanged(self):
        current = self.client.post("/api/calculate/" + self.token, json=self.base).get_json()
        values = {r["id"]: r["value"] for r in current["outputs"]}
        self.assertEqual(values["Scenario!B11"], 39785)
        self.assertEqual(values["Scenario!B12"], 39.79)

    def test_exact_user_wording_goal_is_not_input(self):
        r = self.ask("What if the cost is per kilometer is increased to 60?")
        self.assertEqual(r["goalTarget"]["id"], "Scenario!B12")
        self.assertIn("=ROUND(B11/B3,2)", r["answer"])
        self.assertIn("rounded result", r["answer"])
        self.assertNotIn("proposedOverride", r)
        self.assertGreaterEqual(len(r["goalOptions"]), 2)
        self.assertEqual({*r["goalTarget"]}, {"id", "label", "desired"})
        original = dict(zip(self.model["inputs"], [1000, 5, 90, 18000, 3200]))
        for option in r["goalOptions"]:
            self.assertEqual(len(option["proposedOverride"]), 1)
            self.assertNotIn("Scenario!B12", option["proposedOverride"])
            changed = {**original, **option["proposedOverride"]}
            total, expected = displayed_cost(*(changed[k] for k in original))
            self.assertAlmostEqual(float(expected), 60)
            observed = {o["id"]: o["value"] for o in option["results"]}
            self.assertEqual(observed["Scenario!B12"], 60)
            self.assertAlmostEqual(observed["Scenario!B11"], float(total), places=6)
        self.assert_unchanged()

    def test_two_simultaneous_changes_absolute(self):
        r = self.ask("What if diesel price increases to 100 and mileage changes to 4?")
        self.assertEqual(r["proposedOverride"], {"Scenario!B5": 100, "Scenario!B4": 4})
        total, cost = displayed_cost(1000, 4, 100, 18000, 3200)
        self.assertEqual(self.values(r)["Scenario!B11"], float(total))
        self.assertEqual(self.values(r)["Scenario!B12"], float(cost))
        self.assertEqual(float(total), 46785)
        self.assertEqual(float(cost), 46.79)
        self.assert_unchanged()

    def test_relative_and_absolute_updates_from_active_values(self):
        r = self.ask("Increase diesel price by 10% and reduce distance by 20%", overrides={"Scenario!B5": 100})
        self.assertEqual(r["proposedOverride"], {"Scenario!B5": 110, "Scenario!B3": 800})
        total, cost = displayed_cost(800, 5, 110, 18000, 3200)
        self.assertEqual(self.values(r)["Scenario!B11"], float(total))
        self.assertEqual(self.values(r)["Scenario!B12"], float(cost))
        self.assert_unchanged()

    def test_target_with_one_named_adjustable_input(self):
        r = self.ask("Cost per kilometre to 60 by changing diesel price")
        self.assertEqual(len(r["goalOptions"]), 1)
        o = r["goalOptions"][0]
        self.assertEqual(o["input"], "Scenario!B5")
        self.assertEqual(o["actual"], 60)
        self.assertEqual(displayed_cost(1000, 5, o["value"], 18000, 3200)[1], Decimal(60))
        self.assertNotIn("proposedOverride", r)
        self.assert_unchanged()

    def test_goal_and_specified_changes_are_held_fixed(self):
        r = self.ask("Cost per km to 60 and diesel price to 100 and distance to 1200")
        self.assertTrue(r["goalOptions"])
        for o in r["goalOptions"]:
            p = o["proposedOverride"]
            self.assertEqual(p["Scenario!B5"], 100)
            self.assertEqual(p["Scenario!B3"], 1200)
            self.assertNotIn(o["input"], ["Scenario!B5", "Scenario!B3"])
            self.assertEqual(o["actual"], 60)
            own = {**dict(zip(self.model["inputs"], [1000, 5, 90, 18000, 3200])), **p}
            self.assertEqual(displayed_cost(*(own[k] for k in self.model["inputs"]))[1], Decimal(60))
        self.assert_unchanged()

    def test_explicit_change_already_meets_target(self):
        r = self.ask("Cost per km to 60 and diesel price to 191.075")
        self.assertEqual(r["proposedOverride"], {"Scenario!B5": 191.075})
        self.assertEqual(self.values(r)["Scenario!B12"], 60)
        self.assert_unchanged()

    def test_goal_for_named_unselected_formula(self):
        r = self.ask("Cost per kilometer to 60 by changing diesel price", outputs=["Scenario!B11"])
        self.assertEqual(r["goalTarget"]["id"], "Scenario!B12")
        for o in r["goalOptions"]:
            self.assertIn("Scenario!B12", {v["id"] for v in o["results"]})

    def test_ambiguous_or_incomplete_request_never_partially_applies(self):
        for q in [
            "diesel price to 100 and mileage to banana",
            "diesel price and mileage to 100",
            "diesel price to 100 and diesel price to 90",
            "diesel price to 100 and unknown value to 10",
            "diesel price to 100k",
            "diesel price decreases by -10%",
            "diesel price to 1,2",
            "cost per km to 60 and total operating cost to 50000",
            "diesel price mileage to 100",
        ]:
            with self.subTest(q=q):
                r = self.ask(q)
                self.assertNotIn("proposedOverride", r)
                self.assertFalse(r.get("goalOptions"))
                self.assertIn("no values were changed", r["answer"])
        self.assert_unchanged()

    def test_goal_not_found_is_not_claim_of_impossibility(self):
        r = self.ask("Cost per km to -60 by changing diesel price")
        self.assertFalse(r["goalOptions"])
        self.assertIn("does not prove", r["answer"])
        self.assertNotIn("proposedOverride", r)

    def test_rupees_indian_grouping_and_cell_addresses(self):
        r = self.ask("Scenario!B6 to ₹1,00,000 and Scenario!B5 to 100")
        self.assertEqual(r["proposedOverride"], {"Scenario!B6": 100000, "Scenario!B5": 100})
        total, cost = displayed_cost(1000, 5, 100, 100000, 3200)
        self.assertEqual(self.values(r)["Scenario!B11"], float(total))
        self.assertEqual(self.values(r)["Scenario!B12"], float(cost))
