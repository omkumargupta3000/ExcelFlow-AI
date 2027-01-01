"""Deterministic workbook agent with inspect/trace/what-if/sensitivity tools.

A bounded intent router selects tools; calculations are always performed by the
formula interpreter. The optional external LLM only narrates verified results.
"""

from __future__ import annotations
import math
import re

from .scenario_language import (
    has_scenario_intent, parse_request, resolve_record, split_clauses,
)

TOOL_LABELS = {
    "inspect": "Inspect workbook",
    "select": "Resolve input and output cells",
    "calculate": "Run deterministic formula engine",
    "trace": "Traverse dependency graph",
    "compare": "Compare baseline and scenario",
    "sensitivity": "Run five what-if cases",
    "verify": "Inspect saved-value check",
    "goal_seek": "Search and verify target scenarios",
}
ACTIONS = {"inspect", "explain", "trace", "compare", "what_if", "sensitivity", "verify"}
SUGGESTIONS = [
    {"action": "explain", "label": "Explain outputs"},
    {"action": "trace", "label": "Trace formulas"},
    {"action": "what_if", "label": "Test a what-if"},
    {"action": "sensitivity", "label": "Find sensitivity"},
    {"action": "verify", "label": "Check saved Excel values"},
]


def normalize(x):
    return re.sub(r"[^a-z0-9]+", " ", str(x).lower()).strip()


def current_value(record, overrides):
    return overrides.get(record["id"], record["value"])


def render_value(value):
    if value is None:
        return "—"
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)):
        return f"{value:,.8g}"
    return str(value)


def resolve_input(question, records, allowed):
    """Resolve by explicit cell address or complete normalized label only."""
    choices = [
        r
        for r in records.values()
        if r["canInput"] and r["kind"] == "number" and r["id"] in allowed
    ]
    q = normalize(question)
    matches = []
    for c in choices:
        label = normalize(c["label"])
        address = normalize(c["id"])
        # Prefer exact workbook cell IDs or longest complete label phrase.
        if address and (" " + address + " ") in (" " + q + " "):
            matches.append((1000 + len(address), c))
        if label and (" " + label + " ") in (" " + q + " "):
            matches.append((len(label), c))
        # Units in parentheses are not required in conversational queries.
        bare = normalize(c["label"].split("(")[0])
        if len(bare) >= 3 and (" " + bare + " ") in (" " + q + " "):
            matches.append((len(bare), c))
    if not matches:
        return None
    top = max(score for score, c in matches)
    best = {c["id"]: c for score, c in matches if score == top}
    return next(iter(best.values())) if len(best) == 1 else None


def parse_scenario(question, current):
    """Restricted numeric patterns; never fall back to guessed values."""
    q = question.lower().replace(",", "")
    signed = r"([-+]?\d+(?:\.\d+)?)"
    m = re.search(
        r"\b(increase(?:s)?|raise(?:s)?|decrease(?:s)?|reduce(?:s)?|lower(?:s)?|drop(?:s)?|rise(?:s)?|goes up|goes down)\b.*?\bby\s*"
        + signed
        + r"\s*(%)?",
        q,
    )
    if m:
        change = float(m.group(2))
        verb = m.group(1)
        sign = (
            -1
            if verb.startswith(("decrease", "reduce", "lower", "drop"))
            or verb == "goes down"
            else 1
        )
        return current + sign * (current * change / 100 if m.group(3) else change)
    m = re.search(r"\b(?:to|at|equals?)\s*[₹$€£]?\s*" + signed + r"\s*(%)?", q)
    if m:
        return float(m.group(1)) / (100 if m.group(2) else 1)
    m = re.search(r"=\s*[₹$€£]?\s*" + signed + r"\s*(%)?", q)
    if m:
        return float(m.group(1)) / (100 if m.group(2) else 1)
    return None


def infer_intent(question):
    q = question.lower()
    if re.search(r"\b(sensitiv\w*|impact range|five scenarios)\b", q):
        return "sensitivity"
    if has_scenario_intent(q):
        return "what_if"
    if re.search(r"\b(verify|validate|saved|cached|accuracy|error|issues?)\b", q):
        return "verify"
    if re.search(r"\b(trace|depend\w*|influence|flowchart|graph)\b", q):
        return "trace"
    if re.search(r"\b(compare|changed|difference|baseline)\b", q):
        return "compare"
    if re.search(r"\b(inspect|overview|summary|workbook structure)\b", q):
        return "inspect"
    if re.search(r"\b(explain|formula|result|calculate|output|how|why)\b", q):
        return "explain"
    return None


def warning_text(result):
    warnings = result.get("warnings", [])
    if not warnings:
        return ""
    return (
        " Please check: "
        + "; ".join(f"{w['message']} ({w['source']})" for w in warnings)
        + ". Partial values may be incomplete."
    )


def explain_rows(results, records):
    lines = []
    for result in results[:12]:
        c = records[result["id"]]
        desc = f"{c['label']} ({c['id']}) uses {c['formula']}."
        if result["error"]:
            desc += f" Calculation unavailable: {result['error']['code']} — {result['error']['message']}."
        else:
            desc += f" Original: {render_value(result['baseline'])}; current: {render_value(result['value'])}."
            if isinstance(result["baseline"], (int, float)) and isinstance(
                result["value"], (int, float)
            ):
                desc += f" Change: {render_value(result['value']-result['baseline'])}."
        if c["references"]:
            desc += (
                " Direct inputs: "
                + ", ".join(
                    records.get(x, {}).get("label", x) for x in c["references"][:10]
                )
                + "."
            )
        lines.append(desc + warning_text(result))
    return "\n\n".join(lines) or "Choose at least one formula output."


def trace_dependencies(records, ids):
    found = set()
    leaves = []
    stack = list(ids)
    while stack and len(found) < 2000:
        rid = stack.pop()
        if rid in found:
            continue
        found.add(rid)
        c = records.get(rid)
        refs = (c or {}).get("references", [])
        if refs:
            stack.extend(refs)
        elif rid not in ids:
            leaves.append({"id": rid, "label": (c or {}).get("label", rid)})
    return leaves, len(found), bool(stack)


def _result(mode, answer, steps, **extras):
    return {
        "mode": mode,
        "answer": answer,
        "steps": steps,
        "suggestions": SUGGESTIONS,
        **extras,
    }


def scenario_lines(out, prior_rows):
    prior = {r["id"]: r for r in prior_rows}
    lines = []
    for r in out:
        b = prior[r["id"]]
        a = b["value"] if not b["error"] else b["error"]["code"]
        c = r["value"] if not r["error"] else r["error"]["code"]
        change = (
            f" (change {render_value(c-a)})"
            if isinstance(a, (int, float)) and not isinstance(a, bool)
            and isinstance(c, (int, float)) and not isinstance(c, bool)
            else ""
        )
        lines.append(
            f"{r['label']}: {render_value(a)} → {render_value(c)}{change}."
            + warning_text(r)
        )
    return lines


def natural_scenario(e, question, records, allowed, raw, ids, before, steps, step, calculate):
    # Explicit "by changing [input]" constrains the goal search rather than
    # supplying an assumed value. Everything else must be explicitly stated.
    modifier = re.search(r"\bby\s+(?:changing|adjusting|varying|altering)\s+(.+?)\s*\??$", question, re.I)
    requested = None
    if modifier:
        matches = resolve_record(modifier.group(1), [
            r for r in records.values() if r["id"] in allowed and r["canInput"] and r["kind"] == "number"
        ])
        if len(matches) != 1:
            return _result("local", "I could not uniquely identify the input to adjust. Please name a confirmed workbook input.", steps, needsInput=True)
        requested = matches[0]["id"]
        question = question[:modifier.start()].strip()
    # Include named intermediate formula cells even if they are not yet in
    # the selected results; recompute them with the current overrides first.
    clauses = split_clauses(question)
    if len(clauses) > 8:
        return _result("local", "Use up to eight changes in a single question. No values were changed.", steps)
    actual = {r["id"]: r for r in before}
    formula_choices = [r for r in records.values() if r["isFormula"]]
    wanted = []
    for clause in clauses:
        for match in resolve_record(clause, formula_choices):
            if match["id"] not in actual and match["id"] not in wanted:
                wanted.append(match["id"])
    if wanted:
        for r in calculate(e, {"outputs": wanted[:10], "overrides": raw}):
            actual[r["id"]] = r
    output_values = {rid: (None if r["error"] or r["warnings"] else r["value"])
                     for rid, r in actual.items()}
    parsed = parse_request(question, records, set(allowed), raw, output_values)
    changes, goals, labels = parsed["changes"], parsed["goals"], parsed["labels"]
    if parsed["issues"]:
        # No partial assumptions are applied if even one clause is ambiguous.
        extras = {}
        if parsed["clauseCount"] == 1 and not changes and not goals:
            extras["needsValue" if parsed["needsValue"] else "needsInput"] = True
        return _result("local",
            "I could not safely resolve the whole request, so no values were changed.\n\n"
            + "\n".join(parsed["issues"])
            + "\n\nUse a workbook label with 'to 100' or 'increase by 10%'; you can join several changes with 'and'.",
            steps, **extras)
    if not changes and not goals:
        return _result("local", "Name at least one confirmed input change or calculated result target.", steps, needsInput=True)
    if requested and not goals:
        return _result("local", "Name a calculated result and target value to search for.", steps)
    descriptions = [
        f"{labels[rid][0]}: {render_value(labels[rid][1])} → {render_value(value)}"
        for rid, value in changes.items()
    ]
    if goals:
        from .goalseek import solve_goal
        target_id, desired = next(iter(goals.items()))
        target = records[target_id]
        if requested in changes:
            return _result("local", "That input already has a specified value; choose a different input to adjust toward the target.", steps)
        if target_id not in actual:
            return _result("local", "The target formula has not been evaluated. Choose a valid calculated result.", steps)
        fixed = {**raw, **changes}
        remaining = [rid for rid in allowed if rid not in changes]
        current_target = actual[target_id]
        step("select", f"Recognized {target['label']} ({target_id}) as a calculated result, not an editable input.")
        step("trace", "Followed its dependency graph to identify confirmed numeric source inputs.")
        solved = solve_goal(e, records, target_id, desired, remaining, fixed, calculate, requested_input=requested)
        step("goal_seek", f"Evaluated {solved['evaluations']} formula-engine cases across {solved['considered']} candidate input(s).")
        summary = (
            f"{target['label']} ({target_id}) is calculated with {target['formula']}. "
            f"Current value: {render_value(current_target['value'])}; requested target: {render_value(desired)}."
        )
        if descriptions:
            summary += "\n\nSpecified changes held fixed: " + "; ".join(descriptions) + "."
        if "ROUND" in str(target["formula"]).upper():
            summary += " The target is based on the formula's rounded result; several slightly different input values can produce the same displayed value."
        summary += "\n\n" + solved["message"] + "\n" + solved["limits"]
        options = []
        if changes and solved["status"] == "found" and not solved["options"] and solved["current_actual"] is not None and math.isclose(solved["current_actual"], desired, abs_tol=solved["tolerance"], rel_tol=0):
            after = calculate(e, {"outputs": list(dict.fromkeys([*ids, target_id])), "overrides": fixed})
            summary += "\n\nThe changes you specified already achieve the target. Preview below; no workbook was changed."
            return _result("local", summary, steps, proposedOverride=changes, results=after)
        for option in solved["options"]:
            proposed = {**changes, **option["overrides"]}
            proposed_outputs = list(dict.fromkeys([*ids, target_id]))
            out = calculate(e, {"outputs": proposed_outputs, "overrides": {**raw, **proposed}})
            match = next(r for r in out if r["id"] == target_id)
            if match["error"] or match["warnings"] or not math.isclose(match["value"], desired, abs_tol=solved["tolerance"], rel_tol=0):
                continue
            options.append({
                "input": option["input"], "label": option["label"],
                "current": option["current"], "value": option["new"],
                "actual": match["value"], "desired": desired,
                "proposedOverride": proposed,
                "results": out, "range": option["range"],
            })
        if options:
            summary += "\n\nEach alternative changes only the named input (plus any changes you specified), with every other current assumption held constant. These are independently verified alternatives, not a unique required answer."
            for i, option in enumerate(options, 1):
                summary += (
                    f"\n{i}. {option['label']}: {render_value(option['current'])} → {format(option['value'], '.15g')}; "
                    f"{target['label']} = {render_value(option['actual'])}."
                )
            summary += "\n\nSelect an alternative below to preview it, then apply only if you choose."
        elif solved["status"] == "found":
            summary += "\n\nNo alternative survived final verification. No scenario was changed."
        return _result("local", summary, steps, goalOptions=options,
                       goalTarget={"id": target_id, "label": target["label"], "desired": desired},
                       results=[current_target])
    step("select", f"Resolved {len(changes)} confirmed numeric input(s): " + "; ".join(descriptions))
    out = calculate(e, {"outputs": ids, "overrides": {**raw, **changes}})
    step("calculate", f"Recomputed {len(out)} output(s) using all proposed changes together.")
    step("compare", "Compared the scenario to current inputs; no workbook was changed.")
    return _result(
        "local", "Scenario: " + "; ".join(descriptions) + ".\n\n"
        + "\n".join(scenario_lines(out, before))
        + "\n\nThe original workbook and active scenario are unchanged until you apply this result.",
        steps, proposedOverride=changes, results=out,
    )


def run_agent(e, payload, calculate):
    records = e["records"]
    query = payload.get("question", "")
    if not isinstance(query, str) or len(query) > 1200:
        raise ValueError("Enter a question of up to 1200 characters")
    intent = payload.get("action") or infer_intent(query)
    if intent and intent not in ACTIONS:
        raise ValueError("Unsupported assistant action")
    if not intent:
        return _result(
            "local",
            "I can inspect workbooks, explain formulas, trace dependencies, compare scenarios, change several inputs at once, find ways to reach a calculated result, and check saved values. Name a workbook cell and an explicit change or target.",
            [],
        )
    steps = []

    def step(tool, summary):
        steps.append({"tool": tool, "label": TOOL_LABELS[tool], "summary": summary})

    if intent == "inspect":
        stats = e.get("stats", {})
        step("inspect", "Inspected actual workbook cells and formula references.")
        return _result(
            "local",
            f"{len(records)} populated cells; {sum(c['isFormula'] for c in records.values())} formula cells; {sum(bool(c['error']) for c in records.values())} calculation issues. Suggested roles are advisory, not numerical predictions.",
            steps,
        )
    if intent == "verify":
        cache = e.get("cacheCheck", {})
        step("verify", "Read the persisted Excel baseline comparison report.")
        if not cache:
            return _result("local", "No saved-value comparison is available.", steps)
        return _result(
            "local",
            f"Saved values matched: {cache.get('matched',0)}. Saved source errors matched: {cache.get('matched_errors',0)}. Differences: {cache.get('different',0)}. Missing cached results: {cache.get('missing',0)}. Cached Excel values can be stale; this is a baseline consistency check, not a universal guarantee.",
            steps,
        )
    ids = payload.get("outputs", [])
    if not isinstance(ids, list):
        raise ValueError("Invalid output selection")
    target = payload.get("target")
    if target:
        if target not in ids:
            raise ValueError("Choose an already selected formula output")
        ids = [target]
    ids = list(dict.fromkeys(ids))[:30]
    raw = payload.get("overrides", {})
    if not isinstance(raw, dict):
        raise ValueError("Invalid overrides")
    # The calculation API validates IDs/types and does not mutate the workbook.
    base_payload = {"outputs": ids, "overrides": raw}
    if not ids:
        return _result(
            "local",
            "Select one or more actual formula outputs in the workbook inventory first.",
            steps,
        )
    before = calculate(e, base_payload)
    step("calculate", f"Evaluated {len(before)} selected formula output(s).")
    if intent == "trace":
        leaves, n, truncated = trace_dependencies(records, ids)
        step("trace", f"Visited {n} reachable cells in the dependency graph.")
        detail = explain_rows(before, records)
        leaf_text = (
            ", ".join(f"{c['label']} ({c['id']})" for c in leaves[:20])
            or "No non-formula sources found."
        )
        return _result(
            "local",
            detail
            + "\n\nSource assumptions: "
            + leaf_text
            + (" (truncated)" if truncated or len(leaves) > 20 else ""),
            steps,
            results=before,
        )
    if intent in ("compare", "explain"):
        if intent == "compare":
            step(
                "compare",
                "Compared recomputed outputs against the original workbook baseline.",
            )
        return _result(
            "local",
            "Local formula explanation (no external model used).\n\n"
            + explain_rows(before, records),
            steps,
            results=before,
        )
    allowed = payload.get("inputs", [])
    if not isinstance(allowed, list) or len(allowed) > 250:
        raise ValueError("Invalid confirmed inputs")
    input_id = payload.get("input")
    if intent == "what_if" and query and not input_id and payload.get("value") is None:
        return natural_scenario(e, query, records, allowed, raw, ids, before, steps, step, calculate)
    record = (
        records.get(input_id)
        if input_id
        else resolve_input(query, records, set(allowed))
    )
    if (
        not record
        or record["id"] not in allowed
        or not record["canInput"]
        or record["kind"] != "number"
    ):
        return _result(
            "local",
            "Choose a confirmed numeric input from the dropdown, or name it exactly in your question. I will not guess which cell to change.",
            steps,
            needsInput=True,
        )
    v = current_value(record, raw)
    if isinstance(v, bool) or not isinstance(v, (float, int)) or not math.isfinite(v):
        raise ValueError("Selected input has no finite numeric value")
    step("select", f"Resolved {record['label']} ({record['id']}) = {render_value(v)}.")
    if intent == "sensitivity":
        if v == 0:
            return _result(
                "local",
                "The chosen input is zero. A percentage sensitivity range would repeat the same value; use an explicit what-if value instead.",
                steps,
            )
        results = []
        for f in [0.8, 0.9, 1, 1.1, 1.2]:
            amount = v * f
            out = calculate(
                e, {"outputs": ids, "overrides": {**raw, record["id"]: amount}}
            )
            results.append({"input": amount, "outputs": out})
        step(
            "sensitivity",
            "Executed five independent scenarios at 80%, 90%, 100%, 110% and 120%.",
        )
        lines = [
            f"{render_value(row['input'])}: "
            + "; ".join(
                f"{x['label']} = {x['error']['code'] if x['error'] else render_value(x['value'])}"
                + warning_text(x)
                for x in row["outputs"][:5]
            )
            for row in results
        ]
        return _result(
            "local",
            f"Sensitivity of {record['label']} (only this input changes):\n"
            + "\n".join(lines),
            steps,
            scenarioRows=results,
            inputLabel=record["label"],
        )
    new = payload.get("value")
    if new is None:
        new = parse_scenario(query, v)
    if isinstance(new, bool):
        raise ValueError("Expected numeric scenario input")
    try:
        new = float(new) if new is not None else None
    except (TypeError, ValueError):
        raise ValueError("Enter a valid numeric scenario value")
    if new is None:
        return _result(
            "local",
            "Enter the proposed numeric value using the scenario controls. No values were changed.",
            steps,
            needsValue=True,
        )
    if not math.isfinite(new):
        raise ValueError("Scenario value must be finite")
    out = calculate(e, {"outputs": ids, "overrides": {**raw, record["id"]: new}})
    step(
        "calculate",
        f"Recomputed {len(out)} output(s) with the proposed temporary assumption.",
    )
    step("compare", "Compared the scenario to current inputs; no workbook was changed.")
    prior = {r["id"]: r for r in before}
    lines = []
    for r in out:
        b = prior[r["id"]]
        a = b["value"] if not b["error"] else b["error"]["code"]
        c = r["value"] if not r["error"] else r["error"]["code"]
        change = (
            f" (change {render_value(c-a)})"
            if isinstance(a, (int, float)) and isinstance(c, (int, float))
            else ""
        )
        lines.append(
            f"{r['label']}: {render_value(a)} → {render_value(c)}{change}."
            + warning_text(r)
        )
    return _result(
        "local",
        f"Scenario: {record['label']} {render_value(v)} → {render_value(new)}.\n\n"
        + "\n".join(lines)
        + "\n\nThe original workbook and active scenario are unchanged until you apply this result.",
        steps,
        proposedOverride={record["id"]: new},
        results=out,
    )
