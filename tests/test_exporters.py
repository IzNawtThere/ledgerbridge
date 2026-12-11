import csv
import io
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from ledgerbridge.exporters import (
    export_excel_xlsx,
    export_proof_json,
    export_qbo_csv,
    export_qbo_ofx,
    export_xero_bank_csv,
    export_xero_tax_csv,
)
from ledgerbridge.storage import LedgerBridgeStore


class TestExporters(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = LedgerBridgeStore(db_path=Path(self.tmp.name) / "exp.sqlite3")
        self.dbs_stmt = self.store.create_statement_from_sample("cli_test", "dbs-sg")
        self.amex_stmt = self.store.create_statement_from_sample("cli_test", "amex-sg")

    def tearDown(self):
        self.tmp.cleanup()

    def test_xero_bank_and_tax_csv(self):
        bank_csv = export_xero_bank_csv(self.dbs_stmt)
        rows = list(csv.DictReader(io.StringIO(bank_csv)))
        self.assertEqual(len(rows), 8)
        self.assertEqual(rows[0]["*Amount"], "14250.00")
        self.assertEqual(rows[1]["*Amount"], "-200.41")

        tax_csv = export_xero_tax_csv(self.dbs_stmt)
        trows = list(csv.DictReader(io.StringIO(tax_csv)))
        self.assertEqual(trows[2]["TaxCode"], "TX")
        self.assertEqual(trows[2]["NetBaseAmount"], "200.00")
        self.assertEqual(trows[2]["TaxBaseAmount"], "18.00")

    def test_qbo_csv_and_ofx(self):
        qcsv = export_qbo_csv(self.dbs_stmt)
        rows = list(csv.DictReader(io.StringIO(qcsv)))
        self.assertEqual(rows[0]["Date"], "11/02/2026")
        self.assertEqual(rows[0]["Credit"], "14250.00")
        self.assertEqual(rows[0]["Debit"], "")

        ofx_bank = export_qbo_ofx(self.dbs_stmt)
        self.assertIn("<BANKMSGSRSV1>", ofx_bank)
        self.assertIn("<BALAMT>35339.49</BALAMT>", ofx_bank)
        # Validate XML body after SGML/OFX PIs
        xml_start = ofx_bank.index("<OFX>")
        ET.fromstring(ofx_bank[xml_start:])

        ofx_card = export_qbo_ofx(self.amex_stmt)
        self.assertIn("<CREDITCARDMSGSRSV1>", ofx_card)
        self.assertIn("<BALAMT>-2556.98</BALAMT>", ofx_card)
        ET.fromstring(ofx_card[ofx_card.index("<OFX>") :])

    def test_excel_xlsx_zip_and_three_sheets(self):
        xlsx_bytes = export_excel_xlsx(self.dbs_stmt)
        with zipfile.ZipFile(io.BytesIO(xlsx_bytes), "r") as zf:
            names = set(zf.namelist())
            self.assertIn("[Content_Types].xml", names)
            self.assertIn("xl/workbook.xml", names)
            self.assertIn("xl/worksheets/sheet1.xml", names)
            self.assertIn("xl/worksheets/sheet2.xml", names)
            self.assertIn("xl/worksheets/sheet3.xml", names)

            sheet1_xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
            self.assertIn("MATH VERIFIED ($0.00 DISCREPANCY)", sheet1_xml)
            self.assertIn(self.dbs_stmt["proof"]["proof_hash"], sheet1_xml)
            ET.fromstring(sheet1_xml)
            ET.fromstring(zf.read("xl/worksheets/sheet2.xml"))
            ET.fromstring(zf.read("xl/worksheets/sheet3.xml"))

    def test_proof_json_export(self):
        parsed = json.loads(export_proof_json(self.dbs_stmt))
        self.assertTrue(parsed["proof"]["verified"])
        self.assertEqual(parsed["proof"]["discrepancy"], "0.00")


if __name__ == "__main__":
    unittest.main()
