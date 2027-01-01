"""Original hand-authored synthetic workbook samples. No private or employer data."""

from io import BytesIO
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Protection
from openpyxl.workbook.external_link.external import (
    ExternalLink,
    ExternalBook,
    ExternalSheetNames,
)
from openpyxl.packaging.relationship import Relationship


def sample(kind="transport"):
    w = Workbook()
    s = w.active
    s.title = "Scenario"
    s["A1"] = "TRANSPORT COST STUDY" if kind == "transport" else "Business calculator"
    if kind == "transport":
        rows = [
            ("Distance (km)", 1000),
            ("Mileage (km/L)", 5),
            ("Diesel price (₹/L)", 90),
            ("Driver wage (₹)", 18000),
            ("Fixed statutory threshold", 21000),
            ("Insurance allowance (₹)", 3200),
            ("Fuel cost (₹)", "=B3/B4*B5"),
            ("ESI contribution (₹)", "=IF(B6<B7,B6*3.25%,0)"),
            ("Total operating cost (₹)", "=SUM(B6,B8:B10)"),
            ("Cost per km (₹/km)", "=ROUND(B11/B3,2)"),
        ]
    elif kind == "loan":
        rows = [
            ("Loan principal", 1000000),
            ("Annual interest rate", 0.09),
            ("Repayment months", 60),
            ("Monthly payment", "=-PMT(B4/12,B5,B3)"),
            ("Total interest", "=B6*B5-B3"),
        ]
    else:
        rows = [
            ("Unit price", 150),
            ("Quantity sold", 250),
            ("Cost per unit", 90),
            ("Fixed expenses", 5000),
            ("Total revenue", "=B3*B4"),
            ("Total cost", "=B4*B5+B6"),
            ("Net profit", "=B7-B8"),
            ("Profit margin", "=B9/B7"),
        ]
    for row, (name, v) in enumerate(rows, 3):
        s.cell(row, 1, name)
        c = s.cell(row, 2, v)
        if isinstance(v, str) and v.startswith("="):
            c.font = Font(bold=True)
            c.fill = PatternFill("solid", fgColor="DDEAE4")
        elif "Fixed" not in name:
            c.fill = PatternFill("solid", fgColor="FDECC8")
            c.protection = Protection(locked=False)
    if kind == "loan":
        s["B4"].number_format = "0.0%"
    if kind == "profit":
        s["B10"].number_format = "0.0%"
    s.column_dimensions["A"].width = 35
    s.column_dimensions["B"].width = 20
    b = BytesIO()
    w.save(b)
    return b.getvalue()


def linked_sample():
    """Two invented XLSX workbooks with real formulas across file/sheet boundaries."""
    main = Workbook()
    s = main.active
    s.title = "Budget"
    details = main.create_sheet("Assumptions")
    details.append(["Delivery kilometres", 1200])
    details["B1"].protection = Protection(locked=False)
    details.append(["Service hours", 35])
    details["B2"].protection = Protection(locked=False)
    s.append(["LINKED BUDGET MODEL"])
    s.append(["Vehicle cost (₹)", "='Assumptions'!B1*'[1]Rates'!B2"])
    s.append(["Labour cost (₹)", "='Assumptions'!B2*'[1]Rates'!B3"])
    s.append(["Total budget (₹)", "=SUM(B2:B3)"])
    s.append(["Cost per km (₹/km)", "=ROUND(B4/'Assumptions'!B1,2)"])
    # Real OOXML external link references are indexed by the relationship list.
    link = ExternalLink(
        externalBook=ExternalBook(
            sheetNames=ExternalSheetNames(sheetName=["Rates"]), id="rId1"
        )
    )
    link.file_link = Relationship(
        type="externalLinkPath", Target="Rates.xlsx", TargetMode="External", Id="rId1"
    )
    main._external_links.append(link)
    rates = Workbook()
    r = rates.active
    r.title = "Rates"
    r.append(["Cost assumptions"])
    r.append(["Rate per kilometre (₹/km)", 8.5])
    r.append(["Rate per hour (₹/hr)", 230])
    for c in ["B2", "B3"]:
        r[c].protection = Protection(locked=False)
        r[c].fill = PatternFill("solid", fgColor="FDECC8")
    for ws in [s, details, r]:
        ws.column_dimensions["A"].width = 30
        ws.column_dimensions["B"].width = 20
    b1, b2 = BytesIO(), BytesIO()
    main.save(b1)
    rates.save(b2)
    return b1.getvalue(), b2.getvalue()
