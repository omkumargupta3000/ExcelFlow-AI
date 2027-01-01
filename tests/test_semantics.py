"""Independent Excel semantic edge-case and linked-workbook regressions."""

from datetime import datetime
from io import BytesIO
from unittest import TestCase
from zipfile import ZipFile, ZIP_DEFLATED
import xml.etree.ElementTree as ET
from openpyxl import Workbook
from openpyxl.utils.datetime import CALENDAR_MAC_1904, to_excel
from excelflow.engine import Engine, FormulaError
from excelflow.links import read_link_manifest


class FormulaSemanticTests(TestCase):
    def test_direct_aggregate_arguments_vs_references(self):
        w = Workbook()
        s = w.active
        s["A1"] = True
        s["A2"] = "5"
        s["A3"] = 2
        cases = {
            "B1": ("=SUM(TRUE,2)", 3),
            "B2": ('=SUM("5",2)', 7),
            "B3": ('=COUNT(TRUE,"5")', 2),
            "B4": ("=SUM(A1,A2,A3)", 2),
            "B5": ("=SUM(A1:A3)", 2),
            "B6": ("=COUNT(A1:A3)", 1),
            "B7": ('=AVERAGE(TRUE,"5",3)', 3),
            "B8": ("=AVERAGE(A1:A3)", 2),
            "B9": ('=PRODUCT(TRUE,"5",2)', 10),
            "B10": ('=COUNT(TRUE,"text")', 1),
        }
        for addr, (formula, _) in cases.items():
            s[addr] = formula
        ev = Engine(w).calculate()
        for addr, (_, expected) in cases.items():
            with self.subTest(addr=addr):
                self.assertEqual(ev.cell((s.title, addr)), expected)

    def test_sumproduct_shape_and_nonnumeric(self):
        w = Workbook()
        s = w.active
        for i, v in enumerate([1, 2, 3, 4], 1):
            s[f"D{i}"] = v
        s["E1"] = 2
        s["E2"] = 3
        s["A1"] = True
        s["A2"] = "4"
        s["A3"] = 3
        s["B1"] = "=SUMPRODUCT(D1:E2,D1:D4)"
        s["B2"] = "=SUMPRODUCT(A1:A3,D1:D3)"
        s["B3"] = "=SUMPRODUCT(D1:E2,D1:E2)"
        ev = Engine(w).calculate()
        with self.assertRaisesRegex(FormulaError, "matching dimensions"):
            ev.cell((s.title, "B1"))
        self.assertEqual(ev.cell((s.title, "B2")), 9)
        self.assertEqual(ev.cell((s.title, "B3")), 18)

    def test_excel_epoch_dates(self):
        for epoch in (None, CALENDAR_MAC_1904):
            w = Workbook()
            if epoch:
                w.epoch = epoch
            s = w.active
            s["A1"] = datetime(2024, 1, 1)
            s["A2"] = datetime(2024, 1, 2)
            s["B1"] = "=SUM(A1:A2)"
            s["B2"] = "=COUNT(A1:A2)"
            s["B3"] = "=A2-A1"
            s["B4"] = "=ISNUMBER(A1)"
            ev = Engine(w).calculate()
            self.assertEqual(
                ev.cell((s.title, "B1")),
                sum(to_excel(s[a].value, w.epoch) for a in ("A1", "A2")),
            )
            self.assertEqual(ev.cell((s.title, "B2")), 2)
            self.assertEqual(ev.cell((s.title, "B3")), 1)
            self.assertTrue(ev.cell((s.title, "B4")))

    def test_lookup_modes_are_not_silent(self):
        w = Workbook()
        s = w.active
        s["A1"] = "alpha"
        s["A2"] = "beta"
        s["B1"] = 9
        s["B2"] = 7
        s["C1"] = '=MATCH("a*",A1:A2,0)'
        s["C2"] = '=VLOOKUP("a*",A1:B2,2,FALSE)'
        s["C3"] = '=XLOOKUP("a*",A1:A2,B1:B2,0,2)'
        s["C4"] = '=XLOOKUP("alpha",A1:A2,B1:B2)'
        s["C5"] = '=MATCH("alpha",A1:A2,0)'
        ev = Engine(w).calculate()
        for addr in ("C1", "C2", "C3"):
            with self.subTest(addr=addr):
                with self.assertRaises(FormulaError) as cm:
                    ev.cell((s.title, addr))
                self.assertEqual(cm.exception.code, "#UNSUPPORTED!")
        self.assertEqual(ev.cell((s.title, "C4")), 9)
        self.assertEqual(ev.cell((s.title, "C5")), 1)


class LinkedWorkbookTests(TestCase):
    def make_files(self):
        main = Workbook()
        s = main.active
        s.title = "Invoice"
        c = main.create_sheet("Main Inputs")
        c["A1"] = 3
        s["A1"] = "='[Prices.xlsx]Rate Sheet'!B2*'Main Inputs'!A1"
        s["A2"] = "=IFERROR(A1,1234)"
        s["A3"] = "=A2+2"
        s["A4"] = "=IF(TRUE,2,A1)"  # static graph records dependency despite branch
        s["A5"] = "=SUM('[Prices.xlsx]Rate Sheet'!B1:B2)"
        linked = Workbook()
        l = linked.active
        l.title = "Rate Sheet"
        rates = linked.create_sheet("Base Prices")
        rates["A1"] = 5
        l["B1"] = 3
        l["B2"] = "='Base Prices'!A1*2"
        return main, linked

    def test_cross_sheet_and_companion_recalculation(self):
        main, linked = self.make_files()
        e = Engine(main, companions={"Prices.xlsx": linked})
        self.assertIn(("[Prices.xlsx]Rate Sheet", "B2"), e.deps[("Invoice", "A1")])
        ev = e.calculate()
        for addr, expected in {"A1": 30, "A2": 30, "A3": 32, "A4": 2, "A5": 13}.items():
            self.assertEqual(ev.cell(("Invoice", addr)), expected)
        ev = e.calculate(
            {("[Prices.xlsx]Base Prices", "A1"): 7, ("Main Inputs", "A1"): 4}
        )
        for addr, expected in {"A1": 56, "A2": 56, "A3": 58, "A4": 2, "A5": 17}.items():
            self.assertEqual(ev.cell(("Invoice", addr)), expected)

    def test_missing_file_and_downstream_errors_including_iferror(self):
        main, _ = self.make_files()
        e = Engine(main)
        ev = e.calculate()
        for addr in ("A1", "A2", "A3", "A4", "A5"):
            with self.subTest(addr=addr):
                with self.assertRaises(FormulaError) as cm:
                    ev.cell(("Invoice", addr))
                self.assertEqual(cm.exception.code, "#EXTERNAL!")
        self.assertIn("Prices.xlsx", e.errors[("Invoice", "A1")].message)

    def test_missing_linked_sheet_and_cell(self):
        main, linked = self.make_files()
        s = main["Invoice"]
        s["B1"] = "='[Prices.xlsx]Unknown'!Z10"
        s["B2"] = "='[Prices.xlsx]Rate Sheet'!Z10"
        e = Engine(main, companions={"Prices.xlsx": linked})
        for addr, msg in (
            ("B1", "Missing linked worksheet"),
            ("B2", "Missing linked cell"),
        ):
            with self.subTest(addr=addr):
                self.assertEqual(e.errors[("Invoice", addr)].code, "#EXTERNAL!")
                self.assertIn(msg, e.errors[("Invoice", addr)].message)

    def test_indexed_manifest_and_cached_value_ignored(self):
        main, linked = self.make_files()
        main["Invoice"]["A1"] = "='[1]Rate Sheet'!B2"
        e = Engine(
            main, companions={"prices.xlsx": linked}, link_manifest={"1": "Prices.xlsx"}
        )
        self.assertEqual(e.calculate().cell(("Invoice", "A1")), 10)
        e = Engine(main, link_manifest={"1": "Prices.xlsx"})
        self.assertIn("Prices.xlsx", e.errors[("Invoice", "A1")].message)
        e = Engine(main)
        self.assertIn("index [1]", e.errors[("Invoice", "A1")].message)

    def test_companion_callback_to_named_main_and_cycle(self):
        main, linked = self.make_files()
        linked["Rate Sheet"]["B2"] = "='[Invoice.xlsx]Main Inputs'!A1*10"
        e = Engine(main, companions={"Prices.xlsx": linked}, main_name="Invoice.xlsx")
        self.assertEqual(e.calculate().cell(("Invoice", "A1")), 90)
        self.assertEqual(
            e.calculate({("Main Inputs", "A1"): 4}).cell(("Invoice", "A1")), 160
        )
        linked["Rate Sheet"]["B2"] = "='[Invoice.xlsx]Invoice'!A1"
        e = Engine(main, companions={"Prices.xlsx": linked}, main_name="Invoice.xlsx")
        with self.assertRaises(FormulaError) as cm:
            e.calculate().cell(("Invoice", "A2"))
        self.assertEqual(cm.exception.code, "#CYCLE!")

    def test_read_real_xlsx_link_relationship_shape(self):
        # Synthetic archive follows actual OOXML external-reference relationship chain.
        main, _ = self.make_files()
        buf = BytesIO()
        main.save(buf)
        ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
        rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        pkg = "http://schemas.openxmlformats.org/package/2006/relationships"
        dest = BytesIO()
        with ZipFile(buf) as before, ZipFile(dest, "w", ZIP_DEFLATED) as after:
            for part in before.infolist():
                data = before.read(part.filename)
                if part.filename == "xl/workbook.xml":
                    root = ET.fromstring(data)
                    refs = ET.SubElement(root, f"{{{ns}}}externalReferences")
                    ET.SubElement(
                        refs, f"{{{ns}}}externalReference", {f"{{{rel}}}id": "rId100"}
                    )
                    data = ET.tostring(root, encoding="utf-8")
                elif part.filename == "xl/_rels/workbook.xml.rels":
                    root = ET.fromstring(data)
                    ET.SubElement(
                        root,
                        f"{{{pkg}}}Relationship",
                        {
                            "Id": "rId100",
                            "Type": rel + "/externalLink",
                            "Target": "externalLinks/externalLink1.xml",
                        },
                    )
                    data = ET.tostring(root, encoding="utf-8")
                after.writestr(part.filename, data)
            after.writestr(
                "xl/externalLinks/externalLink1.xml",
                f'<externalLink xmlns="{ns}" xmlns:r="{rel}"><externalBook r:id="rId1"/></externalLink>',
            )
            after.writestr(
                "xl/externalLinks/_rels/externalLink1.xml.rels",
                f'<Relationships xmlns="{pkg}"><Relationship Id="rId1" Type="{rel}/externalLinkPath" Target="file:///private/folder/Prices.xlsx" TargetMode="External"/></Relationships>',
            )
        self.assertEqual(read_link_manifest(dest.getvalue()), {"1": "Prices.xlsx"})
