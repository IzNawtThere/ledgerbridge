"""Deterministic PDF text extraction, pure-Python fallback PDF parser, and sample PDF writer.

Uses Poppler `pdftotext -layout` when available (preserving column X coordinates for
Debit/Credit/Balance alignment), and falls back to pure-Python FlateDecode PDF stream
extraction so parsing works even in zero-binary environments.
"""

from __future__ import annotations

import csv
import io
import re
import shutil
import subprocess
import uuid
import zlib
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from .math_engine import (
    ZERO,
    get_tax_regime,
    infer_tax_and_category,
    parse_decimal,
    q2,
)
from .models import TransactionRow

DATE_PATTERNS = [
    # 2026-11-03
    (re.compile(r"^(\d{4}-\d{2}-\d{2})\b"), "%Y-%m-%d"),
    # 03/11/2026 or 11/18/2026 or 03-11-2026 (slash/dash handled cleanly in _parse_date_prefix)
    (re.compile(r"^(\d{2}/\d{2}/\d{4})\b"), "SLASH_4"),
    (re.compile(r"^(\d{2}-\d{2}-\d{4})\b"), "%d-%m-%Y"),
    (re.compile(r"^(\d{2}/\d{2}/\d{2})\b"), "SLASH_2"),
    # 03 Nov 2026
    (re.compile(r"^(\d{1,2}\s+[A-Za-z]{3}\s+\d{4})\b"), "%d %b %Y"),
    # 03 Nov 26
    (re.compile(r"^(\d{1,2}\s+[A-Za-z]{3}\s+\d{2})\b"), "%d %b %y"),
    # Nov 03, 2026 or Nov 03 2026
    (re.compile(r"^([A-Za-z]{3}\s+\d{1,2},?\s+\d{4})\b"), None),
    # 03 Nov (year inferred)
    (re.compile(r"^(\d{1,2}\s+[A-Za-z]{3})\b"), "%d %b"),
    # Nov 03 (year inferred)
    (re.compile(r"^([A-Za-z]{3}\s+\d{1,2})\b"), "%b %d"),
    # 11/18 (MM/DD year inferred)
    (re.compile(r"^(\d{1,2}/\d{1,2})\b"), "SLASH_NOYEAR"),
]

# Monetary token: strict start at optional sign/currency (never leading whitespace!) so m.start("num") preserves exact X column
AMOUNT_TOKEN_RE = re.compile(
    r"(?:(?P<sign>[+\-])\s*)?"
    r"(?:(?P<ccy>(?:US|SG|AU|HK|NZ|CA|MY)?[$£€¥]|RM|SGD|USD|GBP|EUR|AUD|MYR)\s*)?"
    r"(?P<paren_open>\()?(?P<num>\d{1,3}(?:,\d{3})*\.\d{2}|\d+\.\d{2})(?P<paren_close>\))?"
    r"(?:\s*(?P<drcr>CR|DR))?(?=\s|$)",
    re.IGNORECASE,
)

BANK_HINTS: list[tuple[re.Pattern[str], str, str, str, str]] = [
    # (pattern, canonical_bank_name, account_type, default_currency, default_tax_regime)
    (re.compile(r"\bDBS\b|\bPOSB\b|\bIDEAL\b", re.I), "DBS Bank", "bank_account", "SGD", "SG_GST"),
    (re.compile(r"\bOCBC\b|\bVelocity\b", re.I), "OCBC Bank", "bank_account", "SGD", "SG_GST"),
    (re.compile(r"\bUOB\b|\bUnited Overseas Bank\b", re.I), "UOB Bank", "bank_account", "SGD", "SG_GST"),
    (re.compile(r"\bAmerican Express\b|\bAMEX\b", re.I), "American Express Corporate", "corporate_card", "SGD", "SG_GST"),
    (re.compile(r"\bMercury\b", re.I), "Mercury", "bank_account", "USD", "US_NONE"),
    (re.compile(r"\bWise\b|\bTransferWise\b", re.I), "Wise Business", "bank_account", "EUR", "UK_VAT"),
    (re.compile(r"\bAirwallex\b", re.I), "Airwallex", "bank_account", "SGD", "SG_GST"),
    (re.compile(r"\bJPMorgan Chase\b|\bChase\b", re.I), "Chase Business", "bank_account", "USD", "US_NONE"),
    (re.compile(r"\bHSBC\b", re.I), "HSBC Business", "bank_account", "GBP", "UK_VAT"),
    (re.compile(r"\bMaybank\b|\bMalayan Banking\b|\bM2E\b", re.I), "Maybank", "bank_account", "MYR", "MY_SST"),
    (re.compile(r"\bCIMB\b", re.I), "CIMB Bank", "bank_account", "MYR", "MY_SST"),
    (re.compile(r"\bCommBank\b|\bCommonwealth Bank\b", re.I), "CommBank", "bank_account", "AUD", "AU_GST"),
    (re.compile(r"\bNAB\b|\bNational Australia Bank\b", re.I), "NAB", "bank_account", "AUD", "AU_GST"),
    (re.compile(r"\bANZ\b", re.I), "ANZ Bank", "bank_account", "AUD", "AU_GST"),
    (re.compile(r"\bRevolut\b", re.I), "Revolut Business", "bank_account", "GBP", "UK_VAT"),
    (re.compile(r"\bBrex\b", re.I), "Brex", "corporate_card", "USD", "US_NONE"),
    (re.compile(r"\bRamp\b", re.I), "Ramp", "corporate_card", "USD", "US_NONE"),
]

CURRENCY_DEFAULT_TAX = {
    "SGD": "SG_GST",
    "MYR": "MY_SST",
    "GBP": "UK_VAT",
    "EUR": "UK_VAT",
    "AUD": "AU_GST",
    "USD": "US_NONE",
}


@dataclass
class ParsedStatement:
    bank_name: str
    account_name: str
    account_number_masked: str
    account_type: str
    statement_currency: str
    base_currency: str
    tax_regime: str
    statement_period: str
    opening_balance: Decimal
    closing_balance: Decimal
    rows: list[TransactionRow]
    extraction_notes: list[str]
    raw_text_preview: str = ""


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_simple_pdf(pages_lines: list[list[str]], title: str = "LedgerBridge Statement") -> bytes:
    """Create a valid, standards-compliant PDF 1.4 document with monospace layout text.

    Used both for built-in downloadable sample PDFs and deterministic E2E PDF tests.
    """
    objects: list[bytes] = []

    def add_obj(content: bytes) -> int:
        objects.append(content)
        return len(objects)

    # 1: Catalog (placeholder updated after pages obj)
    # 2: Pages
    # 3: Font (Courier for crisp fixed-column layout)
    catalog_id = add_obj(b"")
    pages_id = add_obj(b"")
    font_id = add_obj(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>"
    )

    page_ids: list[int] = []
    for page_lines in pages_lines:
        stream_cmds = ["BT", "/F1 8.5 Tf", "36 756 Td", "11.5 TL"]
        for line in page_lines:
            safe = _pdf_escape(line.encode("latin-1", errors="replace").decode("latin-1"))
            stream_cmds.append(f"({safe}) Tj T*")
        stream_cmds.append("ET")
        stream_bytes = "\n".join(stream_cmds).encode("latin-1")
        content_id = add_obj(
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream"
        )
        page_id = add_obj(
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {content_id} 0 R >>".encode("ascii")
        )
        page_ids.append(page_id)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")

    info_id = add_obj(f"<< /Title ({_pdf_escape(title)}) /Producer (LedgerBridge) >>".encode("latin-1"))

    out = io.BytesIO()
    out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for idx, obj in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{idx} 0 obj\n".encode("ascii"))
        out.write(obj)
        out.write(b"\nendobj\n")

    xref_pos = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.write(f"{off:010d} 00000 n \n".encode("ascii"))
    out.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R /Info {info_id} 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return out.getvalue()


def _extract_pdf_text_pure_python(raw_bytes: bytes) -> str:
    """Minimal fallback PDF text stream parser when Poppler `pdftotext` is unavailable."""
    chunks: list[str] = []
    stream_re = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.DOTALL)
    for match in stream_re.finditer(raw_bytes):
        data = match.group(1)
        decoded: bytes | None = None
        for candidate in (data,):
            try:
                decoded = zlib.decompress(candidate)
                break
            except zlib.error:
                decoded = candidate
        if not decoded:
            continue
        text_stream = decoded.decode("latin-1", errors="ignore")
        # Extract literal strings inside Tj / TJ operators
        lines: list[str] = []
        for op_match in re.finditer(r"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*Tj|\[(.*?)\]\s*TJ", text_stream, re.DOTALL):
            if op_match.group(1) is not None:
                s = op_match.group(1).replace(r"\(", "(").replace(r"\)", ")").replace(r"\\", "\\")
                lines.append(s)
            elif op_match.group(2) is not None:
                parts = re.findall(r"\(([^()\\]*(?:\\.[^()\\]*)*)\)", op_match.group(2))
                s = "".join(p.replace(r"\(", "(").replace(r"\)", ")").replace(r"\\", "\\") for p in parts)
                lines.append(s)
        if lines:
            chunks.append("\n".join(lines))
    return "\n".join(chunks)


def extract_text_from_pdf(raw_bytes: bytes) -> tuple[str, str]:
    """Extract layout-preserving text from a PDF. Returns (text, method)."""
    pdftotext_bin = shutil.which("pdftotext")
    if pdftotext_bin:
        try:
            proc = subprocess.run(
                [pdftotext_bin, "-layout", "-", "-"],
                input=raw_bytes,
                capture_output=True,
                timeout=20,
                check=False,
            )
            if proc.returncode == 0:
                txt = proc.stdout.decode("utf-8", errors="replace")
                if txt.strip():
                    return txt, "pdftotext_layout"
        except (OSError, subprocess.SubprocessError):
            pass

    fallback_txt = _extract_pdf_text_pure_python(raw_bytes)
    return fallback_txt, "python_stream_fallback"


def _parse_date_prefix(line: str, default_year: int, prefer_mdy: bool = False) -> tuple[str | None, str]:
    stripped = line.lstrip()
    for regex, fmt in DATE_PATTERNS:
        m = regex.match(stripped)
        if not m:
            continue
        raw_date = m.group(1)
        rest = stripped[m.end() :].strip()
        try:
            if fmt is None:
                cleaned = raw_date.replace(",", "")
                dt = datetime.strptime(cleaned, "%b %d %Y")
            elif fmt == "SLASH_4":
                fmts = ("%m/%d/%Y", "%d/%m/%Y") if prefer_mdy else ("%d/%m/%Y", "%m/%d/%Y")
                dt = None
                for f in fmts:
                    try:
                        dt = datetime.strptime(raw_date, f)
                        break
                    except ValueError:
                        continue
                if dt is None:
                    continue
            elif fmt == "SLASH_2":
                fmts = ("%m/%d/%y", "%d/%m/%y") if prefer_mdy else ("%d/%m/%y", "%m/%d/%y")
                dt = None
                for f in fmts:
                    try:
                        dt = datetime.strptime(raw_date, f)
                        break
                    except ValueError:
                        continue
                if dt is None:
                    continue
            elif fmt == "SLASH_NOYEAR":
                fmts = ("%m/%d %Y", "%d/%m %Y") if prefer_mdy else ("%d/%m %Y", "%m/%d %Y")
                dt = None
                for f in fmts:
                    try:
                        dt = datetime.strptime(f"{raw_date} {default_year}", f)
                        break
                    except ValueError:
                        continue
                if dt is None:
                    continue
            elif fmt in {"%d %b", "%b %d"}:
                dt = datetime.strptime(f"{raw_date} {default_year}", f"{fmt} %Y")
            else:
                dt = datetime.strptime(raw_date, fmt)
            return dt.strftime("%Y-%m-%d"), rest
        except ValueError:
            continue
    return None, line


def _extract_year_hint(text: str) -> int:
    m = re.search(r"\b(202[0-9])\b", text)
    return int(m.group(1)) if m else datetime.now().year


def _detect_currency(text: str, fallback: str) -> str:
    for code in ("SGD", "USD", "GBP", "EUR", "AUD", "MYR", "HKD", "CAD", "NZD"):
        if re.search(rf"\b{code}\b", text):
            return code
    if "S$" in text:
        return "SGD"
    if "£" in text:
        return "GBP"
    if "€" in text:
        return "EUR"
    if "RM" in text:
        return "MYR"
    if "A$" in text:
        return "AUD"
    return fallback


def _detect_bank_and_defaults(
    text: str,
    bank_hint: str = "",
    currency_hint: str = "",
    account_type_hint: str = "",
    tax_regime_hint: str = "",
) -> tuple[str, str, str, str]:
    combined = f"{bank_hint}\n{text[:3000]}"
    bank_name = bank_hint.strip() or "Bank Statement"
    account_type = "bank_account"
    currency = "USD"
    tax_regime = "US_NONE"

    for pat, name, acc_type, ccy, regime in BANK_HINTS:
        if pat.search(combined):
            bank_name = name
            account_type = acc_type
            currency = ccy
            tax_regime = regime
            break

    if re.search(r"\b(corporate card|credit card|card ending|previous balance|new balance|minimum payment)\b", text, re.I):
        account_type = "corporate_card"

    if account_type_hint in {"bank_account", "corporate_card"}:
        account_type = account_type_hint

    if currency_hint:
        currency = currency_hint.upper()
    else:
        currency = _detect_currency(text[:3000], currency)

    if tax_regime_hint:
        tax_regime = get_tax_regime(tax_regime_hint).regime_id
    else:
        tax_regime = CURRENCY_DEFAULT_TAX.get(currency, tax_regime)

    return bank_name, account_type, currency, tax_regime


def _find_labeled_balance(text: str, labels: list[str]) -> tuple[Decimal | None, bool]:
    for label in labels:
        pat = re.compile(
            rf"{label}[^\n0-9\-\(]*([+\-]?\s*(?:US|SG|AU|MY)?[$£€RM\s]*\(?\d{{1,3}}(?:,\d{{3}})*\.\d{{2}}\)?(?:\s*(?:CR|DR))?)",
            re.IGNORECASE,
        )
        m = pat.search(text)
        if m:
            raw = m.group(1).strip()
            is_cr = raw.upper().endswith("CR")
            val = parse_decimal(raw)
            if raw.upper().endswith("DR") and val > ZERO:
                val = -val
            return q2(val), is_cr
    return None, False


def _detect_column_positions(lines: list[str]) -> tuple[int | None, int | None, int | None]:
    """Locate approximate right-edge X offsets for Debit, Credit, and Balance headers."""
    deb_pat = re.compile(
        r"(?:^|\s{2,})((?:debits?|withdrawals?|money\s+out|paid\s+out|charges?|outgoing|out)(?:\s*\([^)]+\))?)(?=\s{2,}|$)",
        re.IGNORECASE,
    )
    cred_pat = re.compile(
        r"(?:^|\s{2,})((?:credits?|deposits?|money\s+in|paid\s+in|incoming|payments?|in)(?:\s*\([^)]+\))?)(?=\s{2,}|$)",
        re.IGNORECASE,
    )
    bal_pat = re.compile(
        r"(?:^|\s{2,})((?:running\s+|ending\s+|daily\s+|available\s+|statement\s+)?balance(?:\s*\([^)]+\))?)(?=\s{2,}|$)",
        re.IGNORECASE,
    )
    for line in lines[:80]:
        low = line.lower()
        has_date = "date" in low
        has_bal = "balance" in low
        deb_matches = list(deb_pat.finditer(line))
        cred_matches = list(cred_pat.finditer(line))
        bal_matches = list(bal_pat.finditer(line))
        if (has_date or has_bal) and (deb_matches or cred_matches):
            debit_x = deb_matches[-1].end(1) if deb_matches else None
            credit_x = cred_matches[-1].end(1) if cred_matches else None
            balance_x = bal_matches[-1].end(1) if bal_matches else None
            if debit_x or credit_x:
                return debit_x, credit_x, balance_x
    return None, None, None


def _mask_inline_fx_annotations(line: str) -> str:
    """Replace inline FX annotations like `(USD 45.00 @ 1.3480)` with spaces of equal width.

    Preserves exact horizontal character offsets for column detection while preventing
    foreign-currency amounts inside descriptions from being misread as Debit/Credit columns.
    """
    fx_pat = re.compile(
        r"\(?\b(?:USD|EUR|GBP|SGD|AUD|MYR|JPY|HKD|CAD|NZD)\s+\d{1,3}(?:,\d{3})*(?:\.\d{2})?\s*@\s*(?:\d+(?:\.\d+)?)?\)?",
        re.IGNORECASE,
    )
    return fx_pat.sub(lambda m: " " * len(m.group(0)), line)


def _extract_amounts_with_pos(line: str) -> list[dict[str, Any]]:
    masked = _mask_inline_fx_annotations(line)
    results: list[dict[str, Any]] = []
    for m in AMOUNT_TOKEN_RE.finditer(masked):
        raw_num = m.group("num")
        val = parse_decimal(raw_num)
        sign = m.group("sign") or ""
        is_paren = bool(m.group("paren_open") and m.group("paren_close"))
        drcr = (m.group("drcr") or "").upper()
        signed_val = val
        if sign == "-" or is_paren or drcr == "DR":
            signed_val = -val
        num_start = m.start("num")
        num_end = m.end("num")
        results.append(
            {
                "start": m.start(),
                "end": m.end(),
                "center": (num_start + num_end) // 2,
                "right": num_end,
                "abs": q2(val),
                "signed": q2(signed_val),
                "has_explicit_sign": bool(sign or is_paren or drcr),
                "drcr": drcr,
                "raw": m.group(0),
            }
        )
    return results


def _extract_fx_hint(text: str) -> tuple[str, Decimal | None, Decimal]:
    m = re.search(
        r"\b(USD|EUR|GBP|SGD|AUD|MYR|JPY|HKD)\s+(\d{1,3}(?:,\d{3})*(?:\.\d{2})?)\s*@\s*(\d+(?:\.\d+)?)",
        text,
        re.IGNORECASE,
    )
    if m:
        return m.group(1).upper(), parse_decimal(m.group(2)), parse_decimal(m.group(3), "1")
    return "", None, Decimal("1")


def _clean_payee(desc: str) -> str:
    cleaned = re.sub(r"\b(REF|TXN|ACH|FAST|GIRO|CARD|TRACE)[:#]?\s*[A-Z0-9\-]+", "", desc, flags=re.I)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" -|/,")
    parts = cleaned.split()
    return " ".join(parts[:5]) if parts else desc[:36]


def parse_statement_text(
    text: str,
    *,
    bank_hint: str = "",
    currency_hint: str = "",
    base_currency_hint: str = "",
    account_type_hint: str = "",
    tax_regime_hint: str = "",
) -> ParsedStatement:
    """Deterministically parse bank or corporate card statement text into normalized rows."""
    lines = text.splitlines()
    default_year = _extract_year_hint(text)
    bank_name, account_type, stmt_ccy, tax_regime = _detect_bank_and_defaults(
        text,
        bank_hint=bank_hint,
        currency_hint=currency_hint,
        account_type_hint=account_type_hint,
        tax_regime_hint=tax_regime_hint,
    )
    base_ccy = (base_currency_hint or stmt_ccy).upper()

    opening_raw, opening_is_cr = _find_labeled_balance(
        text,
        [
            r"Opening\s+Balance",
            r"Balance\s+Brought\s+Forward",
            r"Beginning\s+Balance",
            r"Previous\s+Balance",
            r"Start(?:ing)?\s+Balance",
        ],
    )
    closing_raw, closing_is_cr = _find_labeled_balance(
        text,
        [
            r"Closing\s+Balance",
            r"Balance\s+Carried\s+Forward",
            r"Ending\s+Balance",
            r"New\s+Balance",
            r"Closing\s+Amount",
        ],
    )

    acct_match = re.search(r"(?:Account|Card)\s*(?:No\.?|Number|Ending)?[:#\s]+([X*\d\-]{4,20})", text, re.I)
    account_masked = acct_match.group(1).strip() if acct_match else "****0000"
    period_match = re.search(r"(?:Statement\s+Period|Period)[:\s]+([^\n]{6,45})", text, re.I)
    statement_period = period_match.group(1).strip() if period_match else ""

    debit_x, credit_x, balance_x = _detect_column_positions(lines)
    prefer_mdy = stmt_ccy == "USD" and not any(
        k in bank_name.lower() for k in ("dbs", "ocbc", "uob", "maybank", "hsbc", "wise", "commbank", "nab", "anz")
    )

    opening = opening_raw if opening_raw is not None else ZERO
    closing = closing_raw if closing_raw is not None else ZERO
    # Normalize corporate cards into signed ledger convention unless explicitly marked CR (credit balance)
    if account_type == "corporate_card":
        if opening_raw is not None and opening_raw > ZERO and not opening_is_cr:
            opening = -opening_raw
        if closing_raw is not None and closing_raw > ZERO and not closing_is_cr:
            closing = -closing_raw

    rows: list[TransactionRow] = []
    notes: list[str] = []
    running_tracker = opening

    for raw_line in lines:
        if not raw_line.strip():
            continue
        low = raw_line.lower()
        if any(skip in low for skip in ("opening balance", "balance brought forward", "beginning balance", "previous balance", "closing balance", "balance carried forward", "ending balance", "new balance", "total credits", "total debits", "page ")):
            continue

        iso_date, after_date = _parse_date_prefix(raw_line, default_year, prefer_mdy=prefer_mdy)
        if not iso_date:
            # Continuation line for previous transaction (attach FX or extra memo)
            if rows and raw_line.startswith(" ") and not raw_line.strip().startswith("==="):
                cont = raw_line.strip()
                if len(cont) > 2 and not any(h in low for h in ("account", "statement", "iban", "swift")):
                    prev = rows[-1]
                    prev.description = f"{prev.description} · {cont}".strip()
                    orig_ccy, orig_amt, fx_rate = _extract_fx_hint(cont)
                    if orig_ccy and orig_amt is not None:
                        prev.original_currency = orig_ccy
                        prev.original_amount = orig_amt
                        prev.fx_rate_to_statement = fx_rate
            continue

        amounts = _extract_amounts_with_pos(raw_line)
        # Ignore numbers inside the date itself (none match \.\d{2})
        if not amounts:
            continue

        # Split description portion before first amount
        first_amt_pos = amounts[0]["start"]
        date_end_in_raw = raw_line.find(after_date)
        desc_slice = raw_line[date_end_in_raw:first_amt_pos].strip() if date_end_in_raw != -1 else after_date
        desc_text = re.sub(r"\s{2,}", " ", desc_slice).strip() or "Transaction"

        debit_amt = ZERO
        credit_amt = ZERO
        stated_bal: Decimal | None = None

        if len(amounts) >= 3:
            # Debit, Credit, Balance columns on same line
            debit_amt = amounts[-3]["abs"]
            credit_amt = amounts[-2]["abs"]
            stated_bal = amounts[-1]["signed"]
        elif len(amounts) == 2:
            txn_tok = amounts[0]
            bal_tok = amounts[1]
            # Check if second token is likely running balance
            if balance_x is not None and abs(bal_tok["right"] - balance_x) <= 18:
                stated_bal = bal_tok["signed"]
            elif account_type == "bank_account":
                stated_bal = bal_tok["signed"]

            if txn_tok["has_explicit_sign"]:
                if txn_tok["drcr"] == "CR" or txn_tok["signed"] > ZERO and "+" in txn_tok["raw"]:
                    credit_amt = txn_tok["abs"]
                elif txn_tok["signed"] < ZERO:
                    debit_amt = txn_tok["abs"]
                else:
                    credit_amt = txn_tok["abs"]
            elif debit_x is not None and credit_x is not None:
                if abs(txn_tok["right"] - credit_x) < abs(txn_tok["right"] - debit_x):
                    credit_amt = txn_tok["abs"]
                else:
                    debit_amt = txn_tok["abs"]
            elif stated_bal is not None:
                # Disambiguate cleanly using running balance delta
                delta = q2(stated_bal - running_tracker)
                if abs(delta - txn_tok["abs"]) <= Decimal("0.01"):
                    credit_amt = txn_tok["abs"]
                elif abs(delta + txn_tok["abs"]) <= Decimal("0.01"):
                    debit_amt = txn_tok["abs"]
                elif delta > ZERO:
                    credit_amt = txn_tok["abs"]
                else:
                    debit_amt = txn_tok["abs"]
            else:
                # Two amounts without running balance (e.g. debit and credit columns or FX + local)
                debit_amt = txn_tok["abs"]
        else:
            # Single amount (typical on credit card statements or single-column exports)
            tok = amounts[0]
            if account_type == "corporate_card":
                if tok["drcr"] == "CR" or (tok["has_explicit_sign"] and tok["signed"] > ZERO and "+" in tok["raw"]) or "payment" in desc_text.lower() or "refund" in desc_text.lower():
                    credit_amt = tok["abs"]
                else:
                    debit_amt = tok["abs"]
            else:
                if tok["drcr"] == "CR" or tok["signed"] > ZERO and not (debit_x and abs(tok["right"] - debit_x) < 10):
                    if "+" in tok["raw"] or tok["drcr"] == "CR" or (credit_x and debit_x and abs(tok["right"] - credit_x) < abs(tok["right"] - debit_x)):
                        credit_amt = tok["abs"]
                    else:
                        debit_amt = tok["abs"]
                else:
                    debit_amt = tok["abs"]

        if stated_bal is not None and account_type == "corporate_card" and opening < ZERO and stated_bal > ZERO:
            stated_bal = -stated_bal

        running_tracker = stated_bal if stated_bal is not None else q2(running_tracker + credit_amt - debit_amt)
        is_credit = credit_amt > ZERO and debit_amt == ZERO
        tax_code, category, account_code, is_fee = infer_tax_and_category(desc_text, is_credit, tax_regime)
        orig_ccy, orig_amt, fx_rate = _extract_fx_hint(desc_text)

        rows.append(
            TransactionRow(
                id=f"tx_{uuid.uuid4().hex[:8]}",
                row_index=len(rows) + 1,
                date=iso_date,
                payee=_clean_payee(desc_text),
                description=desc_text,
                reference="",
                debit=debit_amt,
                credit=credit_amt,
                stated_balance=stated_bal,
                original_currency=orig_ccy,
                original_amount=orig_amt,
                fx_rate_to_statement=fx_rate,
                tax_code=tax_code,
                account_code=account_code,
                category=category,
                is_fee_or_fx=is_fee,
            )
        )

    if not rows:
        notes.append("No transaction lines matched deterministic patterns.")
    if opening_raw is None:
        notes.append("Opening balance label not found; defaulted to 0.00 (editable in workbench).")
    if closing_raw is None and rows and rows[-1].stated_balance is not None:
        closing = rows[-1].stated_balance
        notes.append("Closing balance inferred from final row running balance.")

    return ParsedStatement(
        bank_name=bank_name,
        account_name=f"{bank_name} ({stmt_ccy})",
        account_number_masked=account_masked,
        account_type=account_type,
        statement_currency=stmt_ccy,
        base_currency=base_ccy,
        tax_regime=tax_regime,
        statement_period=statement_period,
        opening_balance=q2(opening),
        closing_balance=q2(closing),
        rows=rows,
        extraction_notes=notes,
        raw_text_preview="\n".join(lines[:30]),
    )


def parse_csv_statement(
    csv_text: str,
    *,
    bank_hint: str = "CSV Import",
    currency_hint: str = "USD",
    base_currency_hint: str = "",
    account_type_hint: str = "bank_account",
    tax_regime_hint: str = "",
) -> ParsedStatement:
    """Parse standard bank CSV exports (Date, Description, Debit, Credit, Amount, Balance)."""
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    if not reader.fieldnames:
        raise ValueError("CSV file has no header row.")

    headers_lower = {h.lower().strip(): h for h in reader.fieldnames}
    date_col = next((headers_lower[k] for k in headers_lower if "date" in k), None)
    desc_col = next((headers_lower[k] for k in headers_lower if any(w in k for w in ("desc", "memo", "payee", "narration", "details"))), None)
    debit_col = next((headers_lower[k] for k in headers_lower if any(w in k for w in ("debit", "withdraw", "out", "spent"))), None)
    credit_col = next((headers_lower[k] for k in headers_lower if any(w in k for w in ("credit", "deposit", "received"))), None)
    amt_col = next((headers_lower[k] for k in headers_lower if "amount" in k), None)
    bal_col = next((headers_lower[k] for k in headers_lower if "balance" in k), None)

    if not date_col:
        raise ValueError("CSV must contain a Date column.")

    stmt_ccy = (currency_hint or "USD").upper()
    base_ccy = (base_currency_hint or stmt_ccy).upper()
    tax_regime = tax_regime_hint or CURRENCY_DEFAULT_TAX.get(stmt_ccy, "US_NONE")
    rows: list[TransactionRow] = []

    for row in reader:
        raw_date = (row.get(date_col) or "").strip()
        if not raw_date:
            continue
        iso_date, _ = _parse_date_prefix(raw_date, datetime.now().year)
        iso_date = iso_date or raw_date
        desc = (row.get(desc_col) or "Transaction").strip() if desc_col else "Transaction"
        debit = ZERO
        credit = ZERO
        if debit_col or credit_col:
            debit = abs(parse_decimal(row.get(debit_col) if debit_col else "0"))
            credit = abs(parse_decimal(row.get(credit_col) if credit_col else "0"))
        elif amt_col:
            amt = parse_decimal(row.get(amt_col))
            if amt < ZERO:
                debit = abs(amt)
            else:
                credit = amt
        bal = parse_decimal(row.get(bal_col)) if bal_col and (row.get(bal_col) or "").strip() else None

        is_credit = credit > ZERO and debit == ZERO
        tax_code, category, account_code, is_fee = infer_tax_and_category(desc, is_credit, tax_regime)
        rows.append(
            TransactionRow(
                id=f"tx_{uuid.uuid4().hex[:8]}",
                row_index=len(rows) + 1,
                date=iso_date,
                payee=_clean_payee(desc),
                description=desc,
                debit=q2(debit),
                credit=q2(credit),
                stated_balance=q2(bal) if bal is not None else None,
                tax_code=tax_code,
                account_code=account_code,
                category=category,
                is_fee_or_fx=is_fee,
            )
        )

    opening = ZERO
    closing = ZERO
    if rows and rows[0].stated_balance is not None:
        opening = q2(rows[0].stated_balance - rows[0].credit + rows[0].debit)
    if rows and rows[-1].stated_balance is not None:
        closing = rows[-1].stated_balance
    else:
        closing = q2(opening + sum((r.credit for r in rows), ZERO) - sum((r.debit for r in rows), ZERO))

    return ParsedStatement(
        bank_name=bank_hint or "CSV Bank Export",
        account_name=f"{bank_hint or 'CSV Import'} ({stmt_ccy})",
        account_number_masked="****CSV",
        account_type=account_type_hint or "bank_account",
        statement_currency=stmt_ccy,
        base_currency=base_ccy,
        tax_regime=tax_regime,
        statement_period="",
        opening_balance=opening,
        closing_balance=closing,
        rows=rows,
        extraction_notes=["Parsed deterministically from CSV upload."],
    )
