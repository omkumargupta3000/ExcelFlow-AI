"""Reproducible, synthetic workbooks with explicit, semantic cell-role labels.

A role is assigned by each example's authoring template, not by feature extraction,
formula text, classifier predictions, or inspection of any held-out workbook.
No real business/employer data is used.
"""

from collections import Counter
from random import Random
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Protection
from openpyxl.utils import get_column_letter

FAMILIES = [
    (
        "Delivery",
        "Route distance",
        "Vehicle mileage",
        "Diesel rate",
        "Insurance",
        "Fuel consumption cost",
        "Operating estimate",
        "Cost per distance",
    ),
    (
        "Wholesale",
        "Quantity",
        "Selling price",
        "Procurement cost",
        "Overhead",
        "Gross revenue",
        "Net profit",
        "Unit margin",
    ),
    (
        "Manufacturing",
        "Units to produce",
        "Material price",
        "Hours per unit",
        "Statutory burden",
        "Direct material",
        "Total production cost",
        "Unit cost",
    ),
    (
        "Energy",
        "Usage kWh",
        "Unit tariff",
        "Operating hours",
        "Grid charge",
        "Energy cost",
        "Total bill",
        "Cost per hour",
    ),
    (
        "Student event",
        "Ticket quantity",
        "Ticket price",
        "Cost per guest",
        "Venue fee",
        "Gross receipts",
        "Event profit",
        "Profit per ticket",
    ),
    (
        "Logistics",
        "Parcels",
        "Price per parcel",
        "Cost per parcel",
        "Depot rent",
        "Parcel revenue",
        "Total contribution",
        "Margin per parcel",
    ),
    (
        "Business finance",
        "Monthly volume",
        "Service rate",
        "Variable cost",
        "Platform fee",
        "Gross receipts",
        "Net earnings",
        "Earnings per unit",
    ),
    (
        "Construction",
        "Material units",
        "Unit price",
        "Labour amount",
        "Permit fee",
        "Material expense",
        "Project estimate",
        "Cost per unit",
    ),
    (
        "Subscription",
        "Customers",
        "Monthly price",
        "Service cost",
        "Platform charge",
        "Monthly revenue",
        "Net contribution",
        "Contribution per customer",
    ),
    (
        "Facilities",
        "Floor area",
        "Unit cleaning rate",
        "Staff cost",
        "Equipment lease",
        "Cleaning budget",
        "Final monthly estimate",
        "Cost per area",
    ),
    (
        "Education",
        "Enrolment",
        "Course fee",
        "Printed material",
        "Admin fee",
        "Tuition revenue",
        "Final surplus",
        "Surplus per learner",
    ),
    (
        "Agriculture",
        "Cultivated area",
        "Input unit price",
        "Labour hours",
        "Land charge",
        "Input expenditure",
        "Total estimate",
        "Estimate per area",
    ),
]
TRAIN_FAMILIES = tuple(range(9))
HOLDOUT_FAMILIES = tuple(range(9, 12))
TRAIN_LAYOUTS = ("vertical", "horizontal", "line_items", "multi_sheet", "cards")
UNSEEN_LAYOUTS = ("period_matrix", "summary_first")


class Builder:
    """Author explicit role labels and variable, imperfect spreadsheet formatting."""

    def __init__(self, family, seed):
        self.rng = Random(seed)
        self.wb = Workbook()
        self.labels = {}
        self.family = FAMILIES[family]
        self.theme = self.rng.choice(("plain", "colour", "mixed", "protected"))
        self.wb.active.title = self.rng.choice(("Plan", "Model", "Estimate", "Working"))
        self.sheet = self.wb.active

    def c(self, ws, r, c, value, role):
        x = ws.cell(r, c, value)
        k = (ws.title, x.coordinate)
        if k in self.labels:
            raise ValueError("Template attempted to overwrite " + str(k))
        self.labels[k] = role
        rng = self.rng
        bold = {
            "label": 0.35,
            "output": 0.67,
            "intermediate": 0.12,
            "input": 0.13,
            "constant": 0.2,
        }[role]
        fill = {
            "label": 0.25,
            "output": 0.5,
            "intermediate": 0.18,
            "input": 0.76,
            "constant": 0.24,
        }[role]
        unlock = {
            "label": 0.02,
            "output": 0.04,
            "intermediate": 0.06,
            "input": 0.72,
            "constant": 0.12,
        }[role]
        if self.theme == "plain":
            bold *= 0.6
            fill *= 0.15
            unlock *= 0.4
        elif self.theme == "colour":
            fill = min(0.95, fill + 0.15)
        elif self.theme == "protected":
            unlock = min(0.9, unlock * 1.15)
        if rng.random() < bold:
            x.font = Font(bold=True)
        if rng.random() < fill:
            x.fill = PatternFill(
                "solid", fgColor=rng.choice(["DCEEE0", "FFE3AE", "E2E8F1", "F0E8DA"])
            )
        if rng.random() < unlock:
            x.protection = Protection(locked=False)
        if role != "label" and rng.random() < 0.33:
            x.number_format = rng.choice(["#,##0.00", "0.0", "0.00%", "$#,##0.00"])
        return x.coordinate

    def label(self, ws, r, c, name):
        return self.c(ws, r, c, name, "label")

    def param(self, ws, r, c, label, value, role, orientation="left", gap=1):
        """Label cues are sometimes ambiguous or generic, even for true constants."""
        if self.rng.random() < 0.13:
            label = self.rng.choice(
                ("Value", "Data", "Entry", "Figure", "Factor", "Basis")
            )
        rr, cc = (r, c - gap) if orientation == "left" else (r - gap, c)
        self.label(ws, rr, cc, label)
        return self.c(ws, r, c, value, role)

    def val(self):
        return round(self.rng.uniform(3, 500), 2)

    def finish(self):
        return self.wb, self.labels


def ref(sheet, coord):
    return "'" + sheet.title + "'!" + coord


def vertical(b):
    s = b.sheet
    rng = b.rng
    title, *n = b.family
    r = rng.randint(3, 7)
    c = rng.randint(2, 5)
    gap = rng.choice([1, 1, 2])
    c = max(c, gap + 1)
    b.label(s, r - 2, c - gap, title + " worksheet")
    a = [
        b.param(s, r + i, c, n[i], b.val(), "input" if i < 3 else "constant", gap=gap)
        for i in range(4)
    ]
    x = b.param(s, r + 5, c, n[4], f"={a[0]}*{a[1]}", "intermediate", gap=gap)
    y = b.param(
        s, r + 6, c, n[5], f"={x}+IF({a[2]}>0,{a[2]},0)+{a[3]}", "intermediate", gap=gap
    )
    z = b.param(s, r + 7, c, n[6], f"=ROUND({y}/{a[0]},2)", "output", gap=gap)
    if rng.random() < 0.6:
        b.param(s, r + 9, c, "Adjusted result", f"={y}*1.05", "output", gap=gap)
    b.param(s, r + 10, c, "Audit flag", True, "input", gap=gap)
    b.param(s, r + 11, c, "Reference status", "Standard", "constant", gap=gap)
    if rng.random() < 0.55:
        t = b.wb.create_sheet("Summary")
        b.param(t, 2, 2, "Final amount", f"={ref(s,z)}", "output")


def horizontal(b):
    s = b.sheet
    r = b.rng.randint(3, 6)
    c = b.rng.randint(2, 5)
    title, *n = b.family
    b.label(s, r - 2, c, title + " forecast")
    a = [
        b.param(s, r, c + i, n[i], b.val(), "input" if i < 3 else "constant", "above")
        for i in range(4)
    ]
    x = b.param(s, r + 4, c, n[4], f"={a[0]}*{a[1]}", "intermediate", "above")
    y = b.param(s, r + 4, c + 1, n[5], f"={x}-{a[2]}-{a[3]}", "output", "above")
    b.param(s, r + 4, c + 2, n[6], f"={y}/{a[0]}", "output", "above")
    if b.rng.random() < 0.7:
        t = b.param(
            s,
            r + 2,
            c + 4,
            "Scenario choice",
            b.rng.choice(["Base", "High", "Low"]),
            "input",
            "above",
        )
        b.param(
            s,
            r + 4,
            c + 4,
            "Sensitivity",
            f'=IF({t}="High",{y}*1.1,{y})',
            "output",
            "above",
        )
    b.param(s, r + 2, c + 2, "Period basis", 12, "constant", "above")


def line_items(b):
    s = b.sheet
    rng = b.rng
    title, *n = b.family
    r = rng.randint(3, 6)
    c = rng.randint(1, 3)
    m = rng.randint(3, 7)
    b.label(s, r - 2, c, title + " – schedule")
    for i, h in enumerate(
        ("Description", n[0], n[1], "Policy factor", "Extended amount", "After factor")
    ):
        b.label(s, r - 1, c + i, h)
    gross = []
    totals = []
    for i in range(m):
        rr = r + i
        b.label(s, rr, c, f"Line {i+1}")
        a = b.c(s, rr, c + 1, b.val(), "input")
        p = b.c(s, rr, c + 2, b.val(), "input")
        k = b.c(s, rr, c + 3, rng.choice([0.95, 1, 1.05, 1.1]), "constant")
        x = b.c(s, rr, c + 4, f"={a}*{p}", "intermediate")
        gross.append(x)
        z = b.c(s, rr, c + 5, f"={x}*{k}", "intermediate")
        totals.append(z)
    b.label(s, r + m + 1, c, "Summary")
    x = b.c(s, r + m + 1, c + 4, f"=SUM({gross[0]}:{gross[-1]})", "output")
    z = b.c(s, r + m + 1, c + 5, f"=SUM({totals[0]}:{totals[-1]})", "output")
    b.param(s, r + m + 3, c + 1, "Variance", f"={z}-{x}", "output")
    b.param(s, r + m + 4, c + 1, "Approval", True, "input")


def multi_sheet(b):
    s = b.sheet
    s.title = "Inputs"
    p = b.wb.create_sheet("Policy")
    k = b.wb.create_sheet("Working")
    o = b.wb.create_sheet("Dashboard")
    title, *n = b.family
    r = b.rng.randint(3, 6)
    c = b.rng.randint(2, 4)
    b.label(s, 1, 1, title)
    a = [b.param(s, r + i, c, n[i], b.val(), "input") for i in range(3)]
    flag = b.param(
        s, r + 4, c, "Include overhead?", b.rng.choice([True, False]), "input"
    )
    coef = b.param(p, 3, 2, n[3], b.val(), "constant")
    tax = b.param(p, 4, 2, "Policy coefficient", 0.08, "constant")
    # Reference table values and codes are fixed values, not user inputs.
    for i in range(3):
        b.label(p, 7 + i, 1, "Scheme " + str(i + 1))
        b.c(p, 7 + i, 2, b.val(), "constant")
    x = b.param(k, 3, 3, n[4], f"={ref(s,a[0])}*{ref(s,a[1])}", "intermediate")
    y = b.param(
        k, 5, 3, "Loaded amount", f"={x}*(1+{ref(p,tax)})+{ref(s,a[2])}", "intermediate"
    )
    b.param(o, 3, 2, n[5], f"={ref(k,y)}+IF({ref(s,flag)},{ref(p,coef)},0)", "output")
    b.param(o, 5, 2, n[6], f"={ref(k,y)}/{ref(s,a[0])}", "output")


def cards(b):
    s = b.sheet
    title, *n = b.family
    r = b.rng.randint(3, 6)
    c = b.rng.randint(2, 4)
    b.label(s, r - 2, c, title + " calculator")
    a = b.param(s, r, c, n[0], b.val(), "input")
    p = b.param(s, r + 1, c, n[1], b.val(), "input")
    k = b.param(s, r, c + 4, n[3], b.val(), "constant")
    q = b.param(s, r + 2, c + 4, n[2], b.val(), "input")
    b.param(s, r + 4, c + 4, "Policy note", "Standard", "constant")
    gross = b.param(s, r + 6, c, n[4], f"={a}*{p}", "intermediate")
    net = b.param(s, r + 8, c + 4, n[5], f"={gross}-{k}-{q}", "output")
    b.param(s, r + 10, c, n[6], f"=ROUND({net}/{a},2)", "output")
    b.param(s, r + 11, c, "Unassigned assumption", b.val(), "input")
    b.param(
        s, r + 12, c, "Internal reference no.", b.rng.randint(1000, 5000), "constant"
    )


def period_matrix(b):
    """Unseen layout: scenario values repeated across matrix columns, row labels at left."""
    s = b.sheet
    title, *n = b.family
    r = b.rng.randint(3, 6)
    c = b.rng.randint(2, 4)
    m = b.rng.randint(3, 5)
    b.label(s, r - 2, c, title + " – monthly outlook")
    for i, h in enumerate(n):
        b.label(s, r + i, c, h)
    for i in range(m):
        cc = c + i + 1
        b.label(s, r - 1, cc, "Period " + str(i + 1))
        a = [
            b.c(
                s,
                r + j,
                cc,
                b.val() if j < 3 else 0.08,
                "input" if j < 3 else "constant",
            )
            for j in range(4)
        ]
        x = b.c(s, r + 4, cc, f"={a[0]}*{a[1]}", "intermediate")
        y = b.c(s, r + 5, cc, f"={x}-{a[2]}-{a[3]}", "output")
        b.c(s, r + 6, cc, f"={y}/{a[0]}", "output")
    last = get_column_letter(c + m)
    first = get_column_letter(c + 1)
    b.label(s, r - 1, c + m + 1, "All periods")
    for j in (4, 5):
        b.c(s, r + j, c + m + 1, f"=SUM({first}{r+j}:{last}{r+j})", "output")


def summary_first(b):
    """Unseen layout: output report above inputs; formulas depend on cells below."""
    s = b.sheet
    title, *n = b.family
    r = b.rng.randint(3, 6)
    c = b.rng.randint(2, 4)
    b.label(s, r - 2, c - 1, title + " report")
    # Inputs deliberately appear below output cards; some labels separated by blank row.
    x = b.param(s, r + 8, c, n[0], b.val(), "input")
    p = b.param(s, r + 10, c, n[1], b.val(), "input")
    q = b.param(s, r + 8, c + 4, n[2], b.val(), "input", "above", gap=2)
    k = b.param(s, r + 10, c + 4, n[3], b.val(), "constant", "above")
    w = b.param(s, r + 14, c + 2, n[4], f"={x}*{p}", "intermediate")
    z = b.param(s, r, c, n[5], f"={w}-{q}-{k}", "output")
    b.param(s, r, c + 4, n[6], f"={z}/{x}", "output")
    b.param(s, r + 3, c + 3, "Reference ratio", 0.03, "constant")
    b.param(s, r + 4, c + 3, "Option", True, "input")


GENERATORS = {
    x.__name__: x
    for x in (
        vertical,
        horizontal,
        line_items,
        multi_sheet,
        cards,
        period_matrix,
        summary_first,
    )
}


def make_workbook(family, seed, layout="vertical"):
    b = Builder(family, seed)
    GENERATORS[layout](b)
    return b.finish()


def split_examples():
    """Train/test split by entire business families and separate unseen layouts.

    Training uses only families 0–8 and layouts A–E. Known-layout holdout uses
    different families in these same layout types; challenge holdout additionally
    uses two unseen layout types. All seeds/workbooks are distinct.
    Returns a training corpus, a known-layout holdout, and an unseen-layout holdout.
    """
    train = [
        (make_workbook(f, 10000 + f * 1000 + j * 100 + i, l), f, l)
        for f in TRAIN_FAMILIES
        for j, l in enumerate(TRAIN_LAYOUTS)
        for i in range(6)
    ]
    known = [
        (make_workbook(f, 40000 + f * 1000 + j * 100 + i, l), f, l)
        for f in HOLDOUT_FAMILIES
        for j, l in enumerate(TRAIN_LAYOUTS)
        for i in range(4)
    ]
    unseen = [
        (make_workbook(f, 80000 + f * 1000 + j * 100 + i, l), f, l)
        for f in HOLDOUT_FAMILIES
        for j, l in enumerate(UNSEEN_LAYOUTS)
        for i in range(6)
    ]
    return train, known, unseen
