"""Reproduce the comparison without dependency on scikit-learn."""

import json
import unittest

from training.compare_baseline import REPORT_PATH, build_comparison, scores


class BaselineAudit(unittest.TestCase):
    def test_scores_account_for_all_five_classes(self):
        actual = ["label", "label", "input", "output", "constant", "intermediate"]
        predicted = ["label", "input", "input", "output", "constant", "intermediate"]
        s = scores(actual, predicted)
        self.assertEqual(s["correct_cells"], 5)
        self.assertEqual(s["accuracy"], round(5 / 6, 4))
        self.assertEqual(s["f1_macro"], round((2 / 3 + 2 / 3 + 1 + 1 + 1) / 5, 4))

    def test_reproduces_saved_comparison(self):
        with REPORT_PATH.open(encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(build_comparison(), saved)


if __name__ == "__main__":
    unittest.main()
