"""Built-in multi-bank sample statements and real PDF statement generator."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .pdf_parser import build_simple_pdf

SAMPLE_STATEMENTS: dict[str, dict[str, Any]] = {
    "dbs-sg": {
        "sample_id": "dbs-sg",
        "label": "DBS Business Multi-Currency (SGD + USD FX + 9% GST)",
        "bank_name": "DBS Bank",
        "account_name": "DBS Business Account",
        "account_number_masked": "003-918442-1",
        "account_type": "bank_account",
        "statement_currency": "SGD",
        "base_currency": "SGD",
        "fx_rate_statement_to_base": "1",
        "tax_regime": "SG_GST",
        "statement_period": "01 Nov 2026 - 30 Nov 2026",
        "opening_balance": "28640.50",
        "closing_balance": "35339.49",
        "rows": [
            {
                "date": "2026-11-02",
                "payee": "STRIPE SG PAYOUT",
                "description": "STRIPE SG PAYOUT SETTLEMENT REF ST-8841",
                "reference": "ST-8841",
                "debit": "0.00",
                "credit": "14250.00",
                "stated_balance": "42890.50",
                "tax_code": "OP",
                "account_code": "200",
                "category": "Customer Receipts / Payouts",
            },
            {
                "date": "2026-11-04",
                "payee": "AMAZON WEB SERVICES",
                "description": "AMAZON WEB SERVICES EMEA (USD 149.00 @ 1.3450)",
                "reference": "AWS-1104",
                "debit": "200.41",
                "credit": "0.00",
                "stated_balance": "42690.09",
                "original_currency": "USD",
                "original_amount": "149.00",
                "fx_rate_to_statement": "1.3450",
                "tax_code": "TX",
                "account_code": "463",
                "category": "Software & Cloud Subscriptions",
            },
            {
                "date": "2026-11-05",
                "payee": "SINGTEL ENTERPRISE",
                "description": "SINGTEL ENTERPRISE FIBRE INCL 9% GST",
                "reference": "SGT-5510",
                "debit": "218.00",
                "credit": "0.00",
                "stated_balance": "42472.09",
                "tax_code": "TX",
                "account_code": "489",
                "category": "Telephone & Internet",
            },
            {
                "date": "2026-11-08",
                "payee": "XERO ASIA PACIFIC",
                "description": "XERO ASIA PACIFIC PTE LTD SUBSCRIPTION",
                "reference": "XERO-1108",
                "debit": "87.20",
                "credit": "0.00",
                "stated_balance": "42384.89",
                "tax_code": "TX",
                "account_code": "463",
                "category": "Software & Cloud Subscriptions",
            },
            {
                "date": "2026-11-11",
                "payee": "FAST RECEIPT INV-2026-104",
                "description": "FAST RECEIPT INV-2026-104 CLIENT RETAINER",
                "reference": "INV-2026-104",
                "debit": "0.00",
                "credit": "5450.00",
                "stated_balance": "47834.89",
                "tax_code": "OP",
                "account_code": "200",
                "category": "Sales & Customer Deposits",
            },
            {
                "date": "2026-11-15",
                "payee": "GRAB HOLDINGS BUSINESS",
                "description": "GRAB HOLDINGS BUSINESS TRANSPORT SG",
                "reference": "GRB-9921",
                "debit": "65.40",
                "credit": "0.00",
                "stated_balance": "47769.49",
                "tax_code": "TX",
                "account_code": "493",
                "category": "Travel & Transport",
            },
            {
                "date": "2026-11-19",
                "payee": "DBS IDEAL WIRE FEE",
                "description": "DBS IDEAL TELEGRAPHIC WIRE FEE",
                "reference": "FEE-1119",
                "debit": "30.00",
                "credit": "0.00",
                "stated_balance": "47739.49",
                "tax_code": "ES",
                "account_code": "404",
                "category": "Bank Fees & FX Charges",
                "is_fee_or_fx": True,
            },
            {
                "date": "2026-11-25",
                "payee": "PAYROLL GIRO NOVEMBER",
                "description": "PAYROLL GIRO NOVEMBER RUN",
                "reference": "PAY-2611",
                "debit": "12400.00",
                "credit": "0.00",
                "stated_balance": "35339.49",
                "tax_code": "OP",
                "account_code": "477",
                "category": "Payroll & Wages",
            },
        ],
    },
    "mercury-us": {
        "sample_id": "mercury-us",
        "label": "Mercury Checking & Treasury (USD)",
        "bank_name": "Mercury",
        "account_name": "Mercury Operating Checking",
        "account_number_masked": "****8821",
        "account_type": "bank_account",
        "statement_currency": "USD",
        "base_currency": "USD",
        "fx_rate_statement_to_base": "1",
        "tax_regime": "US_NONE",
        "statement_period": "Nov 1, 2026 - Nov 30, 2026",
        "opening_balance": "112500.00",
        "closing_balance": "127644.75",
        "rows": [
            {
                "date": "2026-11-01",
                "payee": "STRIPE TRANSFER",
                "description": "STRIPE TRANSFER PAYOUT ACH 90128",
                "reference": "ACH-90128",
                "debit": "0.00",
                "credit": "28400.00",
                "stated_balance": "140900.00",
                "tax_code": "NONTAX",
                "account_code": "200",
                "category": "Customer Receipts / Payouts",
            },
            {
                "date": "2026-11-03",
                "payee": "ANTHROPIC API",
                "description": "ANTHROPIC API CONSOLE SAN FRANCISCO",
                "reference": "CRD-1103",
                "debit": "184.50",
                "credit": "0.00",
                "stated_balance": "140715.50",
                "tax_code": "DEDUCT",
                "account_code": "463",
                "category": "Software & Cloud Subscriptions",
            },
            {
                "date": "2026-11-07",
                "payee": "CLOUDFLARE INC",
                "description": "CLOUDFLARE INC PRO PLAN",
                "reference": "CRD-1107",
                "debit": "250.00",
                "credit": "0.00",
                "stated_balance": "140465.50",
                "tax_code": "DEDUCT",
                "account_code": "463",
                "category": "Software & Cloud Subscriptions",
            },
            {
                "date": "2026-11-12",
                "payee": "GUSTO PAYROLL",
                "description": "GUSTO PAYROLL DEBIT RUN 2026-11",
                "reference": "GUS-1112",
                "debit": "18200.00",
                "credit": "0.00",
                "stated_balance": "122265.50",
                "tax_code": "DEDUCT",
                "account_code": "477",
                "category": "Payroll & Wages",
            },
            {
                "date": "2026-11-18",
                "payee": "ACME CORP",
                "description": "ACH DEPOSIT ACME CORP ANNUAL LICENSE",
                "reference": "ACH-44210",
                "debit": "0.00",
                "credit": "9500.00",
                "stated_balance": "131765.50",
                "tax_code": "NONTAX",
                "account_code": "200",
                "category": "Sales & Customer Deposits",
            },
            {
                "date": "2026-11-26",
                "payee": "MERCURY IO CARD",
                "description": "MERCURY IO AUTOPAY STATEMENT SETTLEMENT",
                "reference": "IO-1126",
                "debit": "4120.75",
                "credit": "0.00",
                "stated_balance": "127644.75",
                "tax_code": "NONTAX",
                "account_code": "880",
                "category": "Transfers & Card Settlements",
            },
        ],
    },
    "amex-sg": {
        "sample_id": "amex-sg",
        "label": "American Express Corporate Card (SGD + USD FX + 9% GST)",
        "bank_name": "American Express Corporate",
        "account_name": "Amex Corporate Platinum SG",
        "account_number_masked": "3742-880104-11009",
        "account_type": "corporate_card",
        "statement_currency": "SGD",
        "base_currency": "SGD",
        "fx_rate_statement_to_base": "1",
        "tax_regime": "SG_GST",
        "statement_period": "01 Nov 2026 - 30 Nov 2026",
        "opening_balance": "-2400.00",
        "closing_balance": "-2556.98",
        "rows": [
            {
                "date": "2026-11-04",
                "payee": "GIRO PAYMENT RECEIVED",
                "description": "GIRO PAYMENT RECEIVED - THANK YOU",
                "reference": "PAY-0411",
                "debit": "0.00",
                "credit": "2400.00",
                "stated_balance": None,
                "tax_code": "OP",
                "account_code": "880",
                "category": "Transfers & Card Settlements",
            },
            {
                "date": "2026-11-06",
                "payee": "SINGAPORE AIRLINES",
                "description": "SINGAPORE AIRLINES SIN-SYD CORPORATE FARE",
                "reference": "SIA-6192",
                "debit": "1840.20",
                "credit": "0.00",
                "stated_balance": None,
                "tax_code": "ZP",
                "account_code": "493",
                "category": "Travel & Transport",
            },
            {
                "date": "2026-11-10",
                "payee": "FIGMA INC",
                "description": "FIGMA SAN FRANCISCO (USD 45.00 @ 1.3480)",
                "reference": "FIG-1110",
                "debit": "60.66",
                "credit": "0.00",
                "stated_balance": None,
                "original_currency": "USD",
                "original_amount": "45.00",
                "fx_rate_to_statement": "1.3480",
                "tax_code": "TX",
                "account_code": "463",
                "category": "Software & Cloud Subscriptions",
            },
            {
                "date": "2026-11-14",
                "payee": "AMEX FX FEE",
                "description": "AMEX FOREIGN CURRENCY CONVERSION FEE",
                "reference": "FX-1114",
                "debit": "2.12",
                "credit": "0.00",
                "stated_balance": None,
                "tax_code": "ES",
                "account_code": "404",
                "category": "Bank Fees & FX Charges",
                "is_fee_or_fx": True,
            },
            {
                "date": "2026-11-20",
                "payee": "MARRIOTT TANG PLAZA",
                "description": "MARRIOTT TANG PLAZA SINGAPORE INCL 9% GST",
                "reference": "MAR-8812",
                "debit": "654.00",
                "credit": "0.00",
                "stated_balance": None,
                "tax_code": "TX",
                "account_code": "493",
                "category": "Travel & Transport",
            },
        ],
    },
    "wise-eu": {
        "sample_id": "wise-eu",
        "label": "Wise Business Multi-Currency (EUR → SGD Base + 20% VAT)",
        "bank_name": "Wise Business",
        "account_name": "Wise EUR Balance",
        "account_number_masked": "BE68 9670 **** 1290",
        "account_type": "bank_account",
        "statement_currency": "EUR",
        "base_currency": "SGD",
        "fx_rate_statement_to_base": "1.4350",
        "tax_regime": "UK_VAT",
        "statement_period": "01 Nov 2026 - 30 Nov 2026",
        "opening_balance": "18420.00",
        "closing_balance": "24241.40",
        "rows": [
            {
                "date": "2026-11-02",
                "payee": "BERLIN GMBH",
                "description": "SEPA INVOICE #884 - BERLIN GMBH",
                "reference": "SEPA-884",
                "debit": "0.00",
                "credit": "6200.00",
                "stated_balance": "24620.00",
                "tax_code": "ZERO",
                "account_code": "200",
                "category": "Sales & Customer Deposits",
            },
            {
                "date": "2026-11-09",
                "payee": "HETZNER ONLINE GMBH",
                "description": "HETZNER ONLINE GMBH DEDICATED SERVERS",
                "reference": "HTZ-1109",
                "debit": "144.00",
                "credit": "0.00",
                "stated_balance": "24476.00",
                "tax_code": "VAT20",
                "account_code": "463",
                "category": "Software & Cloud Subscriptions",
            },
            {
                "date": "2026-11-14",
                "payee": "WISE CONVERSION FEE",
                "description": "WISE FX CONVERSION FEE",
                "reference": "WISE-FEE",
                "debit": "18.60",
                "credit": "0.00",
                "stated_balance": "24457.40",
                "tax_code": "EXEMPT",
                "account_code": "404",
                "category": "Bank Fees & FX Charges",
                "is_fee_or_fx": True,
            },
            {
                "date": "2026-11-22",
                "payee": "DEUTSCHE BAHN",
                "description": "DEUTSCHE BAHN BUSINESS RAIL",
                "reference": "DB-1122",
                "debit": "216.00",
                "credit": "0.00",
                "stated_balance": "24241.40",
                "tax_code": "VAT20",
                "account_code": "493",
                "category": "Travel & Transport",
            },
        ],
    },
}


def get_sample_list() -> list[dict[str, str]]:
    return [
        {
            "sample_id": s["sample_id"],
            "label": s["label"],
            "bank_name": s["bank_name"],
            "statement_currency": s["statement_currency"],
            "account_type": s["account_type"],
        }
        for s in SAMPLE_STATEMENTS.values()
    ]


def generate_sample_pdf_bytes(sample_id: str) -> tuple[str, bytes]:
    """Render any built-in sample statement as a realistic downloadable PDF document."""
    if sample_id not in SAMPLE_STATEMENTS:
        raise ValueError(f"Unknown sample ID: {sample_id}")
    s = SAMPLE_STATEMENTS[sample_id]
    ccy = s["statement_currency"]
    is_card = s["account_type"] == "corporate_card"

    lines: list[str] = [
        f"{s['bank_name'].upper()} - ELECTRONIC STATEMENT",
        f"Account Name: {s['account_name']}",
        f"Account Number: {s['account_number_masked']}",
        f"Currency: {ccy}   Statement Period: {s['statement_period']}",
        "-" * 92,
    ]
    if is_card:
        prev_owed = abs(Decimal(s["opening_balance"]))
        new_owed = abs(Decimal(s["closing_balance"]))
        lines.append(f"Previous Balance: {ccy} {prev_owed:,.2f}")
        lines.append(f"New Balance:      {ccy} {new_owed:,.2f}")
        lines.append("-" * 92)
        lines.append(f"{'Date':<12} {'Description':<48} {'Amount':>16}")
        lines.append("-" * 92)
        for r in s["rows"]:
            cred = Decimal(r["credit"])
            deb = Decimal(r["debit"])
            amt_str = f"{cred:,.2f} CR" if cred > 0 else f"{deb:,.2f}"
            lines.append(f"{r['date']:<12} {r['description'][:46]:<48} {amt_str:>16}")
    else:
        open_val = Decimal(s["opening_balance"])
        close_val = Decimal(s["closing_balance"])
        lines.append(f"Opening Balance: {ccy} {open_val:,.2f}")
        lines.append(f"Closing Balance: {ccy} {close_val:,.2f}")
        lines.append("-" * 104)
        lines.append(f"{'Date':<12} {'Description':<52} {'Debit':>12} {'Credit':>12} {'Balance':>13}")
        lines.append("-" * 104)
        for r in s["rows"]:
            deb = Decimal(r["debit"])
            cred = Decimal(r["credit"])
            bal = Decimal(r["stated_balance"])
            deb_s = f"{deb:,.2f}" if deb > 0 else ""
            cred_s = f"{cred:,.2f}" if cred > 0 else ""
            lines.append(
                f"{r['date']:<12} {r['description'][:50]:<52} {deb_s:>12} {cred_s:>12} {bal:>13,.2f}"
            )
    lines.append("-" * 92)
    lines.append(f"End of {s['bank_name']} Statement")

    pdf_bytes = build_simple_pdf([lines], title=f"{s['bank_name']} Statement ({ccy})")
    return f"ledgerbridge_sample_{sample_id}.pdf", pdf_bytes
