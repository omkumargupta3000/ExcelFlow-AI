"""Train, honestly evaluate, and export an inspectable portable JSON Random Forest."""

from collections import defaultdict, Counter
from pathlib import Path
import json
from sklearn import __version__ as sklearn_version
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (
    accuracy_score,
    f1_score,
    classification_report,
    confusion_matrix,
)
from excelflow.engine import Engine
from excelflow.model import features, FEATURE_NAMES, CLASSES
from .dataset import (
    split_examples,
    TRAIN_FAMILIES,
    HOLDOUT_FAMILIES,
    TRAIN_LAYOUTS,
    UNSEEN_LAYOUTS,
)


def matrix(groups):
    x = []
    y = []
    spans = []
    for (wb, labels), family, layout in groups:
        e = Engine(wb)
        start = len(y)
        for key, role in labels.items():
            x.append(features(e, key))
            y.append(role)
        spans.append((start, len(y), family, layout))
    return x, y, spans


def score(m, groups):
    x, y, spans = matrix(groups)
    pred = m.predict(x).tolist()
    layout_scores = defaultdict(list)
    per_workbook = []
    for start, end, family, layout in spans:
        a = float(accuracy_score(y[start:end], pred[start:end]))
        f = float(
            f1_score(
                y[start:end],
                pred[start:end],
                average="macro",
                labels=sorted(set(y[start:end])),
                zero_division=0,
            )
        )
        per_workbook.append((a, f))
        layout_scores[layout].append((a, f))

    def avg(xs, i):
        return round(sum(a[i] for a in xs) / len(xs), 4)

    return {
        "workbooks": len(groups),
        "cells": len(y),
        "accuracy": round(accuracy_score(y, pred), 4),
        "f1_macro": round(
            f1_score(y, pred, average="macro", labels=CLASSES, zero_division=0), 4
        ),
        "mean_workbook_accuracy": avg(per_workbook, 0),
        "mean_workbook_f1_macro": avg(per_workbook, 1),
        "minimum_workbook_accuracy": round(min(a[0] for a in per_workbook), 4),
        "class_support": dict(Counter(y)),
        "by_layout": {
            l: {
                "workbooks": len(xs),
                "mean_workbook_accuracy": avg(xs, 0),
                "mean_workbook_f1_macro": avg(xs, 1),
            }
            for l, xs in sorted(layout_scores.items())
        },
        "report": classification_report(
            y, pred, labels=CLASSES, output_dict=True, zero_division=0
        ),
        "confusion_matrix": confusion_matrix(y, pred, labels=CLASSES).tolist(),
    }


def main():
    train, known, unseen = split_examples()
    X, y, _ = matrix(train)
    params = {
        "n_estimators": 64,
        "max_depth": 12,
        "min_samples_leaf": 2,
        "class_weight": "balanced",
        "random_state": 42,
        "n_jobs": 1,
    }
    m = RandomForestClassifier(**params)
    m.fit(X, y)
    combined = score(m, known + unseen)
    a = score(m, known)
    b = score(m, unseen)
    meta = {
        "trained": True,
        "mode": "random forest",
        "algorithm": "scikit-learn RandomForestClassifier",
        "sklearn_version": sklearn_version,
        "parameters": params,
        "train_workbooks": len(train),
        "holdout_workbooks": combined["workbooks"],
        "train_cells": len(y),
        "holdout_cells": combined["cells"],
        "train_families": len(TRAIN_FAMILIES),
        "holdout_families": len(HOLDOUT_FAMILIES),
        "train_layouts": list(TRAIN_LAYOUTS),
        "unseen_layouts": list(UNSEEN_LAYOUTS),
        "training_class_support": dict(Counter(y)),
        "holdout_accuracy": combined["accuracy"],
        "holdout_f1_macro": combined["f1_macro"],
        "split": "Entire synthetic business families 9–11 held out. Known-layout holdout uses five seen layouts with unseen business families; challenge holdout additionally uses two unseen layouts. No workbook/cell random split, no private workbook data, no test fitting.",
        "caveat": "All metrics are synthetic role-classification benchmarks, not real-world workbook classification or formula/calculation accuracy. Mean-workbook metrics weight every workbook equally; pooled macro F1 weights roles equally. Model only suggests roles, user confirms or corrects.",
        "features": FEATURE_NAMES,
        "classes": CLASSES,
        "report": combined["report"],
        "confusion_matrix": combined["confusion_matrix"],
        "evaluation": {
            "combined": combined,
            "known_layout_holdout": a,
            "unseen_layout_holdout": b,
        },
    }
    trees = []
    for forest_tree in m.estimators_:
        t = forest_tree.tree_
        trees.append(
            {
                "left": t.children_left.tolist(),
                "right": t.children_right.tolist(),
                "feature": t.feature.tolist(),
                "threshold": [round(float(x), 8) for x in t.threshold],
                "value": [[round(float(x), 9) for x in row[0]] for row in t.value],
            }
        )
    data = {"metadata": meta, "classes": m.classes_.tolist(), "trees": trees}
    Path("model").mkdir(exist_ok=True)
    Path("model/cell_roles.json").write_text(json.dumps(data, separators=(",", ":")))
    Path("model/metrics.json").write_text(json.dumps(meta, indent=2))
    print(
        json.dumps(
            {
                "training": {"workbooks": len(train), "cells": len(y)},
                "known_layout_holdout": {
                    k: a[k]
                    for k in (
                        "workbooks",
                        "cells",
                        "accuracy",
                        "f1_macro",
                        "mean_workbook_accuracy",
                        "mean_workbook_f1_macro",
                    )
                },
                "unseen_layout_holdout": {
                    k: b[k]
                    for k in (
                        "workbooks",
                        "cells",
                        "accuracy",
                        "f1_macro",
                        "mean_workbook_accuracy",
                        "mean_workbook_f1_macro",
                    )
                },
                "combined": {
                    k: combined[k]
                    for k in (
                        "workbooks",
                        "cells",
                        "accuracy",
                        "f1_macro",
                        "mean_workbook_accuracy",
                        "mean_workbook_f1_macro",
                    )
                },
                "by_layout": combined["by_layout"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
