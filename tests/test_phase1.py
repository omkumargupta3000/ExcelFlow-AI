"""Phase 1 numerical correctness regressions using independently specified values."""

from unittest import TestCase
from openpyxl import Workbook
from excelflow.engine import Engine, FormulaError


class NumericCorrectnessTests(TestCase):
    def evaluate_cases(self, cases):
        w = Workbook()
        s = w.active
        for i, (formula, _) in enumerate(cases, 1):
            s.cell(i, 2, formula)
        evaluation = Engine(w).calculate()
        for i, (formula, expected) in enumerate(cases, 1):
            with self.subTest(formula=formula):
                if isinstance(expected, str) and expected.startswith("#"):
                    with self.assertRaises(FormulaError) as cm:
                        evaluation.cell((s.title, f"B{i}"))
                    self.assertEqual(cm.exception.code, expected)
                else:
                    actual = evaluation.cell((s.title, f"B{i}"))
                    if isinstance(expected, bool):
                        self.assertIs(actual, expected)
                    else:
                        self.assertEqual(actual, expected)

    def test_rounding_precision_and_negative_values(self):
        self.evaluate_cases(
            [
                ("=ROUNDUP(1.1,2)", 1.1),
                ("=ROUNDUP(-1.1,2)", -1.1),
                ("=ROUNDDOWN(0.29,2)", 0.29),
                ("=ROUNDDOWN(-0.29,2)", -0.29),
                ("=TRUNC(0.29,2)", 0.29),
                ("=TRUNC(-0.29,2)", -0.29),
                ("=INT(0.29*100)", 29),
                ("=INT(-0.29*100)", -29),
                ("=ROUND(1.005,2)", 1.01),
                ("=ROUND(-1.005,2)", -1.01),
                ("=ROUNDUP(148,-1)", 150),
                ("=ROUNDDOWN(-148,-1)", -140),
                ("=TRUNC(-148,-1)", -140),
                ("=INT(-0.291)", -1),
            ]
        )

    def test_comparison_precision(self):
        self.evaluate_cases(
            [
                ("=0.1+0.2=0.3", True),
                ("=0.1+0.2>0.3", False),
                ("=0.1+0.2<>0.3", False),
                ("=0.1+0.2<=0.3", True),
                ("=0.1+0.2>=0.3", True),
                ("=0.3<0.30000000000001", True),
                ("=TRUE=1", False),
            ]
        )

    def test_blank_reference_is_zero_only_at_formula_result(self):
        w = Workbook()
        s = w.active
        # A1 is a genuine absent cell; A2 is non-blank, but evaluates to "".
        s["A2"] = '=""'
        cases = [
            ("=A1", 0),
            ("=ISBLANK(A1)", True),
            ("=COUNT(A1)", 0),
            ("=COUNTA(A1)", 0),
            ("=SUM(A1:A2)", 0),
            ("=ISBLANK(A2)", False),
            ("=COUNT(A2)", 0),
            ("=COUNTA(A2)", 1),
            ("=ISBLANK(B1)", False),
            ("=COUNT(B1)", 1),
            ("=AVERAGE(A1)", "#DIV/0!"),
            ("=ISNUMBER(A1)", False),
            ("=ISNUMBER(B1)", True),
            ("=A1+5", 5),
        ]
        for i, (formula, _) in enumerate(cases, 1):
            s.cell(i, 2, formula)
        e = Engine(w).calculate()
        self.assertIsNone(e.cell((s.title, "A1")))
        for i, (formula, expected) in enumerate(cases, 1):
            with self.subTest(formula=formula):
                if isinstance(expected, str) and expected.startswith("#"):
                    with self.assertRaises(FormulaError) as cm:
                        e.cell((s.title, f"B{i}"))
                    self.assertEqual(cm.exception.code, expected)
                elif isinstance(expected, bool):
                    self.assertIs(e.cell((s.title, f"B{i}")), expected)
                else:
                    self.assertEqual(e.cell((s.title, f"B{i}")), expected)

    def test_power_domain_and_financial_period_errors(self):
        self.evaluate_cases(
            [
                ("=POWER(-8,1/3)", "#NUM!"),
                ("=(-8)^(1/3)", "#NUM!"),
                ("=0^0", "#NUM!"),
                ("=POWER(0,0)", "#NUM!"),
                ("=POWER(0,-1)", "#DIV/0!"),
                ("=0^-1", "#DIV/0!"),
                ("=POWER(-8,3)", -512),
                ("=POWER(-8,-2)", 0.015625),
                ("=0^3", 0),
                ("=POWER(8,2)", 64),
                ("=PMT(0,0,1000)", "#NUM!"),
                ("=PMT(0.05,0,1000)", "#NUM!"),
                ("=PMT(0,10,1000)", -100),
            ]
        )
