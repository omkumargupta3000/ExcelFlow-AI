"""Twenty distinct, hand-authored workbook fixtures and independent numerical oracles.

No fixture imports source formulas or private business worksheets. Expected results
are manually specified or computed independently from business rules in Python.
"""

from io import BytesIO
from openpyxl import Workbook
from openpyxl.workbook.defined_name import DefinedName


def build_cases():
    cases = []

    def new(name, rows, sheet="Plan"):
        w = Workbook()
        s = w.active
        s.title = sheet
        for i, (label, value) in enumerate(rows, 1):
            s.cell(i, 1, label)
            s.cell(i, 2, value)
        return w, s

    def add(name, w, base, changed, expected):
        cases.append((name, w, base, changed, expected))

    w, s = new(
        "transport",
        [
            ("Distance", 1000),
            ("Mileage", 5),
            ("Diesel price", 90),
            ("Driver wages", 18000),
            ("Other cost", 3200),
            ("Fuel cost", "=B1/B2*B3"),
            ("Contribution", "=IF(B4<21000,B4*3.25%,0)"),
            ("Total", "=SUM(B4:B7)"),
            ("Cost per km", "=ROUND(B8/B1,2)"),
        ],
    )
    add(
        "transport_cost",
        w,
        {"B6": 18000, "B7": 585, "B8": 39785, "B9": 39.79},
        {"B3": 100, "B4": 22000},
        {"B6": 20000, "B7": 0, "B8": 45200, "B9": 45.2},
    )
    w, s = new(
        "retail",
        [
            ("Quantity", 100),
            ("Price", 150),
            ("Unit cost", 100),
            ("Fixed overhead", 1200),
            ("Revenue", "=B1*B2"),
            ("Costs", "=B1*B3+B4"),
            ("Net", "=B5-B6"),
            ("Margin", "=B7/B5"),
        ],
    )
    add(
        "retail_margin",
        w,
        {"B5": 15000, "B6": 11200, "B7": 3800, "B8": 3800 / 15000},
        {"B1": 120},
        {"B5": 18000, "B6": 13200, "B7": 4800, "B8": 4800 / 18000},
    )
    w = Workbook()
    s = w.active
    s.title = "Plan"
    for row, values in enumerate(
        [("Item", "Qty", "Rate"), ("A", 2, 120), ("B", 4, 50), ("C", 3, 10)], 1
    ):
        for col, val in enumerate(values, 1):
            s.cell(row, col, val)
    s["A5"] = "Amount"
    s["B5"] = "=SUMPRODUCT(B2:B4,C2:C4)"
    s["B6"] = "=ROUND(B5*0.9,2)"
    add(
        "invoice_sumproduct",
        w,
        {"B5": 470, "B6": 423},
        {"B2": 5},
        {"B5": 830, "B6": 747},
    )
    w, s = new(
        "payroll",
        [
            ("Base pay", 18000),
            ("Hours", 12),
            ("Overtime rate", 200),
            ("Gross", "=B1+B2*B3"),
            ("Bonus", "=IF(B1<21000,B1*8.33%,0)"),
            ("Contribution", "=MIN(B4,15000)*12%"),
            ("Net", "=ROUND(B4+B5-B6,2)"),
        ],
    )
    add(
        "payroll",
        w,
        {"B4": 20400, "B5": 1499.4, "B6": 1800, "B7": 20099.4},
        {"B1": 22000, "B2": 20},
        {"B4": 26000, "B5": 0, "B6": 1800, "B7": 24200},
    )
    payment = lambda p, r, n: p * r / (1 - (1 + r) ** (-n)) if r else p / n
    w, s = new(
        "loan",
        [
            ("Principal", 1000000),
            ("Interest annual", 0.09),
            ("Months", 60),
            ("Monthly payment", "=-PMT(B2/12,B3,B1)"),
            ("Interest", "=B4*B3-B1"),
        ],
    )
    p = payment(1000000, 0.09 / 12, 60)
    q = payment(1000000, 0.10 / 12, 48)
    add(
        "loan_pmt",
        w,
        {"B4": p, "B5": p * 60 - 1000000},
        {"B2": 0.10, "B3": 48},
        {"B4": q, "B5": q * 48 - 1000000},
    )
    w, s = new(
        "utility",
        [
            ("Consumption", 180),
            ("First tier", 100),
            ("Base rate", 4),
            ("Extra rate", 6),
            ("Base bill", "=MIN(B1,B2)*B3"),
            ("Extra bill", "=MAX(0,B1-B2)*B4"),
            ("Total", "=SUM(B5:B6)"),
        ],
    )
    add(
        "utility_tiers",
        w,
        {"B5": 400, "B6": 480, "B7": 880},
        {"B1": 75},
        {"B5": 300, "B6": 0, "B7": 300},
    )
    w, s = new(
        "multisheet",
        [
            ("Units", 40),
            ("Grade", "Steel"),
            ("Raw cost", "=VLOOKUP(B2,'Rate Table'!A2:B4,2,FALSE)*B1"),
            ("Final cost", "=B3+'Rate Table'!$D$2"),
        ],
    )
    t = w.create_sheet("Rate Table")
    for i, (k, v) in enumerate([("Aluminium", 12), ("Steel", 7), ("Copper", 20)], 2):
        t.cell(i, 1, k)
        t.cell(i, 2, v)
    t["D2"] = 80
    add(
        "multisheet_exact_lookup",
        w,
        {"B3": 280, "B4": 360},
        {"B2": "Copper", "B1": 12},
        {"B3": 240, "B4": 320},
    )
    w, s = new(
        "cross_refs",
        [
            ("Units", 50),
            ("Material", "='Cost data'!$B$2*B1"),
            ("Overhead", "='Cost data'!$B$3"),
            ("Total", "=SUM(B2:B3)"),
        ],
    )
    t = w.create_sheet("Cost data")
    t["B2"] = 14
    t["B3"] = 500
    add(
        "cross_sheet_absolute",
        w,
        {"B2": 700, "B3": 500, "B4": 1200},
        {"Cost data!B2": 18, "B1": 30},
        {"B2": 540, "B3": 500, "B4": 1040},
    )
    w, s = new(
        "index_match",
        [
            ("Product", "C"),
            ("Rate", "=INDEX(D2:D4,MATCH(B1,C2:C4,0))"),
            ("Order quantity", 15),
            ("Total", "=B2*B3"),
        ],
    )
    for i, (k, v) in enumerate([("A", 8), ("B", 11), ("C", 18)], 2):
        s.cell(i, 3, k)
        s.cell(i, 4, v)
    add("index_match", w, {"B2": 18, "B4": 270}, {"B1": "B"}, {"B2": 11, "B4": 165})
    w = Workbook()
    s = w.active
    s.title = "Plan"
    s["F1"] = 100
    for row, vals in enumerate(
        [
            ("Region", "Amount", "Approved"),
            ("East", 100, "Yes"),
            ("West", 120, "Yes"),
            ("East", 150, "No"),
            ("East", 200, "Yes"),
        ],
        1,
    ):
        for col, v in enumerate(vals, 1):
            s.cell(row, col, v)
    s["F2"] = '=SUMIFS(B2:B5,A2:A5,"East",C2:C5,"Yes")'
    s["F3"] = '=COUNTIFS(A2:A5,"East",B2:B5,">="&F1)'
    s["F4"] = '=AVERAGEIF(A2:A5,"East",B2:B5)'
    add(
        "conditional_aggregates",
        w,
        {"F2": 300, "F3": 3, "F4": 150},
        {"F1": 180, "B2": 300},
        {"F2": 500, "F3": 2, "F4": 650 / 3},
    )
    w, s = new(
        "safe_division",
        [
            ("Numerator", 42),
            ("Denominator", 0),
            ("Ratio", "=IFERROR(B1/B2,0)"),
            ("Result", '=IF(B2=0,"Missing divisor",B3)'),
        ],
    )
    add("iferror", w, {"B3": 0, "B4": "Missing divisor"}, {"B2": 6}, {"B3": 7, "B4": 7})
    w, s = new(
        "npv",
        [
            ("Discount rate", 0.1),
            ("Initial cash flow", -1000),
            ("Cash 1", 330),
            ("Cash 2", 440),
            ("Cash 3", 550),
            ("Net present value", "=NPV(B1,B3:B5)+B2"),
        ],
    )
    fn = lambda r, c: -1000 + sum(x / (1 + r) ** i for i, x in enumerate(c, 1))
    add(
        "discounted_cashflows",
        w,
        {"B6": fn(0.1, [330, 440, 550])},
        {"B1": 0.2, "B5": 600},
        {"B6": fn(0.2, [330, 440, 600])},
    )
    w, s = new(
        "mathematics",
        [
            ("Scale", 8),
            ("Factor", 3),
            ("Discount", 0.15),
            ("Exponent and percentage", "=(B1^2+B2)*B3"),
            ("Root", "=SQRT(B1^2)"),
            ("Conditional", "=IF(AND(B1>0,B2>2),ROUNDUP(B4,0),0)"),
        ],
    )
    add(
        "nested_boolean_math",
        w,
        {"B4": 10.05, "B5": 8, "B6": 11},
        {"B1": 5, "B2": 2},
        {"B4": 4.05, "B5": 5, "B6": 0},
    )
    w, s = new(
        "text_choice",
        [
            ("Pricing type", "Standard"),
            ("Base charge", 250),
            ("Quantity", 8),
            ("Charge", '=IF(B1="Premium",B2*1.2,B2)*B3'),
            ("Label", '=UPPER(B1)&" plan"'),
        ],
    )
    add(
        "text_input_and_concat",
        w,
        {"B4": 2000, "B5": "STANDARD plan"},
        {"B1": "Premium", "B3": 5},
        {"B4": 1500, "B5": "PREMIUM plan"},
    )
    w, s = new(
        "stats",
        [
            ("Monday", 4),
            ("Tuesday", 9),
            ("Wednesday", 6),
            ("Thursday", 10),
            ("Average", "=AVERAGE(B1:B4)"),
            ("Median", "=MEDIAN(B1:B4)"),
            ("Spread", "=MAX(B1:B4)-MIN(B1:B4)"),
            ("Number", "=COUNT(B1:B4)"),
        ],
    )
    add(
        "statistics",
        w,
        {"B5": 7.25, "B6": 7.5, "B7": 6, "B8": 4},
        {"B1": 12},
        {"B5": 9.25, "B6": 9.5, "B7": 6, "B8": 4},
    )
    w, s = new(
        "rounding",
        [
            ("Adjustment", -2.5),
            ("Nearest", "=ROUND(B1,0)"),
            ("Away from zero", "=ROUNDUP(B1,0)"),
            ("Toward zero", "=ROUNDDOWN(B1,0)"),
            ("Floor", "=INT(B1)"),
        ],
    )
    add(
        "negative_rounding",
        w,
        {"B2": -3, "B3": -3, "B4": -2, "B5": -3},
        {"B1": -2.1},
        {"B2": -2, "B3": -3, "B4": -2, "B5": -3},
    )
    w, s = new(
        "named_ranges", [("Quantity", 18), ("Rate", 12), ("Total", "=Qty*UnitRate")]
    )
    w.defined_names.add(DefinedName("Qty", attr_text="'Plan'!$B$1"))
    w.defined_names.add(DefinedName("UnitRate", attr_text="'Plan'!$B$2"))
    add("named_cell_references", w, {"B3": 216}, {"B1": 22}, {"B3": 264})
    w, s = new(
        "xlookup",
        [
            ("Selected code", "Y"),
            ("Found cost", "=_xlfn.XLOOKUP(B1,D2:D4,E2:E4,0)"),
            ("Quantity", 4),
            ("Total", "=B2*B3"),
        ],
    )
    for i, (x, y) in enumerate([("X", 400), ("Y", 300), ("Z", 700)], 2):
        s.cell(i, 4, x)
        s.cell(i, 5, y)
    add(
        "xlookup_exact",
        w,
        {"B2": 300, "B4": 1200},
        {"B1": "Z", "B3": 6},
        {"B2": 700, "B4": 4200},
    )
    w, s = new(
        "reference_text",
        [
            ("Plan text", "Example plan"),
            ("Text reference", "=+B1"),
            ("Text length", "=LEN(B2)"),
            ("Short label", "=LEFT(B2,7)"),
        ],
    )
    add(
        "unary_plus_text",
        w,
        {"B2": "Example plan", "B3": 12, "B4": "Example"},
        {"B1": "Transport route"},
        {"B2": "Transport route", "B3": 15, "B4": "Transpo"},
    )
    w, s = new(
        "threshold",
        [
            ("Annual output", 1200),
            ("Threshold", 1000),
            ("Discount", "=IFS(B1>=1500,0.20,B1>=B2,0.10,TRUE,0)"),
            ("Bill", "=B1*(1-B3)"),
            ("Remainder", "=MOD(B1,100)"),
        ],
    )
    add(
        "ifs_threshold",
        w,
        {"B3": 0.10, "B4": 1080, "B5": 0},
        {"B1": 1550},
        {"B3": 0.20, "B4": 1240, "B5": 50},
    )
    return cases


def bytes_of(workbook):
    b = BytesIO()
    workbook.save(b)
    return b.getvalue()
