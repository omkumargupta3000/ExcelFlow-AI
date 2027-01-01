"""Phase 2 safety/diagnostic regressions for the formula engine."""

from unittest import TestCase, mock
from openpyxl import Workbook
from excelflow.engine import Engine, FormulaError, MAX_TEXT_LENGTH


class TextSafetyTests(TestCase):
    def test_concat_boundary_and_incremental_limit(self):
        w = Workbook()
        s = w.active
        s["A1"] = "x" * (MAX_TEXT_LENGTH - 1)
        s["A2"] = "y"
        s["A3"] = "z"
        s["A4"] = None
        cases = [
            ("=A1&A2", "x" * (MAX_TEXT_LENGTH - 1) + "y"),
            ("=A1&A2&A3", "#VALUE!"),
            ("=CONCAT(A1:A2)", "x" * (MAX_TEXT_LENGTH - 1) + "y"),
            ("=CONCAT(A1:A3)", "#VALUE!"),
            ("=CONCATENATE(A1,A2)", "x" * (MAX_TEXT_LENGTH - 1) + "y"),
            ("=CONCATENATE(A1,A2,A3)", "#VALUE!"),
            ("=CONCAT(A2:A4)", "yz"),
            ("=CONCAT(TRUE,2,3)", "TRUE23"),
            ('=IFERROR(A1&A2&A3,"too long")', "too long"),
        ]
        for i, (formula, expected) in enumerate(cases, 1):
            s.cell(i, 2, formula)
        e = Engine(w).calculate()
        for i, (formula, expected) in enumerate(cases, 1):
            with self.subTest(formula=formula):
                if expected == "#VALUE!":
                    with self.assertRaises(FormulaError) as cm:
                        e.cell((s.title, f"B{i}"))
                    self.assertEqual(cm.exception.code, expected)
                    self.assertIn("32767", cm.exception.message)
                else:
                    self.assertEqual(e.cell((s.title, f"B{i}")), expected)

    def test_repeated_amplification_cannot_create_unbounded_strings(self):
        w = Workbook()
        s = w.active
        s["A1"] = "xy"
        for i in range(2, 100):
            s[f"A{i}"] = f"=A{i-1}&A{i-1}"
        ev = Engine(w).calculate()
        self.assertEqual(len(ev.cell((s.title, "A14"))), 16384)
        with self.assertRaises(FormulaError) as cm:
            ev.cell((s.title, "A99"))
        self.assertEqual(cm.exception.code, "#VALUE!")
        self.assertLessEqual(
            max(len(v) for v in ev.cache.values() if isinstance(v, str)),
            MAX_TEXT_LENGTH,
        )

    def test_enormous_exponents_fail_in_float_domain(self):
        w = Workbook()
        s = w.active
        s["A1"] = 2
        s["A2"] = 10000000000000000000000000000000
        for i, formula in enumerate(
            ("=A1^A2", "=POWER(A1,A2)", "=2^1E300", "=POWER(2,1E300)"), 1
        ):
            s.cell(i, 2, formula)
        ev = Engine(w).calculate()
        # Guard specifically against regression to Python's arbitrary-precision
        # integer exponentiation: the float pow call must be invoked.
        with mock.patch(
            "excelflow.engine.real_pow", side_effect=OverflowError("range")
        ) as pow_mock:
            for i in range(1, 5):
                with self.assertRaises(FormulaError) as cm:
                    ev.cell((s.title, f"B{i}"))
                self.assertEqual(cm.exception.code, "#NUM!")
            self.assertEqual(pow_mock.call_count, 4)
        ev = Engine(w).calculate()
        for i in range(1, 5):
            with self.assertRaises(FormulaError) as cm:
                ev.cell((s.title, f"B{i}"))
            self.assertEqual(cm.exception.code, "#NUM!")


class LinkedEmptyWarningTests(TestCase):
    def make_files(self):
        w = Workbook()
        s = w.active
        s.title = "Invoice"
        linked = Workbook()
        l = linked.active
        l.title = "Rate Sheet"
        l["B1"] = 10
        l["B3"] = 20
        # B2 styled blank, B4/B5 absent; formula "" must not count as blank.
        l["B2"].number_format = "0.00"
        l["B6"] = '=""'
        # Include an actual local blank reference that should not be warned.
        s["A1"] = "=SUM('[Prices.xlsx]Rate Sheet'!B1:B5)"
        s["A2"] = "=A1+2"
        s["A3"] = "=IFERROR(A1,0)"
        s["A4"] = "=IF(TRUE,7,A1)"
        s["A5"] = "=SUM(A2:A4)"  # diamond fan-in, still one original warning
        s["A6"] = (
            "=SUM('[Prices.xlsx]Rate Sheet'!$B$1:$B$5)+'[Prices.xlsx]Rate Sheet'!B3"
        )
        s["A7"] = "=SUM('[Prices.xlsx]Rate Sheet'!B2:B2)"
        s["A8"] = "=SUM('[Prices.xlsx]Rate Sheet'!B3:B6)"
        s["A9"] = "=SUM(D1:D5)"
        s["A10"] = "='[Prices.xlsx]Rate Sheet'!B5"
        s["A11"] = "=A5+A6+A7"
        s["A12"] = "=COUNT('[Prices.xlsx]Rate Sheet'!B1:B5)"
        s["A13"] = "=COUNTA('[Prices.xlsx]Rate Sheet'!B1:B5)"
        s["A14"] = "=AVERAGE('[Prices.xlsx]Rate Sheet'!B1:B5)"
        s["A15"] = "=IF(TRUE,3,SUM('[Prices.xlsx]Rate Sheet'!B1:B5))"
        s["A16"] = (
            "=SUM('[Prices.xlsx]Rate Sheet'!B1:B5)+SUM('[Prices.xlsx]Rate Sheet'!$B$1:$B$5)"
        )
        return w, linked

    def test_exact_empty_count_origin_and_downstream_dedup(self):
        w, linked = self.make_files()
        e = Engine(w, companions={"Prices.xlsx": linked})
        expected = {
            "code": "LINKED_EMPTY",
            "message": "3 of 5 linked cells are empty",
            "source": "[Prices.xlsx]Rate Sheet!B1:B5",
            "origin": "Invoice!A1",
            "empty": 3,
            "total": 5,
        }
        for i in range(1, 6):
            self.assertEqual(e.warnings[("Invoice", f"A{i}")], [expected])
        self.assertEqual(len(e.warnings[("Invoice", "A11")]), 3)
        self.assertEqual(
            {x["origin"] for x in e.warnings[("Invoice", "A11")]},
            {"Invoice!A1", "Invoice!A6", "Invoice!A7"},
        )
        self.assertEqual(e.warnings[("Invoice", "A6")][0]["source"], expected["source"])
        self.assertEqual(
            e.warnings[("Invoice", "A7")][0]["message"], "1 of 1 linked cells are empty"
        )
        self.assertEqual(
            e.warnings[("Invoice", "A8")][0]["message"], "2 of 4 linked cells are empty"
        )
        self.assertNotIn(("Invoice", "A9"), e.warnings)
        self.assertNotIn(("Invoice", "A10"), e.warnings)
        self.assertEqual(e.errors[("Invoice", "A10")].code, "#EXTERNAL!")
        self.assertEqual(e.warnings[("Invoice", "A15")][0]["origin"], "Invoice!A15")
        self.assertEqual(len(e.warnings[("Invoice", "A16")]), 1)

    def test_blank_semantics_unchanged_and_missing_workbook_fails(self):
        w, linked = self.make_files()
        e = Engine(w, companions={"Prices.xlsx": linked})
        ev = e.calculate()
        expected = {
            1: 30,
            2: 32,
            3: 30,
            4: 7,
            5: 69,
            6: 50,
            7: 0,
            8: 20,
            9: 0,
            11: 119,
            12: 2,
            13: 2,
            14: 15,
            15: 3,
            16: 60,
        }
        for i, v in expected.items():
            self.assertEqual(ev.cell(("Invoice", f"A{i}")), v, f"A{i}")
        e2 = Engine(w)
        self.assertFalse(e2.warnings)
        for i in (1, 2, 3, 4, 5, 6, 7, 8, 10, 11, 12, 13, 14, 15, 16):
            with self.assertRaises(FormulaError) as cm:
                e2.calculate().cell(("Invoice", f"A{i}"))
            self.assertEqual(cm.exception.code, "#EXTERNAL!")

    def test_warning_graph_limit_is_explicit(self):
        w, linked = self.make_files()
        for limit in (3, 10):  # direct-warning overflow, then propagation overflow
            with self.subTest(limit=limit):
                with mock.patch("excelflow.engine.MAX_WARNING_ASSIGNMENTS", limit):
                    with self.assertRaisesRegex(
                        ValueError, "warning graph exceeds limit"
                    ):
                        Engine(w, companions={"Prices.xlsx": linked})
