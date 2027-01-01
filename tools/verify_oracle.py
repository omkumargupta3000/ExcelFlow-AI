"""Private, local ExcelFlow cross-check against the independent formulas library.

Run from repository root after installing requirements and the optional
formulas==1.3.4 dependency:

    python tools/verify_oracle.py workbook1.xlsx workbook2.xlsx

No workbook values, filenames, cell addresses, formulas or identifiers are
printed. Inputs are read-only and duplicate files are skipped by content hash.
Standalone .xlsx files only: external-workbook links and network-capable
formulas are rejected. This checks the sampled numeric-input scenarios, not
universal Excel compatibility.
"""

import argparse
from collections import Counter
from contextlib import redirect_stdout, redirect_stderr
from hashlib import sha256
from io import StringIO
import json
from math import isclose, isfinite
from numbers import Real
from pathlib import Path
import re
import sys
import warnings

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from excelflow.engine import Engine, FormulaError  # noqa: E402
from excelflow.model import open_safe  # noqa: E402

REL_TOL = 1e-8
ABS_TOL = 1e-7
UNSAFE_FUNCTION = re.compile(
    r"\b(?:WEBSERVICE|RTD|DDE|HYPERLINK|IMAGE|STOCKHISTORY|"
    r"IMPORTXML|IMPORTHTML|IMPORTDATA|IMPORTFEED)\s*\(",
    re.I,
)


def quiet_call(function, *args, **kwargs):
    """Suppress library progress, warnings and diagnostics containing paths."""
    with redirect_stdout(StringIO()), redirect_stderr(
        StringIO()
    ), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return function(*args, **kwargs)


def descendants(engine, source):
    found = set()
    pending = [source]
    while pending:
        for key in engine.rev.get(pending.pop(), ()):
            if key not in found:
                found.add(key)
                pending.append(key)
    return found


def numeric(value):
    return isinstance(value, Real) and not isinstance(value, bool) and isfinite(value)


def cell_result(eval_, key):
    try:
        return ("value", eval_.cell(key))
    except FormulaError as exc:
        return ("error", exc.code)


def build_scenarios(engine, chosen):
    for key, affected in chosen:
        for factor in (0.8, 1.2):
            yield {key: engine.cells[key].value * factor}, affected
    if chosen:
        factors = (0.85, 1.1, 1.2)
        yield (
            {key: engine.cells[key].value * f for (key, _), f in zip(chosen, factors)},
            set().union(*(affected for _, affected in chosen)),
        )


def audit(path, data, formulas):
    # Reuse the app's archive and workbook safety checks; do not permit any
    # external workbook dependencies to reach the independent engine.
    workbook = quiet_call(open_safe, data)
    engine = Engine(workbook)
    if engine.external_required or any(
        cell.data_type == "f"
        and isinstance(cell.value, str)
        and (
            UNSAFE_FUNCTION.search(cell.value)
            or re.search(r"\[[^\]]+\][^!]*!", cell.value)
            or ("|" in cell.value and "!" in cell.value)
        )
        for cell in engine.cells.values()
    ):
        raise ValueError("External or network-capable formulas not supported")

    model = quiet_call(lambda: formulas.ExcelModel().loads(str(path)).finish())
    baseline = quiet_call(model.calculate)
    dc = engine.calculate()
    lookup = {str(key).upper(): key for key in baseline}

    def oracle_key(key):
        sheet, addr = key
        label = "'[" + path.name + "]" + sheet.replace("'", "''") + "'!" + addr
        return lookup.get(label.upper())

    candidates = []
    for key, cell in engine.cells.items():
        if (
            cell.data_type == "n"
            and numeric(cell.value)
            and cell.value > 0
            and oracle_key(key) is not None
        ):
            affected = descendants(engine, key)
            if affected:
                candidates.append((key, affected))
    candidates.sort(key=lambda item: (-len(item[1]), item[0]))
    chosen, distinct = [], set()
    for item in candidates:
        if item[0][0] not in distinct:
            chosen.append(item)
            distinct.add(item[0][0])
        if len(chosen) == 3:
            break
    for item in candidates:
        if len(chosen) == 3:
            break
        if item not in chosen:
            chosen.append(item)

    totals = Counter()
    scenario_results = []
    for overrides, affected in build_scenarios(engine, chosen):
        oracle = quiet_call(
            model.calculate, inputs={oracle_key(k): v for k, v in overrides.items()}
        )
        for key, val in overrides.items():
            check = oracle[oracle_key(key)].value.item()
            if not numeric(check) or not isclose(
                check, val, rel_tol=1e-12, abs_tol=1e-12
            ):
                raise ValueError("Oracle input override did not apply")
        evaluated = engine.calculate(overrides)
        counters = Counter()
        for key in affected:
            ref = oracle_key(key)
            if ref is None or ref not in oracle:
                counters["unverified_missing"] += 1
                continue
            try:
                expected = oracle[ref].value.item()
            except (AttributeError, ValueError):
                counters["unverified_nonscalar"] += 1
                continue
            kind, actual = cell_result(evaluated, key)
            if kind == "error":
                if actual == str(expected):
                    counters["matched_errors"] += 1
                    baseline_kind, baseline_val = cell_result(dc, key)
                    if (
                        baseline_kind == "error"
                        and baseline_val == actual
                        and str(baseline[ref].value.item()) == actual
                    ):
                        counters["preexisting_same_errors"] += 1
                else:
                    counters["mismatched"] += 1
                continue
            if numeric(actual) and numeric(expected):
                if isclose(actual, expected, rel_tol=REL_TOL, abs_tol=ABS_TOL):
                    counters["matched_numeric"] += 1
                else:
                    counters["mismatched"] += 1
                old = baseline[ref].value.item()
                if numeric(old) and not isclose(
                    old, expected, rel_tol=REL_TOL, abs_tol=ABS_TOL
                ):
                    counters["oracle_changed"] += 1
            elif isinstance(actual, str) and isinstance(expected, str):
                counters[
                    "matched_text_or_boolean" if actual == expected else "mismatched"
                ] += 1
            elif isinstance(actual, bool) and str(expected).upper() in (
                "TRUE",
                "FALSE",
            ):
                counters[
                    (
                        "matched_text_or_boolean"
                        if str(actual).upper() == str(expected).upper()
                        else "mismatched"
                    )
                ] += 1
            else:
                counters["unverified_nonnumeric"] += 1
        totals.update(counters)
        scenario_results.append(dict(counters))
    return {
        "inputs": len(chosen),
        "source_sheets": len({key[0] for key, _ in chosen}),
        "scenarios": len(scenario_results),
        "counts": dict(totals),
        "per_scenario": scenario_results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "workbooks", nargs="+", help="Explicit local standalone .xlsx paths"
    )
    args = parser.parse_args()
    try:
        formulas = quiet_call(__import__, "formulas")
    except ImportError:
        print(
            "Install optional dependency: pip install formulas==1.3.4", file=sys.stderr
        )
        return 2

    seen = set()
    summary = Counter()
    workbook_count = 0
    scenario_count = 0
    incomplete = False
    for i, filename in enumerate(args.workbooks, 1):
        try:
            path = Path(filename).expanduser().resolve()
            if path.suffix.lower() != ".xlsx" or not path.is_file():
                raise ValueError("Expected an explicit .xlsx file")
            if path.stat().st_size > 5 * 1024 * 1024:
                raise ValueError("Workbook exceeds audit file size limit")
            data = path.read_bytes()
            digest = sha256(data).digest()
            if digest in seen:
                print(json.dumps({"argument": i, "duplicate_skipped": True}))
                continue
            seen.add(digest)
            workbook_count += 1
            result = quiet_call(audit, path, data, formulas)
            if result["scenarios"] == 0:
                incomplete = True
            scenario_count += result["scenarios"]
            summary.update(result["counts"])
            print(json.dumps({"workbook": workbook_count, **result}, sort_keys=True))
        except Exception as exc:
            # Exception messages may include workbook names, formulas or paths.
            print(json.dumps({"argument": i, "audit_failed": type(exc).__name__}))
            incomplete = True
    print(
        json.dumps(
            {
                "workbooks": workbook_count,
                "scenarios": scenario_count,
                "counts": dict(summary),
                "relative_tolerance": REL_TOL,
                "absolute_tolerance": ABS_TOL,
                "oracle_version": getattr(formulas, "__version__", "unknown"),
            },
            sort_keys=True,
        )
    )
    unverified = sum(v for k, v in summary.items() if k.startswith("unverified_"))
    return 1 if incomplete or summary["mismatched"] or unverified else 0


if __name__ == "__main__":
    raise SystemExit(main())
