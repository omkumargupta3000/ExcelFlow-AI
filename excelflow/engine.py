"""Excel formula parser and sandboxed evaluator. No Python eval, macros or external I/O."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from math import isfinite, sqrt, pow as real_pow
from decimal import (
    Decimal,
    ROUND_HALF_UP,
    ROUND_UP,
    ROUND_DOWN,
    ROUND_FLOOR,
    localcontext,
)
from statistics import median
from collections import defaultdict
import re

from openpyxl.formula import Tokenizer
from openpyxl.utils.cell import range_boundaries, get_column_letter
from openpyxl.utils.datetime import to_excel

MAX_RANGE = 12000
MAX_FORMULA = 8000
MAX_EVAL_NODES = 100000
MAX_GRAPH_EDGES = 100000
MAX_WARNING_ASSIGNMENTS = 100000
MAX_TEXT_LENGTH = 32767
NONMASKABLE = frozenset(("#UNSUPPORTED!", "#LIMIT!", "#CYCLE!", "#EXTERNAL!"))
from .links import workbook_basename


class FormulaError(Exception):
    def __init__(self, code, message=None):
        self.code = code
        self.message = message or code
        super().__init__(self.message)


class WarningGraphLimit(ValueError):
    """Abort workbook inspection rather than silently dropping diagnostics."""


@dataclass
class Range:
    rows: list

    def flat(self):
        return [x for row in self.rows for x in row]


class Parser:
    """Pratt parser for the supported Excel expression subset."""

    BP = {
        "=": 10,
        "<>": 10,
        "<": 10,
        ">": 10,
        "<=": 10,
        ">=": 10,
        "&": 20,
        "+": 30,
        "-": 30,
        "*": 40,
        "/": 40,
        "^": 50,
    }

    def __init__(self, formula):
        if len(formula) > MAX_FORMULA:
            raise FormulaError("#LIMIT!", "Formula exceeds length limit")
        try:
            self.tokens = [
                t for t in Tokenizer(formula).items if t.type != "WHITE-SPACE"
            ]
        except Exception as exc:
            raise FormulaError("#UNSUPPORTED!", str(exc)) from exc
        self.i = 0

    def peek(self):
        return self.tokens[self.i] if self.i < len(self.tokens) else None

    def pop(self):
        t = self.peek()
        if t is None:
            raise FormulaError("#VALUE!", "Unexpected end of formula")
        self.i += 1
        return t

    def parse(self):
        node = self.expr(0)
        if self.peek():
            raise FormulaError(
                "#UNSUPPORTED!", "Unexpected token: " + self.peek().value
            )
        return node

    def expr(self, min_bp=0):
        t = self.pop()
        if t.type == "OPERATOR-PREFIX" and t.value in ("+", "-"):
            left = ("unary", t.value, self.expr(60))
        elif t.type == "PAREN" and t.subtype == "OPEN":
            left = self.expr()
            q = self.pop()
            if q.type != "PAREN" or q.subtype != "CLOSE":
                raise FormulaError("#VALUE!", "Unmatched parenthesis")
        elif t.type == "FUNC" and t.subtype == "OPEN":
            name = t.value[:-1].upper().removeprefix("_XLFN.").removeprefix("_XLWS.")
            args = []
            while True:
                q = self.peek()
                if not q:
                    raise FormulaError("#VALUE!", "Unclosed function")
                if q.type == "FUNC" and q.subtype == "CLOSE":
                    if args and self.tokens[self.i - 1].type == "SEP":
                        args.append(("val", None))
                    self.pop()
                    break
                if q.type == "SEP" and q.subtype == "ARG":
                    args.append(("val", None))
                    self.pop()
                    continue
                args.append(self.expr())
                q = self.peek()
                if q and q.type == "SEP" and q.subtype == "ARG":
                    self.pop()
                    continue
                if q and q.type == "FUNC" and q.subtype == "CLOSE":
                    self.pop()
                    break
                raise FormulaError("#VALUE!", "Invalid function arguments")
            left = ("func", name, args)
        elif t.type == "OPERAND":
            if t.subtype == "RANGE":
                left = ("ref", t.value)
            elif t.subtype == "NUMBER":
                left = ("val", float(t.value))
            elif t.subtype == "TEXT":
                left = ("val", t.value[1:-1].replace('""', '"'))
            elif t.subtype == "LOGICAL":
                left = ("val", t.value.upper() == "TRUE")
            elif t.subtype == "ERROR":
                left = ("error", t.value)
            else:
                raise FormulaError("#UNSUPPORTED!", "Unsupported operand " + t.value)
        else:
            raise FormulaError("#UNSUPPORTED!", "Unsupported token " + t.value)
        while True:
            t = self.peek()
            if not t:
                break
            if t.type == "OPERATOR-POSTFIX" and t.value == "%" and 70 >= min_bp:
                self.pop()
                left = ("post", left)
                continue
            if (
                t.type != "OPERATOR-INFIX"
                or t.value not in self.BP
                or self.BP[t.value] < min_bp
            ):
                break
            self.pop()
            left = ("bin", t.value, left, self.expr(self.BP[t.value] + 1))
        return left


def refs(node):
    typ = node[0]
    if typ == "ref":
        yield node[1]
    elif typ == "func":
        for a in node[2]:
            yield from refs(a)
    elif typ == "bin":
        yield from refs(node[2])
        yield from refs(node[3])
    elif typ == "unary":
        yield from refs(node[2])
    elif typ == "post":
        yield from refs(node[1])


def scalar(value):
    if isinstance(value, Range):
        if len(value.rows) == 1 and len(value.rows[0]) == 1:
            return value.rows[0][0]
        raise FormulaError("#VALUE!", "Array result needs an aggregation")
    return value


def flatten(items):
    return [x for v in items for x in (v.flat() if isinstance(v, Range) else [v])]


def num(v):
    v = scalar(v)
    if v is None or v == "":
        return 0
    if isinstance(v, (date, datetime)):
        return to_excel(v)
    if isinstance(v, (int, float)):
        return v
    try:
        return float(v)
    except (ValueError, TypeError):
        raise FormulaError("#VALUE!", "Expected number")


def truth(v):
    v = scalar(v)
    if isinstance(v, str):
        if v.upper() in ("TRUE", "FALSE"):
            return v.upper() == "TRUE"
        raise FormulaError("#VALUE!", "Expected logical value")
    return bool(v)


def fmt(v):
    v = scalar(v)
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def bounded_concat(values):
    """Build concatenated text incrementally, enforcing Excel's cell limit."""
    pieces = []
    size = 0
    for value in values:
        text = fmt(value)
        size += len(text)
        if size > MAX_TEXT_LENGTH:
            raise FormulaError(
                "#VALUE!", f"Text result exceeds {MAX_TEXT_LENGTH} characters"
            )
        if text:
            pieces.append(text)
    return "".join(pieces)


def significant_decimal(value):
    """Normalize a numeric operand to Excel's 15-significant-digit precision.

    Keep ordinary calculation intermediates as floats; normalize only at
    comparison/rounding boundaries to remove binary representation artifacts.
    """
    value = num(value)
    try:
        if not isfinite(value):
            raise FormulaError("#NUM!", "Non-finite numeric operand")
        return Decimal(format(int(value) if isinstance(value, bool) else value, ".15g"))
    except (ArithmeticError, ValueError, TypeError):
        raise FormulaError("#NUM!", "Invalid numeric operand")


def compare(a, b, op):
    a, b = scalar(a), scalar(b)
    if a is None:
        a = "" if isinstance(b, str) else 0
    if b is None:
        b = "" if isinstance(a, str) else 0
    if isinstance(a, str) and isinstance(b, str):
        a, b = a.casefold(), b.casefold()
    elif isinstance(a, bool) and isinstance(b, bool):
        pass
    elif (
        isinstance(a, (int, float))
        and not isinstance(a, bool)
        and isinstance(b, (int, float))
        and not isinstance(b, bool)
    ):
        a, b = significant_decimal(a), significant_decimal(b)
    elif type(a) != type(b):

        def rank(v):
            return 2 if isinstance(v, bool) else 1 if isinstance(v, str) else 0

        a, b = (rank(a), fmt(a)), (rank(b), fmt(b))
    try:
        return {
            "=": lambda: a == b,
            "<>": lambda: a != b,
            "<": lambda: a < b,
            ">": lambda: a > b,
            "<=": lambda: a <= b,
            ">=": lambda: a >= b,
        }[op]()
    except TypeError:
        raise FormulaError("#VALUE!", "Incompatible operands")


def criteria_match(v, criteria):
    criteria = scalar(criteria)
    if not isinstance(criteria, str):
        return compare(v, criteria, "=")
    m = re.match(r"^(<=|>=|<>|=|<|>)(.*)$", criteria)
    op, rhs = (m.group(1), m.group(2)) if m else ("=", criteria)
    if any(ch in rhs for ch in "*?~"):
        if op not in ("=", "<>"):
            raise FormulaError(
                "#UNSUPPORTED!", "Wildcard criteria require equality or inequality"
            )
        pat = ""
        i = 0
        while i < len(rhs):
            ch = rhs[i]
            if ch == "~" and i + 1 < len(rhs) and rhs[i + 1] in "*?~":
                i += 1
                pat += re.escape(rhs[i])
            elif ch == "*":
                pat += ".*"
            elif ch == "?":
                pat += "."
            else:
                pat += re.escape(ch)
            i += 1
        match = bool(re.fullmatch(pat, fmt(v), re.IGNORECASE))
        if op in ("=", "<>"):
            return match if op == "=" else not match
    try:
        rhs = float(rhs)
        if isinstance(v, str):
            v = float(v)
    except (ValueError, TypeError):
        pass
    return compare(v, rhs, op)


def as_range(v):
    return v if isinstance(v, Range) else Range([[v]])


def round_excel(v, d=0, rounding=ROUND_HALF_UP):
    d = int(significant_decimal(d))
    if abs(d) > 100:
        raise FormulaError("#NUM!", "Unsupported rounding precision")
    try:
        # Excel numbers may approach 1e308, so the default Decimal context
        # would reject valid large values when quantizing fractional places.
        with localcontext() as ctx:
            ctx.prec = 430
            rounded = significant_decimal(v).quantize(
                Decimal("1").scaleb(-d), rounding=rounding
            )
        result = float(rounded)
        if not isfinite(result):
            raise FormulaError("#NUM!", "Rounding overflow")
        return result
    except FormulaError:
        raise
    except (ArithmeticError, ValueError, TypeError):
        raise FormulaError("#NUM!", "Invalid round")


def power_excel(base, exponent):
    """Return only real finite power results with Excel error semantics."""
    base, exponent = num(base), num(exponent)
    if not isfinite(base) or not isfinite(exponent):
        raise FormulaError("#NUM!", "Non-finite power operand")
    if base == 0:
        if exponent == 0:
            raise FormulaError("#NUM!", "Zero to the power zero")
        if exponent < 0:
            raise FormulaError("#DIV/0!", "Zero to a negative power")
    try:
        # math.pow avoids complex values and giant Python integer exponentiation.
        value = real_pow(base, exponent)
        if not isfinite(value):
            raise FormulaError("#NUM!", "Power overflow")
        return value
    except (ArithmeticError, ValueError, OverflowError):
        raise FormulaError("#NUM!", "Power is outside the real finite domain")


class Engine:
    def __init__(
        self,
        workbook,
        companions=None,
        link_manifest=None,
        companion_manifests=None,
        main_name=None,
    ):
        self.wb = workbook
        self.cells = {}
        self.sheetmap = {}
        self._sheets = {}
        self._workbooks = {}
        self._namespace = {}
        self._book_maps = {}
        self._manifests = {None: dict(link_manifest or {})}
        self._companion_names = {}
        self.external_required = set()
        self.main_sheets = [s.title for s in workbook.worksheets]
        self.ast = {}
        self.errors = {}
        self.warnings = {}
        self._warning_ids = defaultdict(set)
        self._warning_count = 0
        self.deps = {}
        self.rev = defaultdict(set)

        def register(book, namespace=None):
            local = {}
            for sheet in book.worksheets:
                display = (
                    sheet.title if namespace is None else f"[{namespace}]{sheet.title}"
                )
                if display.casefold() in self.sheetmap:
                    raise ValueError("Duplicate workbook/worksheet display name")
                self.sheetmap[display.casefold()] = display
                local[sheet.title.casefold()] = display
                self._sheets[display] = sheet
                self._workbooks[display] = book
                self._namespace[display] = namespace
                for cell in sheet._cells.values():
                    if cell.value is not None:
                        self.cells[(display, cell.coordinate)] = cell
            self._book_maps[namespace] = local

        register(workbook)
        if main_name is not None:
            self._companion_names[workbook_basename(main_name).casefold()] = None
        for name, book in (companions or {}).items():
            base = workbook_basename(name)
            if base.casefold() in self._companion_names:
                raise ValueError("Duplicate companion workbook filename")
            self._companion_names[base.casefold()] = base
            self._manifests[base] = dict((companion_manifests or {}).get(name, {}))
            register(book, base)
        edge_count = 0
        for key, cell in self.cells.items():
            if cell.data_type != "f":
                continue
            found = set()
            errors = []
            try:
                if not isinstance(cell.value, str):
                    raise FormulaError("#UNSUPPORTED!", "Array or data-table formula")
                tree = Parser(cell.value).parse()
                self.ast[key] = tree
                # Keep known dependencies even when another reference is unresolved.
                for ref in refs(tree):
                    try:
                        refs_found = self.resolve_ref(key[0], ref, warning_origin=key)[
                            0
                        ]
                        if edge_count + len(found) + len(refs_found) > MAX_GRAPH_EDGES:
                            raise FormulaError(
                                "#LIMIT!",
                                "Workbook dependency graph exceeds 100,000 references",
                            )
                        found.update(refs_found)
                    except WarningGraphLimit:
                        raise
                    except (FormulaError, ValueError, RecursionError) as exc:
                        errors.append(exc)
                if errors:
                    err = next(
                        (
                            e
                            for e in errors
                            if isinstance(e, FormulaError) and e.code == "#EXTERNAL!"
                        ),
                        errors[0],
                    )
                    raise err
            except WarningGraphLimit:
                raise
            except (FormulaError, ValueError, RecursionError) as exc:
                self.errors[key] = (
                    exc
                    if isinstance(exc, FormulaError)
                    else FormulaError("#UNSUPPORTED!", str(exc))
                )
            finally:
                self.deps[key] = found
                edge_count += len(found)
                for d in found:
                    self.rev[d].add(key)
        # Mark every downstream result of an unresolved external dependency.
        pending = [
            key for key, error in self.errors.items() if error.code == "#EXTERNAL!"
        ]
        while pending:
            key = pending.pop()
            for dependent in self.rev.get(key, ()):
                if (
                    dependent in self.errors
                    and self.errors[dependent].code == "#EXTERNAL!"
                ):
                    continue
                self.errors[dependent] = FormulaError(
                    "#EXTERNAL!",
                    f"Depends on unresolved external reference in {key[0]}!{key[1]}",
                )
                pending.append(dependent)
        # Propagate each diagnostic along all graph edges, deduplicating by
        # original formula and canonical linked range. This is static on
        # purpose: IF/IFERROR must not hide warnings in unselected branches.
        pending_warnings = [
            (key, warning)
            for key, warnings in self.warnings.items()
            for warning in warnings
        ]
        while pending_warnings:
            key, warning = pending_warnings.pop()
            for dependent in sorted(self.rev.get(key, ())):
                if self._record_warning(dependent, warning):
                    pending_warnings.append((dependent, warning))
        self.warnings = {
            key: sorted(
                items, key=lambda item: (item["origin"], item["source"], item["code"])
            )
            for key, items in self.warnings.items()
        }
        # Temporary indexes are only needed at graph construction.
        del self._warning_ids
        del self._warning_count

    def _record_warning(self, key, warning):
        identity = (warning["origin"], warning["source"], warning["code"])
        if identity in self._warning_ids[key]:
            return False
        if self._warning_count >= MAX_WARNING_ASSIGNMENTS:
            raise WarningGraphLimit(
                "Linked-cell warning graph exceeds limit (100,000 diagnostics)"
            )
        self._warning_ids[key].add(identity)
        self.warnings.setdefault(key, []).append(warning)
        self._warning_count += 1
        return True

    def sheet_for(self, display):
        return self._sheets[display]

    def workbook_for(self, display):
        return self._workbooks[display]

    def resolve_ref(self, current, raw, visited=None, warning_origin=None):
        if "#" in raw:
            raise FormulaError("#UNSUPPORTED!", "Spilled reference")
        namespace = self._namespace[current]
        external = False
        if "!" in raw:
            sh, addr = raw.rsplit("!", 1)
            sh = sh.strip("'").replace("''", "'")
            if "[" in sh or "]" in sh:
                m = re.fullmatch(r"[^\[\]]*\[([^\[\]]+)\]([^\[\]]+)", sh)
                if not m:
                    raise FormulaError(
                        "#UNSUPPORTED!", "Unsupported external/structured reference"
                    )
                source, target_sheet = m.groups()
                if source.isdigit():
                    source = self._manifests.get(namespace, {}).get(source)
                    if not source:
                        self.external_required.add(f"[{m.group(1)}] (unknown workbook)")
                        raise FormulaError(
                            "#EXTERNAL!",
                            f"Missing or unsupported external workbook index [{m.group(1)}]",
                        )
                try:
                    base = workbook_basename(source)
                except ValueError:
                    raise FormulaError(
                        "#EXTERNAL!", "Unsupported external workbook target"
                    )
                self.external_required.add(base)
                if base.casefold() not in self._companion_names:
                    raise FormulaError("#EXTERNAL!", f"Missing linked workbook: {base}")
                namespace = self._companion_names[base.casefold()]
                sh = target_sheet
                external = True
            available = self._book_maps[namespace]
            if sh.casefold() not in available:
                if external:
                    raise FormulaError(
                        "#EXTERNAL!", f"Missing linked worksheet: [{base}]{sh}"
                    )
                raise FormulaError("#REF!", "Missing worksheet")
            sh = available[sh.casefold()]
        else:
            sh, addr = current, raw
        if "[" in addr or "]" in addr:
            raise FormulaError("#UNSUPPORTED!", "Structured reference")
        addr = addr.replace("$", "")
        if not re.fullmatch(
            r"[A-Za-z]{1,3}[1-9][0-9]*(?::[A-Za-z]{1,3}[1-9][0-9]*)?", addr
        ):
            if external:
                raise FormulaError(
                    "#UNSUPPORTED!", "Linked named reference is not supported"
                )
            try:
                book = self.workbook_for(sh)
                name = self.sheet_for(sh).defined_names.get(
                    addr
                ) or book.defined_names.get(addr)
                if not name:
                    raise ValueError()
                destinations = list(name.destinations)
                if len(destinations) != 1:
                    raise ValueError()
                sheet, target = destinations[0]
                if addr in (visited or set()):
                    raise ValueError()
                safe_sheet = "'" + sheet.replace("'", "''") + "'"
                return self.resolve_ref(
                    sh,
                    safe_sheet + "!" + target,
                    (visited or set()) | {addr},
                    warning_origin=warning_origin,
                )
            except (FormulaError, WarningGraphLimit):
                raise
            except Exception:
                raise FormulaError(
                    "#UNSUPPORTED!", "Unknown or non-cell named reference: " + raw
                )
        c1, r1, c2, r2 = range_boundaries(addr)
        r1, r2 = sorted((r1, r2))
        c1, c2 = sorted((c1, c2))
        if c2 > 16384 or r2 > 1048576 or (r2 - r1 + 1) * (c2 - c1 + 1) > MAX_RANGE:
            raise FormulaError("#LIMIT!", "Range is too large")
        keys = [
            (sh, get_column_letter(c) + str(r))
            for r in range(r1, r2 + 1)
            for c in range(c1, c2 + 1)
        ]
        # Missing external single cell is not silently treated as zero; explicit
        # blank cells in an uploaded sheet remain blanks. Ranges may contain
        # blank cells, consistent with normal Excel aggregations.
        if external and len(keys) == 1 and ":" not in addr:
            real = self.sheet_for(sh)
            if (r1, c1) not in real._cells:
                raise FormulaError(
                    "#EXTERNAL!", f"Missing linked cell: {sh}!{keys[0][1]}"
                )
        # Explicit ranges may contain ordinary blanks, including a one-cell
        # range written as B1:B1. Count missing/empty values without reading
        # anything besides the supplied in-memory workbook; formulas yielding
        # an empty string are not blank source cells.
        if external and ":" in addr and warning_origin is not None:
            empty = sum(key not in self.cells for key in keys)
            if empty:
                source_sheet = (
                    sh if self._namespace[sh] is not None else f"[{base}]{sh}"
                )
                first = f"{get_column_letter(c1)}{r1}"
                last = f"{get_column_letter(c2)}{r2}"
                warning = {
                    "code": "LINKED_EMPTY",
                    "message": f"{empty} of {len(keys)} linked cells are empty",
                    "source": f"{source_sheet}!{first}:{last}",
                    "origin": f"{warning_origin[0]}!{warning_origin[1]}",
                    "empty": empty,
                    "total": len(keys),
                }
                self._record_warning(warning_origin, warning)
        return keys, (r2 - r1 + 1, c2 - c1 + 1), ":" in addr

    def calculate(self, overrides=None):
        return Evaluation(self, overrides or {})


class Evaluation:
    def __init__(self, engine, overrides):
        self.engine = engine
        self.overrides = overrides
        self.cache = {}
        self.stack = set()
        self.steps = 0

    def cell(self, key):
        self.steps += 1
        if self.steps > MAX_EVAL_NODES:
            raise FormulaError("#LIMIT!", "Calculation complexity limit")
        if key in self.overrides:
            return self.overrides[key]
        if key in self.cache:
            v = self.cache[key]
            if isinstance(v, FormulaError):
                raise v
            return v
        if key in self.stack:
            raise FormulaError("#CYCLE!", "Circular dependency")
        if key in self.engine.errors:
            raise self.engine.errors[key]
        cell = self.engine.cells.get(key)
        if cell is None:
            return None
        if cell.data_type == "e":
            raise FormulaError(cell.value)
        if cell.data_type != "f":
            value = cell.value
            if isinstance(value, (date, datetime, time, timedelta)):
                return to_excel(value, self.engine.workbook_for(key[0]).epoch)
            return value
        self.stack.add(key)
        try:
            val = scalar(self.evaluate(self.engine.ast[key], key[0]))
            # A formula's final blank reference displays zero in Excel. Keep
            # actual blank cells as None internally for ISBLANK and aggregates.
            if val is None:
                val = 0
            if (
                isinstance(val, (float, int))
                and not isinstance(val, bool)
                and not isfinite(val)
            ):
                raise FormulaError("#NUM!")
            self.cache[key] = val
            return val
        except FormulaError as exc:
            self.cache[key] = exc
            raise
        except (
            ArithmeticError,
            ValueError,
            TypeError,
            IndexError,
            OverflowError,
            RecursionError,
        ) as exc:
            err = FormulaError("#VALUE!", str(exc))
            self.cache[key] = err
            raise err from exc
        finally:
            self.stack.remove(key)

    def evaluate(self, n, sheet):
        typ = n[0]
        if typ == "val":
            return n[1]
        if typ == "error":
            raise FormulaError(n[1])
        if typ == "ref":
            keys, shape, explicit = self.engine.resolve_ref(sheet, n[1])
            if not explicit and len(keys) == 1:
                return self.cell(keys[0])
            vals = [self.cell(k) for k in keys]
            return Range(
                [vals[i : i + shape[1]] for i in range(0, len(vals), shape[1])]
            )
        if typ == "unary":
            v = scalar(self.evaluate(n[2], sheet))
            return v if n[1] == "+" else -num(v)
        if typ == "post":
            return num(self.evaluate(n[1], sheet)) / 100
        if typ == "bin":
            op = n[1]
            a, b = self.evaluate(n[2], sheet), self.evaluate(n[3], sheet)
            if op in ("=", "<>", "<", ">", "<=", ">="):
                return compare(a, b, op)
            if op == "&":
                return bounded_concat((a, b))
            a, b = num(a), num(b)
            if op == "+":
                return a + b
            if op == "-":
                return a - b
            if op == "*":
                return a * b
            if op == "/":
                if b == 0:
                    raise FormulaError("#DIV/0!")
                return a / b
            if op == "^":
                return power_excel(a, b)
        if typ == "func":
            return self.function(n[1], n[2], sheet)
        raise FormulaError("#UNSUPPORTED!")

    def function(self, name, args, sheet):
        def ev(i):
            if i >= len(args):
                return None
            return self.evaluate(args[i], sheet)

        if name == "IF":
            if not 2 <= len(args) <= 3:
                raise FormulaError("#VALUE!", "IF expects two or three arguments")
            return ev(1) if truth(ev(0)) else (ev(2) if len(args) > 2 else False)
        if name == "IFERROR":
            try:
                return ev(0)
            except FormulaError as exc:
                if exc.code in NONMASKABLE:
                    raise
                return ev(1)
        if name == "IFNA":
            try:
                return ev(0)
            except FormulaError as exc:
                if exc.code != "#N/A":
                    raise
                return ev(1)
        if name == "IFS":
            if len(args) % 2:
                raise FormulaError("#VALUE!")
            for i in range(0, len(args), 2):
                if truth(ev(i)):
                    return ev(i + 1)
            raise FormulaError("#N/A")
        if name in (
            "SUM",
            "AVERAGE",
            "MIN",
            "MAX",
            "MEDIAN",
            "COUNT",
            "COUNTA",
            "PRODUCT",
        ):
            nums = []
            f = []
            for arg in args:
                # COUNT/COUNTA ignore/count ordinary error values in references,
                # but unresolved model dependencies must never be masked.
                if arg[0] == "ref" and name in ("COUNT", "COUNTA"):
                    keys, _, _ = self.engine.resolve_ref(sheet, arg[1])
                    vals = []
                    for key in keys:
                        try:
                            vals.append(self.cell(key))
                        except FormulaError as exc:
                            if exc.code in NONMASKABLE:
                                raise
                            if name == "COUNTA":
                                vals.append(exc)
                else:
                    try:
                        value = self.evaluate(arg, sheet)
                        vals = flatten([value])
                    except FormulaError as exc:
                        if exc.code in NONMASKABLE:
                            raise
                        if name == "COUNT":
                            vals = []
                        elif name == "COUNTA":
                            vals = [exc]
                        else:
                            raise
                f.extend(vals)
                for v in vals:
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        nums.append(v)
                    elif arg[0] != "ref" and not isinstance(v, FormulaError):
                        if isinstance(v, bool):
                            nums.append(int(v))
                        elif isinstance(v, str):
                            try:
                                x = float(v)
                                if not isfinite(x):
                                    raise ValueError()
                                nums.append(x)
                            except ValueError:
                                if name not in ("COUNT", "COUNTA"):
                                    raise FormulaError(
                                        "#VALUE!", "Expected a numeric argument"
                                    )
            if name == "SUM":
                return sum(nums)
            if name == "COUNT":
                return len(nums)
            if name == "COUNTA":
                return sum(x is not None for x in f)
            if name == "AVERAGE":
                if not nums:
                    raise FormulaError("#DIV/0!")
                return sum(nums) / len(nums)
            if name == "MIN":
                return min(nums, default=0)
            if name == "MAX":
                return max(nums, default=0)
            if name == "MEDIAN":
                if not nums:
                    raise FormulaError("#NUM!")
                return median(nums)
            result = 1
            for x in nums:
                result *= x
            return result if nums else 0
        if name in ("CONCAT", "CONCATENATE"):
            # Evaluate arguments lazily and emit each range's values in
            # row-major order, stopping before any oversized string is made.
            def values():
                for arg in args:
                    value = self.evaluate(arg, sheet)
                    if isinstance(value, Range):
                        for row in value.rows:
                            yield from row
                    else:
                        yield value

            return bounded_concat(values())
        a = [self.evaluate(x, sheet) for x in args]
        f = flatten(a)
        if name == "SUMPRODUCT":
            ranges = [as_range(x) for x in a]
            shapes = {(len(r.rows), len(r.rows[0]) if r.rows else 0) for r in ranges}
            if not ranges or len(shapes) != 1:
                raise FormulaError(
                    "#VALUE!", "SUMPRODUCT arrays must have matching dimensions"
                )
            arrays = [r.flat() for r in ranges]
            total = 0
            for row in zip(*arrays):
                product = 1
                for v in row:
                    product *= (
                        v
                        if isinstance(v, (int, float)) and not isinstance(v, bool)
                        else 0
                    )
                total += product
            return total
        if name in ("AND", "OR"):
            return (all if name == "AND" else any)(truth(x) for x in f)
        if name == "NOT":
            return not truth(a[0])
        if name == "ABS":
            return abs(num(a[0]))
        if name == "ROUND":
            return round_excel(a[0], a[1])
        if name in ("ROUNDUP", "ROUNDDOWN"):
            return round_excel(
                a[0], a[1], ROUND_UP if name == "ROUNDUP" else ROUND_DOWN
            )
        if name == "INT":
            return round_excel(a[0], 0, ROUND_FLOOR)
        if name == "TRUNC":
            return round_excel(a[0], a[1] if len(a) > 1 else 0, ROUND_DOWN)
        if name == "MOD":
            x, y = num(a[0]), num(a[1])
            if y == 0:
                raise FormulaError("#DIV/0!")
            return x % y
        if name == "SQRT":
            if num(a[0]) < 0:
                raise FormulaError("#NUM!")
            return sqrt(num(a[0]))
        if name == "POWER":
            return power_excel(a[0], a[1])
        if name == "LEN":
            return len(fmt(a[0]))
        if name == "LOWER":
            return fmt(a[0]).lower()
        if name == "UPPER":
            return fmt(a[0]).upper()
        if name == "TRIM":
            return " ".join(fmt(a[0]).split())
        if name in ("LEFT", "RIGHT"):
            s, k = fmt(a[0]), int(num(a[1])) if len(a) > 1 else 1
            if k < 0:
                raise FormulaError("#VALUE!")
            return s[:k] if name == "LEFT" else (s[-k:] if k else "")
        if name == "MID":
            s, start, k = fmt(a[0]), int(num(a[1])), int(num(a[2]))
            if start < 1 or k < 0:
                raise FormulaError("#VALUE!")
            return s[start - 1 : start - 1 + k]
        if name in ("ISNUMBER", "ISTEXT", "ISBLANK"):
            v = scalar(a[0])
            return (
                (isinstance(v, (int, float)) and not isinstance(v, bool))
                if name == "ISNUMBER"
                else isinstance(v, str) if name == "ISTEXT" else v is None
            )
        if name in (
            "SUMIF",
            "COUNTIF",
            "AVERAGEIF",
            "SUMIFS",
            "COUNTIFS",
            "AVERAGEIFS",
        ):
            multi = name.endswith("IFS")
            prefix = name.removesuffix("IFS").removesuffix("IF")
            if multi:
                if prefix == "COUNT":
                    check = a
                    value_range = as_range(a[0])
                else:
                    value_range = as_range(a[0])
                    check = a[1:]
            else:
                check = a[:2]
                value_range = as_range(
                    a[2] if len(a) > 2 and prefix != "COUNT" else a[0]
                )
            vals = value_range.flat()
            if not check or len(check) % 2:
                raise FormulaError("#VALUE!")

            def shape(r):
                return (len(r.rows), len(r.rows[0]) if r.rows else 0)

            criteria_ranges = [
                (as_range(check[i]), check[i + 1]) for i in range(0, len(check), 2)
            ]
            if any(shape(r) != shape(value_range) for r, c in criteria_ranges):
                raise FormulaError(
                    "#VALUE!" if multi or prefix == "COUNT" else "#UNSUPPORTED!",
                    "Criteria and result ranges must match dimensions; implicit SUMIF range expansion is not supported",
                )
            ranges = [(r.flat(), c) for r, c in criteria_ranges]
            chosen = [
                v
                for i, v in enumerate(vals)
                if all(criteria_match(r[i], c) for r, c in ranges)
            ]
            if prefix == "COUNT":
                return len(chosen)
            nv = [
                v
                for v in chosen
                if isinstance(v, (int, float)) and not isinstance(v, bool)
            ]
            if prefix == "AVERAGE":
                if not nv:
                    raise FormulaError("#DIV/0!")
                return sum(nv) / len(nv)
            return sum(nv)
        if name == "INDEX":
            arr = as_range(a[0]).rows
            row = int(num(a[1]))
            col = int(num(a[2])) if len(a) > 2 else 1
            if row < 1 or col < 1 or row > len(arr) or col > len(arr[0]):
                raise FormulaError("#REF!")
            return arr[row - 1][col - 1]
        if name == "MATCH":
            if len(a) < 3 or num(a[2]) != 0:
                raise FormulaError("#UNSUPPORTED!", "MATCH supports exact match (0)")
            if isinstance(scalar(a[0]), str) and any(c in scalar(a[0]) for c in "*?~"):
                raise FormulaError(
                    "#UNSUPPORTED!", "MATCH wildcard patterns are not supported"
                )
            ar = as_range(a[1])
            if len(ar.rows) > 1 and len(ar.rows[0]) > 1:
                raise FormulaError("#VALUE!", "MATCH requires a row or column vector")
            for i, v in enumerate(ar.flat(), 1):
                if compare(v, a[0], "="):
                    return i
            raise FormulaError("#N/A")
        if name in ("VLOOKUP", "HLOOKUP"):
            if len(a) < 4 or truth(a[3]):
                raise FormulaError(
                    "#UNSUPPORTED!", "Lookup requires explicit exact-match FALSE"
                )
            if isinstance(scalar(a[0]), str) and any(c in scalar(a[0]) for c in "*?~"):
                raise FormulaError(
                    "#UNSUPPORTED!", "Lookup wildcard patterns are not supported"
                )
            rows = as_range(a[1]).rows
            if name == "HLOOKUP":
                rows = [list(r) for r in zip(*rows)]
            ix = int(num(a[2]))
            if ix < 1 or ix > len(rows[0]):
                raise FormulaError("#REF!")
            for row in rows:
                if compare(row[0], a[0], "="):
                    return row[ix - 1]
            raise FormulaError("#N/A")
        if name == "XLOOKUP":
            if len(a) > 4 and num(a[4]) != 0:
                raise FormulaError("#UNSUPPORTED!", "XLOOKUP exact match only")
            if len(a) > 5 and num(a[5]) != 1:
                raise FormulaError("#UNSUPPORTED!", "XLOOKUP first-to-last only")
            xr, yr = as_range(a[1]), as_range(a[2])
            xshape, yshape = (len(xr.rows), len(xr.rows[0])), (
                len(yr.rows),
                len(yr.rows[0]),
            )
            if xshape != yshape or (xshape[0] > 1 and xshape[1] > 1):
                raise FormulaError(
                    "#UNSUPPORTED!",
                    "XLOOKUP requires equal-shape single row or column vectors",
                )
            xs, ys = xr.flat(), yr.flat()
            for x, y in zip(xs, ys):
                if compare(x, a[0], "="):
                    return y
            if len(a) > 3:
                return scalar(a[3])
            raise FormulaError("#N/A")
        if name == "PMT":
            rate, n, pv = num(a[0]), num(a[1]), num(a[2])
            fv = num(a[3]) if len(a) > 3 else 0
            t = num(a[4]) if len(a) > 4 else 0
            if n == 0:
                raise FormulaError("#NUM!", "PMT requires nonzero periods")
            if rate == 0:
                return -(pv + fv) / n
            v = power_excel(1 + rate, n)
            return -rate * (pv * v + fv) / ((1 + rate * t) * (v - 1))
        if name == "NPV":
            rate = num(a[0])
            cash = [
                x
                for x in flatten(a[1:])
                if isinstance(x, (int, float)) and not isinstance(x, bool)
            ]
            return sum(x / power_excel(1 + rate, i) for i, x in enumerate(cash, 1))
        raise FormulaError("#UNSUPPORTED!", "Function not implemented: " + name)
