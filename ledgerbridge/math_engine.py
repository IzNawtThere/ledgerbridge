"""100% deterministic Decimal accounting & mathematical verification engine.

AI / PDF extractors produce structured candidate rows; this module owns EVERY
balance calculation, running-balance continuity check, multi-currency FX conversion,
GST/VAT tax split, and cryptographic SHA-256 balance-proof stamp.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from .models import BalanceProofResult, RowVerification, TaxRegimeSpec, TransactionRow

TWO_DP = Decimal("0.01")
FOUR_DP = Decimal("0.0001")
ZERO = Decimal("0")
HUNDRED = Decimal("100")

TAX_REGIMES: dict[str, TaxRegimeSpec] = {
    "SG_GST": TaxRegimeSpec(
        regime_id="SG_GST",
        label="Singapore GST (9%)",
        default_expense_code="TX",
        codes={
            "TX": {"label": "TX · Standard-Rated 9% GST", "rate_pct": "9", "xero_tax": "TX"},
            "ZP": {"label": "ZP · Zero-Rated 0%", "rate_pct": "0", "xero_tax": "ZP"},
            "ES": {"label": "ES · Exempt (Bank/FX)", "rate_pct": "0", "xero_tax": "ES"},
            "OP": {"label": "OP · Out-of-Scope (Transfer/Payroll)", "rate_pct": "0", "xero_tax": "OP"},
            "BL": {"label": "BL · Disallowed Input Tax", "rate_pct": "0", "xero_tax": "BL"},
            "NONE": {"label": "No GST Split", "rate_pct": "0", "xero_tax": "No GST"},
        },
    ),
    "MY_SST": TaxRegimeSpec(
        regime_id="MY_SST",
        label="Malaysia SST (8% / 6%)",
        default_expense_code="ST8",
        codes={
            "ST8": {"label": "ST8 · Service Tax 8%", "rate_pct": "8", "xero_tax": "Service Tax 8%"},
            "ST6": {"label": "ST6 · Service Tax 6% (F&B/Telco)", "rate_pct": "6", "xero_tax": "Service Tax 6%"},
            "EX": {"label": "EX · Exempt / Out-of-Scope", "rate_pct": "0", "xero_tax": "Tax Exempt"},
            "NONE": {"label": "No SST Split", "rate_pct": "0", "xero_tax": "Tax Exempt"},
        },
    ),
    "UK_VAT": TaxRegimeSpec(
        regime_id="UK_VAT",
        label="UK VAT (20% / 5%)",
        default_expense_code="VAT20",
        codes={
            "VAT20": {"label": "VAT20 · Standard 20% VAT", "rate_pct": "20", "xero_tax": "20% (VAT on Expenses)"},
            "VAT5": {"label": "VAT5 · Reduced 5% VAT", "rate_pct": "5", "xero_tax": "5% (VAT on Expenses)"},
            "ZERO": {"label": "ZERO · Zero Rated 0%", "rate_pct": "0", "xero_tax": "Zero Rated Expenses"},
            "EXEMPT": {"label": "EXEMPT · Exempt / Financial", "rate_pct": "0", "xero_tax": "Exempt Expenses"},
            "NONE": {"label": "No VAT", "rate_pct": "0", "xero_tax": "No VAT"},
        },
    ),
    "AU_GST": TaxRegimeSpec(
        regime_id="AU_GST",
        label="Australia GST (10%)",
        default_expense_code="GST10",
        codes={
            "GST10": {"label": "GST10 · GST on Expenses 10%", "rate_pct": "10", "xero_tax": "GST on Expenses"},
            "GSTFREE": {"label": "GSTFREE · GST Free 0%", "rate_pct": "0", "xero_tax": "GST Free Expenses"},
            "BASEXCL": {"label": "BASEXCL · BAS Excluded", "rate_pct": "0", "xero_tax": "BAS Excluded"},
            "NONE": {"label": "No GST", "rate_pct": "0", "xero_tax": "BAS Excluded"},
        },
    ),
    "US_NONE": TaxRegimeSpec(
        regime_id="US_NONE",
        label="United States (Tax Exempt / Sales Tax)",
        default_expense_code="DEDUCT",
        codes={
            "DEDUCT": {"label": "Deductible Business Expense", "rate_pct": "0", "xero_tax": "Tax Exempt"},
            "NONTAX": {"label": "Transfer / Owner Draw / Card Payment", "rate_pct": "0", "xero_tax": "Tax Exempt"},
            "NONE": {"label": "Tax Exempt", "rate_pct": "0", "xero_tax": "Tax Exempt"},
        },
    ),
}


def q2(value: Decimal) -> Decimal:
    return value.quantize(TWO_DP, rounding=ROUND_HALF_UP)


def q4(value: Decimal) -> Decimal:
    return value.quantize(FOUR_DP, rounding=ROUND_HALF_UP)


def parse_decimal(raw: Any, default: str = "0.00") -> Decimal:
    if isinstance(raw, Decimal):
        return raw
    if raw is None:
        return Decimal(default)
    text = str(raw).strip()
    if not text:
        return Decimal(default)
    negative_paren = text.startswith("(") and text.endswith(")")
    if negative_paren:
        text = text[1:-1]
    cleaned = re.sub(r"[^0-9.\-]", "", text)
    if cleaned in {"", "-", ".", "-."}:
        return Decimal(default)
    try:
        val = Decimal(cleaned)
    except InvalidOperation:
        return Decimal(default)
    return -val if negative_paren else val


def get_tax_regime(regime_id: str) -> TaxRegimeSpec:
    return TAX_REGIMES.get((regime_id or "SG_GST").upper(), TAX_REGIMES["SG_GST"])


def resolve_tax_rate_pct(regime_id: str, tax_code: str, explicit_rate: Decimal | None = None) -> Decimal:
    regime = get_tax_regime(regime_id)
    code_upper = (tax_code or "NONE").upper()
    if code_upper in regime.codes:
        return Decimal(regime.codes[code_upper]["rate_pct"])
    if explicit_rate is not None and explicit_rate >= ZERO:
        return explicit_rate
    return ZERO


def xero_tax_label(regime_id: str, tax_code: str) -> str:
    regime = get_tax_regime(regime_id)
    code_upper = (tax_code or "NONE").upper()
    if code_upper in regime.codes:
        return regime.codes[code_upper]["xero_tax"]
    return "Tax Exempt"


def infer_tax_and_category(
    description: str,
    is_credit: bool,
    regime_id: str,
) -> tuple[str, str, str, bool]:
    """Infer deterministic initial tax code, Xero/QBO category, account code, and fee/FX flag."""
    desc = (description or "").lower()
    regime = get_tax_regime(regime_id)

    if any(k in desc for k in ("bank fee", "wire fee", "fx fee", "foreign exchange fee", "annual fee", "service charge", "interest")):
        exempt_code = (
            "ES" if regime.regime_id == "SG_GST"
            else "EXEMPT" if regime.regime_id == "UK_VAT"
            else "GSTFREE" if regime.regime_id == "AU_GST"
            else "EX" if regime.regime_id == "MY_SST"
            else "DEDUCT"
        )
        return exempt_code, "Bank Fees & FX Charges", "404", True

    if any(k in desc for k in ("transfer", "giro payment", "card payment", "autopay", "internal sweep", "payroll", "salary", "payout", "stripe payout", "settlement")):
        out_code = (
            "OP" if regime.regime_id == "SG_GST"
            else "BASEXCL" if regime.regime_id == "AU_GST"
            else "ZERO" if regime.regime_id == "UK_VAT"
            else "EX" if regime.regime_id == "MY_SST"
            else "NONTAX"
        )
        cat = "Customer Receipts / Payouts" if is_credit else "Transfers & Card Settlements"
        acct = "200" if is_credit else "880"
        return out_code, cat, acct, False

    if is_credit:
        if any(k in desc for k in ("refund", "rebate", "cashback")):
            return "NONE", "Refunds & Rebates", "429", False
        out_code = "OP" if regime.regime_id == "SG_GST" else "NONE"
        return out_code, "Sales & Customer Deposits", "200", False

    # Outgoing operating expense
    if any(k in desc for k in ("aws", "google cloud", "openai", "anthropic", "figma", "slack", "notion", "vercel", "cloudflare", "xero", "adobe", "microsoft")):
        return regime.default_expense_code, "Software & Cloud Subscriptions", "463", False
    if any(k in desc for k in ("singapore airlines", "grab", "uber", "hotel", "marriott", "flight", "emirates", "qantas", "british airways")):
        return regime.default_expense_code, "Travel & Transport", "493", False
    if any(k in desc for k in ("singtel", "starhub", "telstra", "bt ", "verizon", "internet", "maxis")):
        code = "ST6" if regime.regime_id == "MY_SST" else regime.default_expense_code
        return code, "Telephone & Internet", "489", False
    if any(k in desc for k in ("gst", "vat", "tax incl", "incl gst")):
        return regime.default_expense_code, "General Operating Expenses", "429", False

    return regime.default_expense_code, "General Operating Expenses", "429", False


def split_inclusive_tax(gross_amount: Decimal, tax_rate_pct: Decimal) -> tuple[Decimal, Decimal]:
    """Split a tax-inclusive gross amount into exact (net, tax) pennies so net + tax == gross."""
    gross = q2(abs(gross_amount))
    if gross == ZERO or tax_rate_pct <= ZERO:
        return gross, ZERO
    rate = tax_rate_pct / HUNDRED
    tax = q2((gross * rate) / (Decimal("1") + rate))
    net = q2(gross - tax)
    return net, tax


def compute_proof_hash(
    bank_name: str,
    account_type: str,
    statement_currency: str,
    opening_balance: Decimal,
    total_credits: Decimal,
    total_debits: Decimal,
    computed_closing: Decimal,
    stated_closing: Decimal,
    discrepancy: Decimal,
    rows: list[TransactionRow],
) -> str:
    canonical = {
        "bank_name": bank_name,
        "account_type": account_type,
        "statement_currency": statement_currency,
        "opening_balance": f"{q2(opening_balance):.2f}",
        "total_credits": f"{q2(total_credits):.2f}",
        "total_debits": f"{q2(total_debits):.2f}",
        "computed_closing": f"{q2(computed_closing):.2f}",
        "stated_closing": f"{q2(stated_closing):.2f}",
        "discrepancy": f"{q2(discrepancy):.2f}",
        "rows": [
            [
                r.row_index,
                r.date,
                r.payee,
                f"{q2(r.debit):.2f}",
                f"{q2(r.credit):.2f}",
                f"{q2(r.stated_balance):.2f}" if r.stated_balance is not None else "",
            ]
            for r in rows
        ],
    }
    encoded = json.dumps(canonical, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def verify_statement_balance(
    *,
    bank_name: str,
    account_type: str,
    statement_currency: str,
    base_currency: str,
    fx_rate_statement_to_base: Decimal,
    tax_regime: str,
    opening_balance: Decimal,
    stated_closing: Decimal,
    rows: list[TransactionRow],
    tolerance: Decimal = Decimal("0.00"),
) -> BalanceProofResult:
    """Verify opening + credits - debits == closing to $0.01 and check row continuity.

    Sign convention for `opening_balance` & `stated_closing`:
    - Bank accounts: positive asset balance (e.g. +28,640.50).
    - Corporate credit cards: signed ledger position (`-2,400.00` means $2,400.00 owed),
      so credits (payments/refunds) reduce liability toward 0 and debits (new charges)
      make the balance more negative. Both the signed ledger formula and the cardholder
      liability formula (`Previous Balance + Charges - Payments = New Balance`) are emitted.
    """
    opening = q2(opening_balance)
    closing = q2(stated_closing)
    fx_stmt_to_base = fx_rate_statement_to_base if fx_rate_statement_to_base > ZERO else Decimal("1")

    total_credits = ZERO
    total_debits = ZERO
    base_total_credits = ZERO
    base_total_debits = ZERO
    total_tax_reclaimable = ZERO
    total_net_taxable = ZERO

    running_balance = opening
    rows_with_running = 0
    rows_continuity_passed = 0
    first_break_row_index: int | None = None
    warnings: list[str] = []
    row_checks: list[RowVerification] = []

    for idx, row in enumerate(rows, start=1):
        row.row_index = idx
        debit = q2(max(ZERO, row.debit))
        credit = q2(max(ZERO, row.credit))
        row.debit = debit
        row.credit = credit

        total_credits += credit
        total_debits += debit
        running_balance = q2(running_balance + credit - debit)

        continuity_ok = True
        balance_diff = ZERO
        expected_running_for_row = running_balance
        if row.stated_balance is not None:
            rows_with_running += 1
            stated_row_bal = q2(row.stated_balance)
            balance_diff = q2(stated_row_bal - expected_running_for_row)
            if abs(balance_diff) <= tolerance:
                rows_continuity_passed += 1
            else:
                continuity_ok = False
                if first_break_row_index is None:
                    first_break_row_index = idx
                warnings.append(
                    f"Row {idx} ({row.date} {row.payee[:28]}): running balance expected "
                    f"{expected_running_for_row:.2f} vs stated {stated_row_bal:.2f} (diff {balance_diff:+.2f})."
                )
                # Re-anchor running tracker to stated balance so subsequent single-row glitches
                # do not cascade false positives across every remaining row.
                running_balance = stated_row_bal

        base_debit = q2(debit * fx_stmt_to_base)
        base_credit = q2(credit * fx_stmt_to_base)
        base_signed = q2(base_credit - base_debit)
        base_total_credits += base_credit
        base_total_debits += base_debit

        eff_rate = resolve_tax_rate_pct(tax_regime, row.tax_code, row.tax_rate_pct)
        row.tax_rate_pct = eff_rate
        gross_abs = base_debit if base_debit > ZERO else base_credit
        net_amt, tax_amt = split_inclusive_tax(gross_abs, eff_rate)
        if base_debit > ZERO and tax_amt > ZERO:
            total_tax_reclaimable += tax_amt
            total_net_taxable += net_amt

        row_checks.append(
            RowVerification(
                row_id=row.id,
                row_index=idx,
                date=row.date,
                expected_running_balance=expected_running_for_row if row.stated_balance is not None else None,
                stated_balance=q2(row.stated_balance) if row.stated_balance is not None else None,
                balance_diff=balance_diff,
                continuity_ok=continuity_ok,
                base_debit=base_debit,
                base_credit=base_credit,
                base_signed_amount=base_signed,
                tax_net_amount=net_amt,
                tax_amount=tax_amt,
                tax_gross_amount=gross_abs,
            )
        )

    total_credits = q2(total_credits)
    total_debits = q2(total_debits)
    computed_closing = q2(opening + total_credits - total_debits)
    discrepancy = q2(closing - computed_closing)

    if abs(discrepancy) > tolerance:
        warnings.insert(
            0,
            f"Statement total mismatch: Opening ({opening:.2f}) + Credits ({total_credits:.2f}) "
            f"- Debits ({total_debits:.2f}) = {computed_closing:.2f}, vs Stated Closing {closing:.2f} "
            f"(discrepancy {discrepancy:+.2f}).",
        )

    verified = abs(discrepancy) <= tolerance and (
        rows_with_running == 0 or rows_continuity_passed == rows_with_running
    )

    equation_display = (
        f"{statement_currency} {opening:,.2f} + {total_credits:,.2f} - {total_debits:,.2f} = {computed_closing:,.2f}"
    )
    if account_type == "corporate_card":
        prev_owed = q2(-opening)
        new_owed = q2(-computed_closing)
        card_liability_equation = (
            f"Prev Balance {statement_currency} {prev_owed:,.2f} + Charges {total_debits:,.2f} "
            f"- Payments {total_credits:,.2f} = New Balance {statement_currency} {new_owed:,.2f}"
        )
    else:
        card_liability_equation = ""

    proof_hash = compute_proof_hash(
        bank_name=bank_name,
        account_type=account_type,
        statement_currency=statement_currency,
        opening_balance=opening,
        total_credits=total_credits,
        total_debits=total_debits,
        computed_closing=computed_closing,
        stated_closing=closing,
        discrepancy=discrepancy,
        rows=rows,
    )

    return BalanceProofResult(
        verified=verified,
        account_type=account_type,
        statement_currency=statement_currency,
        base_currency=base_currency,
        fx_rate_statement_to_base=fx_stmt_to_base,
        tax_regime=get_tax_regime(tax_regime).regime_id,
        opening_balance=opening,
        total_credits=total_credits,
        total_debits=total_debits,
        computed_closing=computed_closing,
        stated_closing=closing,
        discrepancy=discrepancy,
        equation_display=equation_display,
        card_liability_equation=card_liability_equation,
        row_count=len(rows),
        rows_with_running_balance=rows_with_running,
        rows_continuity_passed=rows_continuity_passed,
        first_break_row_index=first_break_row_index,
        base_total_credits=q2(base_total_credits),
        base_total_debits=q2(base_total_debits),
        total_tax_reclaimable=q2(total_tax_reclaimable),
        total_net_taxable=q2(total_net_taxable),
        proof_hash=proof_hash,
        verified_at_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        warnings=warnings,
        row_checks=row_checks,
    )
