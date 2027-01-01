"""Compare the released portable model and the actual application fallback.

Run from the repository root: python -m training.compare_baseline
No model fitting is performed and no scikit-learn dependency is required.
"""

from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import json

from excelflow.engine import Engine
from excelflow.model import CLASSES, FEATURE_NAMES, RoleModel, features
from training.dataset import split_examples

REPORT_PATH = (
    Path(__file__).resolve().parent.parent / "model" / "baseline_comparison.json"
)


def scores(actual, predicted):
    """Cell-pooled accuracy and equal-class-weighted F1; absent class F1 is zero."""
    if len(actual) != len(predicted) or not actual:
        raise ValueError("Expected aligned, non-empty predictions and labels")
    support = Counter(actual)
    confusion = [[0] * len(CLASSES) for _ in CLASSES]
    positions = {role: i for i, role in enumerate(CLASSES)}
    for a, p in zip(actual, predicted):
        confusion[positions[a]][positions[p]] += 1
    class_scores = {}
    for i, role in enumerate(CLASSES):
        tp = confusion[i][i]
        fp = sum(row[i] for row in confusion) - tp
        fn = sum(confusion[i]) - tp
        class_scores[role] = {
            "support": support[role],
            "precision": tp / (tp + fp) if tp + fp else 0.0,
            "recall": tp / (tp + fn) if tp + fn else 0.0,
            "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.0,
        }
    correct = sum(confusion[i][i] for i in range(len(CLASSES)))
    return {
        "correct_cells": correct,
        "accuracy": round(correct / len(actual), 4),
        "f1_macro": round(
            sum(v["f1"] for v in class_scores.values()) / len(CLASSES), 4
        ),
        "class_scores": class_scores,
        "confusion_matrix": confusion,
    }


def evaluate(groups, trained, fallback):
    actual, learned, rules = [], [], []
    for (workbook, labels), _, _ in groups:
        engine = Engine(workbook)
        for key, role in labels.items():
            x = features(engine, key)
            actual.append(role)
            learned.append(trained.predict(x)[0])
            rules.append(fallback.predict(x)[0])
    return actual, learned, rules


def summarize(groups, vectors):
    actual, learned, rules = vectors
    rf, baseline = scores(actual, learned), scores(actual, rules)
    return {
        "workbooks": len(groups),
        "cells": len(actual),
        "class_support": {role: actual.count(role) for role in CLASSES},
        "random_forest": rf,
        "rule_based_fallback": baseline,
        "difference_percentage_points": {
            "accuracy": round(100 * (rf["accuracy"] - baseline["accuracy"]), 2),
            "f1_macro": round(100 * (rf["f1_macro"] - baseline["f1_macro"]), 2),
        },
    }


def build_comparison():
    _, known, unseen = split_examples()
    trained = RoleModel()
    if not trained.info["trained"]:
        raise RuntimeError("The released trained model artifact is required")
    # Model loading itself selects the existing fallback; do not reimplement or tune its rules.
    with TemporaryDirectory(prefix="excelflow-baseline-") as tmp:
        fallback = RoleModel(Path(tmp) / "intentionally-absent-model.json")
        assert not fallback.info["trained"]
        known_v = evaluate(known, trained, fallback)
        unseen_v = evaluate(unseen, trained, fallback)
    combined = tuple(a + b for a, b in zip(known_v, unseen_v))
    groups = {
        "known_layout_holdout": summarize(known, known_v),
        "unseen_layout_holdout": summarize(unseen, unseen_v),
        "combined": summarize(known + unseen, combined),
    }
    for name, group in groups.items():
        expected = trained.info["evaluation"][name]
        if (
            group["workbooks"] != expected["workbooks"]
            or group["cells"] != expected["cells"]
        ):
            raise AssertionError(
                f"Dataset split does not match trained artifact: {name}"
            )
        if (
            group["random_forest"]["accuracy"] != expected["accuracy"]
            or group["random_forest"]["f1_macro"] != expected["f1_macro"]
        ):
            raise AssertionError(
                f"Portable inference does not match trained artifact evaluation: {name}"
            )
    return {
        "methodology": "Both released Random Forest and unchanged application rule fallback are evaluated on the exact same frozen, synthetic, family-disjoint holdout cells and runtime feature vectors. No fitting or holdout tuning. Known layouts use held-out business families; unseen layouts use held-out families and layout templates.",
        "baseline_selection": "RoleModel uses the existing rule-based fallback when the model artifact is absent; this comparison intentionally loads a nonexistent artifact path in a temporary directory.",
        "metric_definition": "Accuracy is correctly classified cells divided by all cells. Macro F1 is the arithmetic mean of the five role-specific F1 scores, calculated from their confusion matrices. Differences are based on four-decimal scores, converted to percentage points.",
        "caveat": "Synthetic cell-role classification only; this does not measure formula accuracy or establish real-world performance.",
        "classes": CLASSES,
        "features": FEATURE_NAMES,
        "evaluation": groups,
    }


def main():
    report = build_comparison()
    REPORT_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for name, group in report["evaluation"].items():
        rf, baseline = group["random_forest"], group["rule_based_fallback"]
        print(f"{name}: {group['workbooks']} workbooks, {group['cells']} cells")
        print(
            f"  Random Forest: {rf['correct_cells']} correct, accuracy={rf['accuracy']:.2%}, macro F1={rf['f1_macro']:.2%}"
        )
        print(
            f"  Existing rule fallback: {baseline['correct_cells']} correct, accuracy={baseline['accuracy']:.2%}, macro F1={baseline['f1_macro']:.2%}"
        )
        delta = group["difference_percentage_points"]
        print(
            f"  Difference: {delta['accuracy']:+.2f} pp accuracy, {delta['f1_macro']:+.2f} pp macro F1"
        )
    print(f"Report: {REPORT_PATH.relative_to(Path.cwd())}")


if __name__ == "__main__":
    main()
