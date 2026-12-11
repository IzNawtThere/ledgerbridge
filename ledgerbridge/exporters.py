"""Accounting & audit exporters: Xero CSV, Xero GST/VAT CSV, QBO CSV, .qbo Web Connect OFX, and zero-dep .xlsx Excel."""

from __future__ import annotations

import csv
import io
import json
import xml.sax.saxutils as xmlutils
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any


def _iso_to_us_date(iso_date: str) -> str:
    try:
        return datetime.strptime(iso_date, "%Y-%m-%d").strftime("%m/%d/%Y")
    except ValueError:
        return iso_date


def _iso_to_ofx_dt(iso_date: str) -> str:
    cleaned = iso_date.replace("-", "")
    if len(cleaned) == 8 and cleaned.isdigit():
        return f"{cleaned}120000"
    return "20261130120000"


def export_xero_bank_csv(stmt: dict[str, Any]) -> str:
    """Official Xero Bank Statement Import CSV (signed base-currency Amount)."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["*Date", "*Amount", "Payee", "Description", "Reference", "Transaction Type"])
    checks = {c["row_id"]: c for c in stmt["proof"]["row_checks"]}
    for row in stmt["rows"]:
        chk = checks[row["id"]]
        amt = Decimal(chk["base_signed_amount"])
        txn_type = "Credit" if amt >= 0 else "Debit"
        writer.writerow(
            [
                row["date"],
                f"{amt:.2f}",
                row["payee"],
                row["description"],
                row["reference"],
                txn_type,
            ]
        )
    return buf.getvalue()


def export_xero_tax_csv(stmt: dict[str, Any]) -> str:
    """Xero Spend/Receive audit & GST/VAT split CSV."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Date",
            "Payee",
            "Description",
            "Reference",
            "AccountCode",
            "Category",
            "TaxCode",
            "TaxRatePct",
            "BaseCurrency",
            "GrossBaseAmount",
            "NetBaseAmount",
            "TaxBaseAmount",
            "StatementCurrency",
            "StatementDebit",
            "StatementCredit",
            "OriginalCurrency",
            "OriginalAmount",
            "ContinuityOK",
        ]
    )
    checks = {c["row_id"]: c for c in stmt["proof"]["row_checks"]}
    for row in stmt["rows"]:
        chk = checks[row["id"]]
        writer.writerow(
            [
                row["date"],
                row["payee"],
                row["description"],
                row["reference"],
                row["account_code"],
                row["category"],
                row["tax_code"],
                row["tax_rate_pct"],
                stmt["proof"]["base_currency"],
                chk["tax_gross_amount"],
                chk["tax_net_amount"],
                chk["tax_amount"],
                stmt["statement_currency"],
                row["debit"],
                row["credit"],
                row["original_currency"],
                row["original_amount"] or "",
                "YES" if chk["continuity_ok"] else "CHECK",
            ]
        )
    return buf.getvalue()


def export_qbo_csv(stmt: dict[str, Any]) -> str:
    """QuickBooks Online 4-column bank upload CSV (Date, Description, Credit, Debit)."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Date", "Description", "Credit", "Debit"])
    checks = {c["row_id"]: c for c in stmt["proof"]["row_checks"]}
    for row in stmt["rows"]:
        chk = checks[row["id"]]
        cred = Decimal(chk["base_credit"])
        deb = Decimal(chk["base_debit"])
        desc = f"{row['payee']} - {row['description']}" if row["payee"] not in row["description"] else row["description"]
        writer.writerow(
            [
                _iso_to_us_date(row["date"]),
                desc[:200],
                f"{cred:.2f}" if cred > 0 else "",
                f"{deb:.2f}" if deb > 0 else "",
            ]
        )
    return buf.getvalue()


def export_qbo_ofx(stmt: dict[str, Any]) -> str:
    """QuickBooks Web Connect (.qbo OFX 2.0 XML) bank or corporate credit card file."""
    proof = stmt["proof"]
    is_card = stmt["account_type"] == "corporate_card"
    ccy = xmlutils.escape(proof["base_currency"])
    acct_id = xmlutils.escape(stmt["account_number_masked"] or "0001")
    now_dt = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    checks = {c["row_id"]: c for c in proof["row_checks"]}

    dates = [r["date"] for r in stmt["rows"] if r["date"]]
    dt_start = _iso_to_ofx_dt(min(dates)) if dates else now_dt
    dt_end = _iso_to_ofx_dt(max(dates)) if dates else now_dt

    txn_blocks: list[str] = []
    for row in stmt["rows"]:
        chk = checks[row["id"]]
        signed = Decimal(chk["base_signed_amount"])
        trn_type = "CREDIT" if signed >= 0 else "DEBIT"
        fitid = xmlutils.escape(f"{stmt['id']}_{row['row_index']}_{row['id']}")
        name = xmlutils.escape((row["payee"] or "Transaction")[:32])
        memo = xmlutils.escape((row["description"] or "")[:255])
        txn_blocks.append(
            "          <STMTTRN>\n"
            f"            <TRNTYPE>{trn_type}</TRNTYPE>\n"
            f"            <DTPOSTED>{_iso_to_ofx_dt(row['date'])}</DTPOSTED>\n"
            f"            <TRNAMT>{signed:.2f}</TRNAMT>\n"
            f"            <FITID>{fitid}</FITID>\n"
            f"            <NAME>{name}</NAME>\n"
            f"            <MEMO>{memo}</MEMO>\n"
            "          </STMTTRN>"
        )

    fx = Decimal(proof["fx_rate_statement_to_base"])
    bal_base = Decimal(proof["computed_closing"]) * fx

    if is_card:
        acct_block = (
            "        <CCACCTFROM>\n"
            f"          <ACCTID>{acct_id}</ACCTID>\n"
            "        </CCACCTFROM>\n"
        )
        msg_wrap_open = "  <CREDITCARDMSGSRSV1>\n    <CCSTMTTRNRS>\n      <TRNUID>1</TRNUID>\n      <STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS>\n      <CCSTMTRS>\n"
        msg_wrap_close = "      </CCSTMTRS>\n    </CCSTMTTRNRS>\n  </CREDITCARDMSGSRSV1>\n"
    else:
        acct_block = (
            "        <BANKACCTFROM>\n"
            "          <BANKID>999999999</BANKID>\n"
            f"          <ACCTID>{acct_id}</ACCTID>\n"
            "          <ACCTTYPE>CHECKING</ACCTTYPE>\n"
            "        </BANKACCTFROM>\n"
        )
        msg_wrap_open = "  <BANKMSGSRSV1>\n    <STMTTRNRS>\n      <TRNUID>1</TRNUID>\n      <STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS>\n      <STMTRS>\n"
        msg_wrap_close = "      </STMTRS>\n    </STMTTRNRS>\n  </BANKMSGSRSV1>\n"

    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<?OFX OFXHEADER="200" VERSION="220" SECURITY="NONE" OLDFILEUID="NONE" NEWFILEUID="NONE"?>\n'
        "<OFX>\n"
        "  <SIGNONMSGSRSV1>\n"
        "    <SONRS>\n"
        "      <STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS>\n"
        f"      <DTSERVER>{now_dt}</DTSERVER>\n"
        "      <LANGUAGE>ENG</LANGUAGE>\n"
        "      <INTU.BID>3000</INTU.BID>\n"
        "    </SONRS>\n"
        "  </SIGNONMSGSRSV1>\n"
        f"{msg_wrap_open}"
        f"        <CURDEF>{ccy}</CURDEF>\n"
        f"{acct_block}"
        "        <BANKTRANLIST>\n"
        f"          <DTSTART>{dt_start}</DTSTART>\n"
        f"          <DTEND>{dt_end}</DTEND>\n"
        + "\n".join(txn_blocks)
        + "\n        </BANKTRANLIST>\n"
        "        <LEDGERBAL>\n"
        f"          <BALAMT>{bal_base:.2f}</BALAMT>\n"
        f"          <DTASOF>{dt_end}</DTASOF>\n"
        "        </LEDGERBAL>\n"
        f"{msg_wrap_close}"
        "</OFX>\n"
    )


def _col_letter(idx: int) -> str:
    res = ""
    n = idx
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(65 + rem) + res
    return res


def _build_worksheet_xml(rows: list[list[tuple[Any, str]]]) -> str:
    """Build valid OpenXML worksheet XML. Each cell is (value, type_hint: 's'|'n'|'b'|'h')."""
    lines = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
        "  <sheetData>",
    ]
    for r_idx, row in enumerate(rows, start=1):
        cells_xml: list[str] = []
        for c_idx, (val, kind) in enumerate(row, start=1):
            ref = f"{_col_letter(c_idx)}{r_idx}"
            if kind == "n":
                style = ' s="2"' if isinstance(val, (Decimal, float)) else ""
                cells_xml.append(f'<c r="{ref}"{style}><v>{val}</v></c>')
            else:
                style = ' s="1"' if kind == "h" else ""
                escaped = xmlutils.escape(str("" if val is None else val))
                cells_xml.append(f'<c r="{ref}" t="inlineStr"{style}><is><t>{escaped}</t></is></c>')
        lines.append(f'    <row r="{r_idx}">{"".join(cells_xml)}</row>')
    lines.extend(["  </sheetData>", "</worksheet>"])
    return "\n".join(lines)


def export_excel_xlsx(stmt: dict[str, Any]) -> bytes:
    """Zero-dependency multi-tab Excel (.xlsx) workbook with Proof Certificate, Transactions, and Tax Summary."""
    proof = stmt["proof"]
    checks = {c["row_id"]: c for c in proof["row_checks"]}

    # Sheet 1: Proof Certificate
    sheet1_rows: list[list[tuple[Any, str]]] = [
        [("LedgerBridge Mathematical Balance Proof Certificate", "h"), ("", "s")],
        [("Bank / Institution", "s"), (stmt["bank_name"], "s")],
        [("Account Name", "s"), (stmt["account_name"], "s")],
        [("Account / Card Number", "s"), (stmt["account_number_masked"], "s")],
        [("Account Type", "s"), (stmt["account_type"], "s")],
        [("Statement Period", "s"), (stmt["statement_period"], "s")],
        [("Verification Status", "s"), ("MATH VERIFIED ($0.00 DISCREPANCY)" if proof["verified"] else f"UNVERIFIED ({proof['discrepancy']})", "s")],
        [("Balance Equation", "s"), (proof["equation_display"], "s")],
        [("Opening Balance", "s"), (Decimal(proof["opening_balance"]), "n")],
        [("Total Credits", "s"), (Decimal(proof["total_credits"]), "n")],
        [("Total Debits", "s"), (Decimal(proof["total_debits"]), "n")],
        [("Computed Closing Balance", "s"), (Decimal(proof["computed_closing"]), "n")],
        [("Stated Closing Balance", "s"), (Decimal(proof["stated_closing"]), "n")],
        [("Discrepancy", "s"), (Decimal(proof["discrepancy"]), "n")],
        [("Statement Currency", "s"), (proof["statement_currency"], "s")],
        [("Base Reporting Currency", "s"), (proof["base_currency"], "s")],
        [("Statement → Base FX Rate", "s"), (Decimal(proof["fx_rate_statement_to_base"]), "n")],
        [("Tax Regime", "s"), (proof["tax_regime"], "s")],
        [("Total Reclaimable Tax (Base)", "s"), (Decimal(proof["total_tax_reclaimable"]), "n")],
        [("Rows Reconciled (Running Bal)", "s"), (f"{proof['rows_continuity_passed']}/{proof['rows_with_running_balance']}", "s")],
        [("Canonical SHA-256 Proof Hash", "s"), (proof["proof_hash"], "s")],
        [("Verified Timestamp (UTC)", "s"), (proof["verified_at_utc"], "s")],
    ]

    # Sheet 2: Verified Transactions
    sheet2_rows: list[list[tuple[Any, str]]] = [
        [
            ("#", "h"),
            ("Date", "h"),
            ("Payee", "h"),
            ("Description", "h"),
            ("Reference", "h"),
            (f"Debit ({proof['statement_currency']})", "h"),
            (f"Credit ({proof['statement_currency']})", "h"),
            ("Stated Balance", "h"),
            ("Continuity", "h"),
            ("Category", "h"),
            ("Account Code", "h"),
            ("Tax Code", "h"),
            (f"Net ({proof['base_currency']})", "h"),
            (f"GST/VAT ({proof['base_currency']})", "h"),
            (f"Gross ({proof['base_currency']})", "h"),
            ("Original FX", "h"),
        ]
    ]
    tax_summary: dict[str, dict[str, Decimal | int]] = defaultdict(
        lambda: {"count": 0, "gross": Decimal("0.00"), "net": Decimal("0.00"), "tax": Decimal("0.00")}
    )

    for row in stmt["rows"]:
        chk = checks[row["id"]]
        fx_note = (
            f"{row['original_currency']} {row['original_amount']} @ {row['fx_rate_to_statement']}"
            if row["original_currency"] and row["original_amount"]
            else ""
        )
        sheet2_rows.append(
            [
                (row["row_index"], "n"),
                (row["date"], "s"),
                (row["payee"], "s"),
                (row["description"], "s"),
                (row["reference"], "s"),
                (Decimal(row["debit"]), "n"),
                (Decimal(row["credit"]), "n"),
                (Decimal(row["stated_balance"]), "n") if row["stated_balance"] is not None else ("", "s"),
                ("OK" if chk["continuity_ok"] else f"DIFF {chk['balance_diff']}", "s"),
                (row["category"], "s"),
                (row["account_code"], "s"),
                (row["tax_code"], "s"),
                (Decimal(chk["tax_net_amount"]), "n"),
                (Decimal(chk["tax_amount"]), "n"),
                (Decimal(chk["tax_gross_amount"]), "n"),
                (fx_note, "s"),
            ]
        )
        bucket = tax_summary[row["tax_code"]]
        bucket["count"] = int(bucket["count"]) + 1
        bucket["gross"] = Decimal(bucket["gross"]) + Decimal(chk["tax_gross_amount"])
        bucket["net"] = Decimal(bucket["net"]) + Decimal(chk["tax_net_amount"])
        bucket["tax"] = Decimal(bucket["tax"]) + Decimal(chk["tax_amount"])

    # Sheet 3: Tax Summary
    sheet3_rows: list[list[tuple[Any, str]]] = [
        [
            ("Tax Code", "h"),
            ("Transactions", "h"),
            (f"Gross ({proof['base_currency']})", "h"),
            (f"Net ({proof['base_currency']})", "h"),
            (f"GST/VAT ({proof['base_currency']})", "h"),
        ]
    ]
    for code, vals in sorted(tax_summary.items()):
        sheet3_rows.append(
            [
                (code, "s"),
                (vals["count"], "n"),
                (vals["gross"], "n"),
                (vals["net"], "n"),
                (vals["tax"], "n"),
            ]
        )

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        '  <Default Extension="xml" ContentType="application/xml"/>\n'
        '  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>\n'
        '  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>\n'
        '  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>\n'
        '  <Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>\n'
        '  <Override PartName="/xl/worksheets/sheet3.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>\n'
        "</Types>\n"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>\n'
        "</Relationships>\n"
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">\n'
        "  <sheets>\n"
        '    <sheet name="Proof Certificate" sheetId="1" r:id="rId1"/>\n'
        '    <sheet name="Transactions" sheetId="2" r:id="rId2"/>\n'
        '    <sheet name="Tax Summary" sheetId="3" r:id="rId3"/>\n'
        "  </sheets>\n"
        "</workbook>\n"
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>\n'
        '  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>\n'
        '  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet3.xml"/>\n'
        '  <Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>\n'
        "</Relationships>\n"
    )
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">\n'
        '  <fonts count="2">\n'
        '    <font><sz val="11"/><name val="Calibri"/></font>\n'
        '    <font><b/><sz val="11"/><color rgb="FF0E1726"/><name val="Calibri"/></font>\n'
        "  </fonts>\n"
        '  <fills count="3">\n'
        '    <fill><patternFill patternType="none"/></fill>\n'
        '    <fill><patternFill patternType="gray125"/></fill>\n'
        '    <fill><patternFill patternType="solid"><fgColor rgb="FFE8F5E9"/></patternFill></fill>\n'
        "  </fills>\n"
        '  <borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>\n'
        '  <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>\n'
        '  <cellXfs count="3">\n'
        '    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>\n'
        '    <xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>\n'
        '    <xf numFmtId="4" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>\n'
        "  </cellXfs>\n"
        "</styleSheet>\n"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        zf.writestr("xl/styles.xml", styles_xml)
        zf.writestr("xl/worksheets/sheet1.xml", _build_worksheet_xml(sheet1_rows))
        zf.writestr("xl/worksheets/sheet2.xml", _build_worksheet_xml(sheet2_rows))
        zf.writestr("xl/worksheets/sheet3.xml", _build_worksheet_xml(sheet3_rows))
    return buf.getvalue()


def export_proof_json(stmt: dict[str, Any]) -> str:
    return json.dumps(stmt, indent=2)
