"""Bounded, deterministic one-input-at-a-time goal seeking.

The formula evaluator is the only numerical oracle. Search probes are temporary;
neither the workbook nor the supplied scenario overrides are changed.
"""
from __future__ import annotations

import math
import sys
import time

MAX_CANDIDATES = 6
MAX_EVALUATIONS = 256
MAX_PER_INPUT = 42
MAX_SECONDS = 6.0
MAX_FACTOR = 100.0
ZERO_UPPER = 1000.0
FACTORS = (0.01, 0.025, 0.05, 0.1, 0.2, 0.35, 0.5, 0.75,
           1.0, 1.25, 1.5, 2.0, 3.0, 5.0, 10.0, 20.0, 50.0, 100.0)
LIMITS = (
    "One confirmed numeric dependency at a time; all other inputs stay fixed. "
    "Positive or negative existing values retain their sign, with magnitudes "
    "between 1/100 and 100 times their current magnitude (finite bounds). "
    "A zero input is searched from 0 to 1,000. Up to six inputs, 42 probes each, "
    "256 total formula evaluations, and a six-second search-start budget. "
    "This is a bounded numerical search, not a global optimum, exhaustive proof "
    "of feasibility, or validation of the real-world input domain."
)
_INVALID = object()


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (OverflowError, ValueError, TypeError):
        return None
    return number if math.isfinite(number) else None


def _ancestors(records, target_id):
    visited = {target_id}
    stack = list(records[target_id].get("references", []))
    while stack:
        rid = stack.pop()
        if rid in visited:
            continue
        visited.add(rid)
        stack.extend(records.get(rid, {}).get("references", []))
    visited.discard(target_id)
    return visited


def _domain(current):
    if current == 0:
        return (0.0, ZERO_UPPER), [0.0, 0.001, 0.01, 0.1, 0.5, 1.0, 2.0,
                                   5.0, 10.0, 25.0, 50.0, 100.0,
                                   250.0, 500.0, 1000.0]
    sign = -1 if current < 0 else 1
    magnitude = abs(current)
    floor = max(math.ulp(0.0), magnitude / MAX_FACTOR)
    ceiling = min(sys.float_info.max, magnitude * MAX_FACTOR)
    values = {sign * min(ceiling, max(floor, magnitude * factor)) for factor in FACTORS}
    values.add(current)
    lo, hi = sorted((sign * floor, sign * ceiling))
    # Probe likely-small changes first across both directions.
    points = sorted(values, key=lambda x: (abs(x / current - 1), x))
    return (lo, hi), points


def _relative_change(current, proposed):
    return abs(proposed / current - 1) if current else abs(proposed)


def solve_goal(e, records, target_id, desired, allowed_inputs, overrides, calculate,
               requested_input=None):
    """Find independently verified alternatives that achieve one output target.

    Parameters use the same record IDs, scenario overrides and calculate callback
    as the workbook API. Returns an explanation, exact search limits, probe
    counts, and zero or more distinct one-input proposals. Each proposed value
    has been evaluated by the real calculator within the stated tolerance.
    """
    target = records.get(target_id)
    desired = _number(desired)
    if not target or not target.get("isFormula") or desired is None:
        raise ValueError("Choose a formula output and a finite numeric target.")
    if not isinstance(allowed_inputs, (list, tuple, set)) or len(allowed_inputs) > 250:
        raise ValueError("Invalid confirmed input list.")
    if not isinstance(overrides, dict):
        raise ValueError("Invalid current scenario.")

    started = time.monotonic()
    evaluations = 0
    hit_budget = False
    tolerance = max(1e-9, abs(desired) * 1e-9)
    options = []
    searched = []
    baseline = None

    def response(status, message):
        return {
            "status": status, "message": message, "options": options,
            "evaluations": evaluations, "considered": len(searched),
            "eligible": len(eligible), "tolerance": tolerance,
            "limits": LIMITS, "searched": searched,
            "current_actual": baseline, "budgetExhausted": hit_budget,
        }

    ancestor_ids = _ancestors(records, target_id)
    eligible = []
    for rid in dict.fromkeys(allowed_inputs):
        r = records.get(rid, {})
        if (rid in ancestor_ids and r.get("canInput") and not r.get("isFormula")
                and r.get("kind") == "number"
                and _number(overrides.get(rid, r.get("value"))) is not None):
            eligible.append(rid)
    if requested_input is not None:
        if requested_input not in eligible:
            raise ValueError("Choose a confirmed numeric input that influences this output.")
        eligible = [requested_input]

    def evaluate(changes):
        nonlocal evaluations, hit_budget
        if evaluations >= MAX_EVALUATIONS or time.monotonic() - started >= MAX_SECONDS:
            hit_budget = True
            return _INVALID
        evaluations += 1
        try:
            rows = calculate(e, {"overrides": {**overrides, **changes},
                                 "outputs": [target_id]})
            if not isinstance(rows, list) or len(rows) != 1:
                return _INVALID
            row = rows[0]
            if row.get("id") != target_id or row.get("error") or row.get("warnings"):
                return _INVALID
            result = _number(row.get("value"))
            return _INVALID if result is None else result
        except (ValueError, TypeError, ArithmeticError):
            return _INVALID

    def matches(actual):
        return actual is not _INVALID and abs(actual - desired) <= tolerance

    current_target = evaluate({})
    if current_target is _INVALID:
        return response("invalid", "The current target is not a valid, complete numeric "
                        "result. Resolve its formula errors or linked-cell warnings first.")
    baseline = current_target
    if matches(baseline):
        return response("found", "The current scenario already meets the requested target "
                        "within tolerance. No input change is needed.")
    if not eligible:
        return response("not_found", "No confirmed numeric upstream input is available. "
                        "Choose a genuine editable input in Check cells first.")

    for rid in eligible[:MAX_CANDIDATES]:
        if evaluations >= MAX_EVALUATIONS or time.monotonic() - started >= MAX_SECONDS:
            hit_budget = True
            break
        r = records[rid]
        current = _number(overrides.get(rid, r.get("value")))
        bounds, points = _domain(current)
        probes = {current: baseline}
        before = evaluations
        candidate = None

        def probe(x):
            if x in probes:
                return probes[x]
            if evaluations - before >= MAX_PER_INPUT:
                return _INVALID
            value = evaluate({rid: x})
            probes[x] = value
            return value

        # Coarse probes span the declared finite, sign-preserving domain.
        # Retain invalid points so refinement never spans a known error gap.
        hits = []
        for x in points:
            if hit_budget:
                break
            actual = probe(x)
            if matches(actual):
                hits.append((x, actual))
                break
        if hits:
            candidate = min(hits, key=lambda pair: _relative_change(current, pair[0]))

        # Refine an adjacent sign-crossing bracket. A sign crossing alone is
        # never accepted: discontinuous/rounded functions may jump over targets.
        if candidate is None and not hit_budget:
            ordered = sorted(probes.items())
            brackets = []
            for left, right in zip(ordered, ordered[1:]):
                x1, y1 = left
                x2, y2 = right
                if y1 is _INVALID or y2 is _INVALID:
                    continue
                if (y1 < desired < y2) or (y2 < desired < y1):
                    distance = min(_relative_change(current, x1),
                                   _relative_change(current, x2))
                    brackets.append((distance, x1, y1, x2, y2))
            brackets.sort(key=lambda item: item[0])
            for _, lo, ylo, hi, yhi in brackets:
                while evaluations - before < MAX_PER_INPUT and not hit_budget:
                    # Use interpolation when well inside the bracket; otherwise
                    # bisect. The scaled midpoint avoids overflow of lo+hi.
                    span = hi - lo
                    ratio = (desired - ylo) / (yhi - ylo)
                    if math.isfinite(ratio) and 0.1 <= ratio <= 0.9:
                        x = lo * (1 - ratio) + hi * ratio
                    else:
                        x = lo / 2 + hi / 2
                    if not math.isfinite(x) or not lo < x < hi:
                        break
                    actual = probe(x)
                    if actual is _INVALID:
                        break
                    if matches(actual):
                        candidate = (x, actual)
                        break
                    if (actual < desired) == (ylo < desired):
                        lo, ylo = x, actual
                    else:
                        hi, yhi = x, actual
                if candidate is not None or hit_budget:
                    break

        # Excel numeric inputs carry 15 significant digits. Normalize the
        # proposed input before publishing it, and independently evaluate the
        # normalized number. This avoids binary artifacts at ROUND boundaries
        # (e.g. 23409.999999999996 instead of the actual 23410 input).
        if candidate is not None:
            proposed, actual = candidate
            normalized = float(format(proposed, ".15g"))
            if normalized != proposed:
                checked = probe(normalized)
                candidate = (normalized, checked) if matches(checked) else None

        searched.append({
            "input": rid, "label": r.get("label", rid), "range": list(bounds),
            "evaluations": evaluations - before, "found": bool(candidate),
        })
        if candidate is not None:
            proposed, actual = candidate
            # The candidate is itself a real calculate() response, never a
            # predicted/interpolated result. Preserve the exact probed value.
            options.append({
                "input": rid, "label": r.get("label", rid), "current": current,
                "new": proposed, "actual": actual, "desired": desired,
                "error": abs(actual - desired), "overrides": {rid: proposed},
                "range": list(bounds), "relativeChange": _relative_change(current, proposed),
            })

    options.sort(key=lambda item: (item["relativeChange"], item["input"]))
    if options:
        return response("found", "Verified one-input alternatives are available within "
                        "the stated tolerance. These are not global optimum recommendations; "
                        "nothing has been applied.")
    return response("not_found", "No verified one-input solution was found in the bounded "
                    "search. This does not prove the target is impossible. Consider a different "
                    "confirmed input, a different target, or a separately validated domain.")
