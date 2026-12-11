"""Typed financial data models for LedgerBridge."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any


@dataclass
class TransactionRow:
    """Normalized bank or corporate card statement line item."""

    id: str
    row_index: int
    date: str  # ISO YYYY-MM-DD
    payee: str
    description: str
    reference: str = ""
    debit: Decimal = Decimal("0.00")
    credit: Decimal = Decimal("0.00")
    stated_balance: Decimal | None = None
    original_currency: str = ""
    original_amount: Decimal | None = None
    fx_rate_to_statement: Decimal = Decimal("1")
    tax_code: str = "NONE"
    tax_rate_pct: Decimal = Decimal("0")
    account_code: str = ""
    category: str = ""
    is_fee_or_fx: bool = False
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "row_index": self.row_index,
            "date": self.date,
            "payee": self.payee,
            "description": self.description,
            "reference": self.reference,
            "debit": f"{self.debit:.2f}",
            "credit": f"{self.credit:.2f}",
            "stated_balance": f"{self.stated_balance:.2f}" if self.stated_balance is not None else None,
            "original_currency": self.original_currency,
            "original_amount": f"{self.original_amount:.2f}" if self.original_amount is not None else None,
            "fx_rate_to_statement": str(self.fx_rate_to_statement),
            "tax_code": self.tax_code,
            "tax_rate_pct": str(self.tax_rate_pct),
            "account_code": self.account_code,
            "category": self.category,
            "is_fee_or_fx": self.is_fee_or_fx,
            "notes": self.notes,
        }


@dataclass
class TaxRegimeSpec:
    """Tax code presets per country/jurisdiction."""

    regime_id: str
    label: str
    default_expense_code: str
    codes: dict[str, dict[str, str]]  # code -> {"label": ..., "rate_pct": ..., "xero_tax": ...}


@dataclass
class RowVerification:
    row_id: str
    row_index: int
    date: str
    expected_running_balance: Decimal | None
    stated_balance: Decimal | None
    balance_diff: Decimal
    continuity_ok: bool
    base_debit: Decimal
    base_credit: Decimal
    base_signed_amount: Decimal
    tax_net_amount: Decimal
    tax_amount: Decimal
    tax_gross_amount: Decimal

    def to_dict(self) -> dict[str, Any]:
        return {
            "row_id": self.row_id,
            "row_index": self.row_index,
            "date": self.date,
            "expected_running_balance": (
                f"{self.expected_running_balance:.2f}"
                if self.expected_running_balance is not None
                else None
            ),
            "stated_balance": f"{self.stated_balance:.2f}" if self.stated_balance is not None else None,
            "balance_diff": f"{self.balance_diff:.2f}",
            "continuity_ok": self.continuity_ok,
            "base_debit": f"{self.base_debit:.2f}",
            "base_credit": f"{self.base_credit:.2f}",
            "base_signed_amount": f"{self.base_signed_amount:.2f}",
            "tax_net_amount": f"{self.tax_net_amount:.2f}",
            "tax_amount": f"{self.tax_amount:.2f}",
            "tax_gross_amount": f"{self.tax_gross_amount:.2f}",
        }


@dataclass
class BalanceProofResult:
    """Deterministic mathematical verification proof stamp for a statement."""

    verified: bool
    account_type: str  # "bank_account" | "corporate_card"
    statement_currency: str
    base_currency: str
    fx_rate_statement_to_base: Decimal
    tax_regime: str
    opening_balance: Decimal
    total_credits: Decimal
    total_debits: Decimal
    computed_closing: Decimal
    stated_closing: Decimal
    discrepancy: Decimal
    equation_display: str
    card_liability_equation: str
    row_count: int
    rows_with_running_balance: int
    rows_continuity_passed: int
    first_break_row_index: int | None
    base_total_credits: Decimal
    base_total_debits: Decimal
    total_tax_reclaimable: Decimal
    total_net_taxable: Decimal
    proof_hash: str
    verified_at_utc: str
    warnings: list[str] = field(default_factory=list)
    row_checks: list[RowVerification] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "verified": self.verified,
            "account_type": self.account_type,
            "statement_currency": self.statement_currency,
            "base_currency": self.base_currency,
            "fx_rate_statement_to_base": str(self.fx_rate_statement_to_base),
            "tax_regime": self.tax_regime,
            "opening_balance": f"{self.opening_balance:.2f}",
            "total_credits": f"{self.total_credits:.2f}",
            "total_debits": f"{self.total_debits:.2f}",
            "computed_closing": f"{self.computed_closing:.2f}",
            "stated_closing": f"{self.stated_closing:.2f}",
            "discrepancy": f"{self.discrepancy:.2f}",
            "equation_display": self.equation_display,
            "card_liability_equation": self.card_liability_equation,
            "row_count": self.row_count,
            "rows_with_running_balance": self.rows_with_running_balance,
            "rows_continuity_passed": self.rows_continuity_passed,
            "first_break_row_index": self.first_break_row_index,
            "base_total_credits": f"{self.base_total_credits:.2f}",
            "base_total_debits": f"{self.base_total_debits:.2f}",
            "total_tax_reclaimable": f"{self.total_tax_reclaimable:.2f}",
            "total_net_taxable": f"{self.total_net_taxable:.2f}",
            "proof_hash": self.proof_hash,
            "verified_at_utc": self.verified_at_utc,
            "warnings": self.warnings,
            "row_checks": [r.to_dict() for r in self.row_checks],
        }
