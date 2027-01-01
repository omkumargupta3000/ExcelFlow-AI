"""Conservative natural-language scenario parser.

Recognizes workbook labels and addresses, not free-form guessed values. Each
clause must supply one uniquely matched cell and explicit numeric change.
"""
from __future__ import annotations

import math
import re


def normalize(text):
    q = re.sub(r"\b(?:kilomet(?:er|re)s?|kms)\b", "km", str(text).lower())
    # Accept conversational filler ("cost is per kilometer is increased").
    q = re.sub(r"\b(?:the|is)\b", " ", q)
    return re.sub(r"[^a-z0-9]+", " ", q).strip()


def phrases(record):
    address = normalize(record["id"])
    full = normalize(record["label"])
    bare = normalize(record["label"].split("(")[0])
    return [(address, 1000 + len(address)), (full, len(full)), (bare, len(bare))]


def resolve_record(question, choices):
    """Return unique matches after suppressing nested shorter label phrases."""
    q = " " + normalize(question) + " "
    matches = []
    for record in choices:
        for phrase, score in phrases(record):
            if not phrase or (score < 1000 and len(phrase) < 2):
                continue
            needle = " " + phrase + " "
            offset = 0
            while (start := q.find(needle, offset)) >= 0:
                matches.append((start, start + len(needle), score, record))
                offset = start + 1
    # If a shorter label is contained within a longer one at the same location,
    # it describes the same phrase, not a separate requested input.
    distinct = []
    spans = {}
    for start, end, score, _ in matches:
        spans[start, end] = max(spans.get((start, end), 0), score)
    for start, end, score, record in matches:
        if any(a <= start and b >= end and other_score > score
               for (a, b), other_score in spans.items()):
            continue
        distinct.append(record)
    # An exact cell address disambiguates only duplicate labels of the same
    # address; distinct named cells still need separate clauses.
    addressed = {r["id"]: r for _, _, score, r in matches if score >= 1000}
    if len(addressed) == 1:
        chosen = next(iter(addressed.values()))
        label = normalize(chosen["label"].split("(")[0])
        distinct = [r for r in distinct if r["id"] == chosen["id"] or normalize(r["label"].split("(")[0]) != label]
    return list({r["id"]: r for r in distinct}.values())[:12]


def ungroup_numbers(text):
    def replace(match):
        token = match.group(0)
        if re.fullmatch(r"\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3}", token):
            return token.replace(",", "")
        return token
    return re.sub(r"(?<!\d)\d+(?:,\d+)+(?!\d)", replace, text)


def split_clauses(question):
    # Preserve standard and Indian thousands separators; commas between
    # assumptions still split them, and malformed grouping is rejected.
    q = ungroup_numbers(question)
    return [x.strip(" ,;?") for x in re.split(r"\b(?:and|then|also)\b|[,;]", q, flags=re.I) if x.strip(" ,;?")]


_NUMBER = r"(?P<number>[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)(?![\w.])\s*(?P<percent>%)?"
_CURRENCY = r"[₹$€£]?\s*"
_UP = r"(?:increase\w*|rais\w*|rise\w*|grow\w*|go(?:es)? up)"
_DOWN = r"(?:decreas\w*|reduc\w*|lower\w*|drop\w*|fall\w*|go(?:es)? down)"


def parse_change(question, current):
    """Absolute to/at/= or signed relative by; reject multiple numeric specs."""
    q = ungroup_numbers(question.lower())
    absolute = re.compile(r"(?:\b(?:to|at|equals?|becomes?|reaches?|is now|is set at|is|target(?:ed)?(?: at)?)\s+|=\s*)" + _CURRENCY + _NUMBER)
    relative = re.compile(r"\b(?P<verb>" + _UP + "|" + _DOWN + r")\b(?:\s*|[^;?!]*?\bby\s+)" + _CURRENCY + _NUMBER)
    # More than one change in a single clause is ambiguous. In particular
    # 'increase by 10 to 60' should not silently ignore part of the request.
    matches = [(m, "absolute") for m in absolute.finditer(q)] + [(m, "relative") for m in relative.finditer(q)]
    if len(matches) != 1:
        return None
    m, mode = matches[0]
    amount = float(m.group("number"))
    if mode == "absolute":
        value = amount / 100 if m.group("percent") else amount
    else:
        if amount < 0:
            return None  # "decrease by -10" is a contradictory direction.
        verb = m.group("verb")
        sign = -1 if re.fullmatch(_DOWN, verb) else 1
        value = current + sign * (current * amount / 100 if m.group("percent") else amount)
    return value if math.isfinite(value) else None


def has_scenario_intent(question):
    return bool(re.search(
        r"\b(?:what\s*if|what-if|increase\w*|decrease\w*|chang\w*|set|raise\w*|reduc\w*|lower\w*|drop\w*|reach\w*|target|goal|becomes?|make|achieve)\b|=|\b(?:to|at)\s*[₹$€£]?\s*[-+]?\d",
        question, flags=re.I,
    ))


def parse_request(question, records, allowed, current_overrides, output_values):
    """Resolve a multi-clause request into confirmed source changes and one goal.

    output_values maps actual calculated output IDs to their current values.
    Ambiguous/unrecognized clauses are reported; no partial changes are returned.
    """
    choices = [r for r in records.values() if
               (r["id"] in allowed and r["canInput"] and r["kind"] == "number")
               or (r["isFormula"] and r["id"] in output_values)]
    changes, goals, labels, issues = {}, {}, {}, []
    needs_value = None
    clauses = split_clauses(question)
    for clause in clauses:
        # A trailing question about the result is not another assumption.
        if re.fullmatch(r"(?:what (?:would|will|are)? ?(?:be )?(?:result|results|output|outputs|cost|total)|show (?:me )?(?:result|results|output|outputs))", normalize(clause)):
            continue
        matches = resolve_record(clause, choices)
        if len(matches) != 1:
            candidates = ", ".join(f"{r['label']} ({r['id']})" for r in matches)
            issues.append(f"'{clause}': " + (f"matches multiple cells: {candidates}" if matches else "no unique confirmed numeric input or calculated result matches"))
            continue
        record = matches[0]
        rid = record["id"]
        old = output_values.get(rid) if record["isFormula"] else current_overrides.get(rid, record["value"])
        if isinstance(old, bool) or not isinstance(old, (float, int)) or not math.isfinite(old):
            issues.append(f"{record['label']} has no valid finite current value.")
            continue
        value = parse_change(clause, old)
        if value is None:
            needs_value = record
            issues.append(f"{record['label']}: specify an exact value (to 100) or an explicit change (increase by 10%).")
            continue
        labels[rid] = (record["label"], old)
        dest = goals if record["isFormula"] else changes
        if rid in dest and not math.isclose(value, dest[rid], rel_tol=1e-12, abs_tol=1e-12):
            issues.append(f"{record['label']} has conflicting requested values.")
        dest[rid] = value
    if len(goals) > 1:
        issues.append("Only one calculated result can be targeted at a time. Choose one target output.")
    return {"changes": changes, "goals": goals, "labels": labels,
            "issues": issues, "needsValue": needs_value,
            "clauseCount": len(clauses)}
