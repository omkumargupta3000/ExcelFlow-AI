"""Audit the synthetic dataset split and portable trained model without sklearn."""

import unittest
from collections import Counter
from training.dataset import split_examples, TRAIN_LAYOUTS, UNSEEN_LAYOUTS
from excelflow.engine import Engine
from excelflow.model import CLASSES, RoleModel, features


def pooled_scores(groups, model):
    actual = []
    predicted = []
    for (wb, labels), _, _ in groups:
        engine = Engine(wb)
        for key, role in labels.items():
            actual.append(role)
            predicted.append(model.predict(features(engine, key))[0])
    n = len(actual)
    accuracy = sum(a == p for a, p in zip(actual, predicted)) / n
    f1 = []
    for role in CLASSES:
        tp = sum(a == p == role for a, p in zip(actual, predicted))
        fp = sum(a != role and p == role for a, p in zip(actual, predicted))
        fn = sum(a == role and p != role for a, p in zip(actual, predicted))
        f1.append(2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.0)
    return n, round(accuracy, 4), round(sum(f1) / len(f1), 4)


class TrainingAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.train, cls.known, cls.unseen = split_examples()
        cls.model = RoleModel()

    def test_whole_workbook_and_layout_holdouts_are_disjoint(self):
        train_families = {f for _, f, _ in self.train}
        test_families = {f for _, f, _ in self.known + self.unseen}
        self.assertTrue(train_families.isdisjoint(test_families))
        self.assertEqual({l for _, _, l in self.train}, set(TRAIN_LAYOUTS))
        self.assertEqual({l for _, _, l in self.known}, set(TRAIN_LAYOUTS))
        self.assertEqual({l for _, _, l in self.unseen}, set(UNSEEN_LAYOUTS))
        self.assertTrue(set(TRAIN_LAYOUTS).isdisjoint(UNSEEN_LAYOUTS))

        # Check actual cell values and sheet layouts, not just generator identifiers.
        def signatures(groups):
            return {
                tuple(
                    sorted(
                        (sheet, coord, str(wb[sheet][coord].value), role)
                        for (sheet, coord), role in labels.items()
                    )
                )
                for (wb, labels), _, _ in groups
            }

        a, b, c = map(signatures, (self.train, self.known, self.unseen))
        self.assertEqual(len(a), len(self.train))
        self.assertEqual(len(b), len(self.known))
        self.assertEqual(len(c), len(self.unseen))
        self.assertFalse(a & b or a & c or b & c)

    def test_artifact_matches_reported_portable_held_out_metrics(self):
        info = self.model.info
        self.assertTrue(info["trained"])
        for tag, group in [
            ("known_layout_holdout", self.known),
            ("unseen_layout_holdout", self.unseen),
            ("combined", self.known + self.unseen),
        ]:
            with self.subTest(holdout=tag):
                n, accuracy, f1 = pooled_scores(group, self.model)
                reported = info["evaluation"][tag]
                self.assertEqual(reported["workbooks"], len(group))
                self.assertEqual(reported["cells"], n)
                self.assertEqual(reported["accuracy"], accuracy)
                self.assertEqual(reported["f1_macro"], f1)


if __name__ == "__main__":
    unittest.main()
