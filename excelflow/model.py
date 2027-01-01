"""Workbook inspection, role features, portable Random Forest inference and model metadata."""

from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from io import BytesIO
from zipfile import ZipFile, BadZipFile
import json
import re
from math import isclose
from openpyxl.utils.datetime import to_excel
from openpyxl.styles.numbers import is_date_format

from openpyxl import load_workbook
from openpyxl.utils.cell import coordinate_from_string, column_index_from_string
from .engine import Engine, FormulaError

MAX_UPLOAD = 5 * 1024 * 1024
MAX_CELLS = 15000
MAX_SHEETS = 20
MODEL_PATH = Path(__file__).resolve().parent.parent / "model" / "cell_roles.json"
CLASSES = ["constant", "input", "intermediate", "label", "output"]
INPUT_WORDS = r"input|price|rate|distance|quantity|qty|volume|hours|wage|salary|mileage|cost per|parameter|principal|period|units|assumption|scenario|enter|editable|headcount|usage|demand|diesel|months"
OUTPUT_WORDS = r"total|result|net|profit|payment|estimate|quotation|balance|output|margin|settlement|final|amount due|grand"
CONSTANT_WORDS = r"fixed|statutory|constant|tax|threshold|factor|policy|coefficient|limit|lookup|reference|tariff"


def keystr(key):
    return key[0] + "!" + key[1]


def value_json(v):
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    return str(v)


def is_numeric(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def label_for(engine, key):
    sh, coord = key
    cell = engine.cells[key]
    r, c = cell.row, cell.column
    sheet = engine.sheet_for(sh)
    for rr, cc in [(r, c - 1), (r, c - 2), (r - 1, c), (r - 2, c)]:
        if rr < 1 or cc < 1:
            continue
        near = sheet._cells.get((rr, cc))
        if (
            near is not None
            and near.data_type != "f"
            and isinstance(near.value, str)
            and near.value.strip()
            and len(near.value) <= 120
        ):
            return near.value.strip()
    return coord


def features(engine, key, label=None):
    cell = engine.cells[key]
    v = cell.value
    formula = cell.data_type == "f"
    text = isinstance(v, str) and not formula
    label = label if label is not None else label_for(engine, key)
    style = (cell.number_format or "").lower()
    starts = cell.fill.patternType or ""
    deps = engine.deps.get(key, set())
    out = engine.rev.get(key, set())
    sh = engine.sheet_for(key[0])
    left = sh._cells.get((cell.row, cell.column - 1)) if cell.column > 1 else None
    above = sh._cells.get((cell.row - 1, cell.column)) if cell.row > 1 else None
    token = lambda pattern: int(bool(re.search(pattern, label, re.IGNORECASE)))
    return [
        int(formula),
        int(is_numeric(v)),
        int(text),
        int(isinstance(v, bool)),
        int(bool(cell.font.bold)),
        int(bool(starts and starts != "none")),
        int("%" in style),
        int(any(s in style for s in ("$", "₹", "€", "£", "currency"))),
        min(len(deps), 20),
        min(len(out), 20),
        int(bool(deps)),
        int(bool(out)),
        token(INPUT_WORDS),
        token(OUTPUT_WORDS),
        token(CONSTANT_WORDS),
        int(left is not None and isinstance(left.value, str) and left.data_type != "f"),
        int(
            above is not None
            and isinstance(above.value, str)
            and above.data_type != "f"
        ),
        int(cell.row <= 3),
        int(cell.column <= 2),
        int(cell.protection.locked == False),
    ]


FEATURE_NAMES = [
    "formula",
    "number",
    "text",
    "boolean",
    "bold",
    "filled",
    "percentage",
    "currency",
    "dependency_count",
    "dependent_count",
    "has_dependencies",
    "has_dependents",
    "input_keyword",
    "output_keyword",
    "constant_keyword",
    "text_left",
    "text_above",
    "top_row",
    "left_column",
    "unlocked",
]


class RoleModel:
    def __init__(self, path=MODEL_PATH):
        self.data = json.loads(path.read_text()) if path.exists() else None

    @property
    def info(self):
        return (
            self.data["metadata"]
            if self.data
            else {"mode": "rule-based fallback", "trained": False}
        )

    def predict(self, x):
        if not self.data:
            return (
                "intermediate"
                if x[0] and x[11]
                else (
                    "output"
                    if x[0]
                    else "input" if x[1] and x[11] else "label" if x[2] else "constant"
                )
            ), None
        probs = [0.0] * len(self.data["classes"])
        trees = self.data["trees"]
        for tree in trees:
            node = 0
            while tree["left"][node] >= 0:
                node = (
                    tree["left"][node]
                    if x[tree["feature"][node]] <= tree["threshold"][node]
                    else tree["right"][node]
                )
            vals = tree["value"][node]
            weight = sum(vals) or 1
            for k, v in enumerate(vals):
                probs[k] += v / weight
        i = max(range(len(probs)), key=probs.__getitem__)
        return self.data["classes"][i], round(probs[i] / len(trees), 3)


def open_safe(data, data_only=False, allow_external=False):
    if len(data) > MAX_UPLOAD:
        raise ValueError("Workbook exceeds the 5 MB limit")
    try:
        with ZipFile(BytesIO(data)) as z:
            entries = z.infolist()
            if (
                len(entries) > 1000
                or sum(e.file_size for e in entries) > 45 * 1024 * 1024
            ):
                raise ValueError("Workbook archive expands beyond the safe size limit")
            if any(e.flag_bits & 1 for e in entries):
                raise ValueError("Encrypted workbooks are not supported")
            if not (
                "[Content_Types].xml" in z.namelist()
                and "xl/workbook.xml" in z.namelist()
            ):
                raise ValueError("Not an .xlsx workbook")
            if any(e.filename.lower().endswith("vbaproject.bin") for e in entries):
                raise ValueError("Macro-enabled workbooks are not supported")
            if not allow_external and any(
                e.filename.lower().startswith("xl/externallinks/") for e in entries
            ):
                raise ValueError("Workbooks with external links are not supported")
    except BadZipFile as exc:
        raise ValueError("Invalid or encrypted Excel workbook") from exc
    try:
        wb = load_workbook(
            BytesIO(data), data_only=data_only, read_only=False, keep_links=False
        )
    except Exception as exc:
        raise ValueError("Unable to read this Excel workbook") from exc
    if len(wb.worksheets) > MAX_SHEETS:
        raise ValueError("Maximum 20 worksheets")
    if sum(len(ws._cells) for ws in wb.worksheets) > MAX_CELLS:
        raise ValueError("Maximum 15,000 populated or styled cells")
    return wb


def inspect_engine(engine, role_model):
    records = {}
    baseline = engine.calculate()
    labels = {}
    for key, cell in sorted(
        engine.cells.items(),
        key=lambda item: (
            list(engine.sheetmap.values()).index(item[0][0]),
            item[1].row,
            item[1].column,
        ),
    ):
        label = label_for(engine, key)
        predicted, confidence = role_model.predict(features(engine, key, label))
        formula = cell.data_type == "f"
        dependents = engine.rev.get(key, set())
        if formula:
            role = (
                predicted
                if predicted in ("intermediate", "output")
                else ("intermediate" if dependents else "output")
            )
        elif is_numeric(cell.value) or isinstance(cell.value, bool):
            role = predicted if predicted in ("input", "constant") else "constant"
        elif isinstance(cell.value, str) and dependents:
            role = predicted if predicted in ("input", "constant") else "constant"
        else:
            role = "label"
        if formula:
            try:
                v = value_json(baseline.cell(key))
                error = None
            except FormulaError as exc:
                v = None
                error = {"code": exc.code, "message": exc.message}
        else:
            v = value_json(cell.value)
            error = None
        rid = keystr(key)
        records[rid] = {
            "id": rid,
            "isCompanion": key[0] not in engine.main_sheets,
            "sheet": key[0],
            "coordinate": key[1],
            "label": label,
            "value": v,
            "role": role,
            "modelRole": predicted,
            "confidence": confidence,
            "format": cell.number_format,
            "formula": cell.value if formula and isinstance(cell.value, str) else None,
            "isFormula": formula,
            "error": error,
            "warnings": list(getattr(engine, "warnings", {}).get(key, [])),
            "references": [keystr(d) for d in sorted(engine.deps.get(key, set()))],
            "dependents": [keystr(d) for d in sorted(dependents)],
            "canInput": not formula
            and (is_numeric(cell.value) or isinstance(cell.value, (str, bool))),
            "kind": (
                "boolean"
                if isinstance(cell.value, bool)
                else "number" if is_numeric(cell.value) else "text"
            ),
        }
    return records


def compare_cached_values(data, records, epoch):
    """Check saved Excel caches where present. They may themselves be stale."""
    wb = open_safe(data, data_only=True, allow_external=True)
    summary = {
        "matched": 0,
        "matched_errors": 0,
        "missing": 0,
        "different": 0,
        "examples": [],
    }
    for record in records.values():
        if not record["isFormula"] or record.get("isCompanion"):
            continue
        cached = wb[record["sheet"]][record["coordinate"]].value
        if cached is None:
            summary["missing"] += 1
            continue
        if isinstance(cached, (date, datetime)):
            cached = to_excel(cached, epoch)
        actual = record["value"]
        if (
            isinstance(actual, str)
            and isinstance(cached, (int, float))
            and is_date_format(record["format"])
        ):
            try:
                actual = to_excel(datetime.fromisoformat(actual), epoch)
            except ValueError:
                pass
        if record["error"]:
            if cached == record["error"]["code"]:
                summary["matched_errors"] += 1
                continue
        else:
            equivalent = (
                isclose(cached, actual, rel_tol=1e-8, abs_tol=1e-7)
                if is_numeric(cached) and is_numeric(actual)
                else type(cached) == type(actual) and cached == actual
            )
            if equivalent:
                summary["matched"] += 1
                continue
        summary["different"] += 1
        if len(summary["examples"]) < 30:
            summary["examples"].append(
                {
                    "cell": record["id"],
                    "saved": value_json(cached),
                    "computed": record["error"]["code"] if record["error"] else actual,
                }
            )
    wb.close()
    return summary
