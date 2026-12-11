"""SQLite WAL persistence for LedgerBridge statements, free-proof quota, billing, and Claude budget."""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from .billing import (
    PLANS,
    STATEMENT_DESCRIPTOR,
    compute_billing_dates,
    get_paddle_public_config,
)
from .claude_extractor import ExtractionUsage
from .math_engine import (
    get_tax_regime,
    infer_tax_and_category,
    parse_decimal,
    q2,
    resolve_tax_rate_pct,
    verify_statement_balance,
)
from .models import TransactionRow
from .pdf_parser import ParsedStatement
from .sample_statements import SAMPLE_STATEMENTS

DEFAULT_DB_PATH = Path(os.environ.get("LEDGERBRIDGE_DB", "ledgerbridge.sqlite3"))
CLAUDE_MONTHLY_BUDGET_USD = Decimal("200.00")


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _month_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


class LedgerBridgeStore:
    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_db()

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS statements (
                    id TEXT PRIMARY KEY,
                    client_id TEXT NOT NULL,
                    is_sample INTEGER NOT NULL DEFAULT 0,
                    sample_id TEXT NOT NULL DEFAULT '',
                    source_filename TEXT NOT NULL DEFAULT '',
                    bank_name TEXT NOT NULL,
                    account_name TEXT NOT NULL,
                    account_number_masked TEXT NOT NULL,
                    account_type TEXT NOT NULL,
                    statement_currency TEXT NOT NULL,
                    base_currency TEXT NOT NULL,
                    fx_rate_statement_to_base TEXT NOT NULL,
                    tax_regime TEXT NOT NULL,
                    statement_period TEXT NOT NULL,
                    opening_balance TEXT NOT NULL,
                    closing_balance TEXT NOT NULL,
                    rows_json TEXT NOT NULL,
                    proof_json TEXT NOT NULL,
                    extraction_notes_json TEXT NOT NULL,
                    extraction_mode TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS client_billing (
                    client_id TEXT PRIMARY KEY,
                    plan_id TEXT NOT NULL DEFAULT 'free',
                    subscription_status TEXT NOT NULL DEFAULT 'free_trial',
                    free_live_used INTEGER NOT NULL DEFAULT 0,
                    monthly_live_used INTEGER NOT NULL DEFAULT 0,
                    usage_month TEXT NOT NULL,
                    paddle_subscription_id TEXT NOT NULL DEFAULT '',
                    paddle_customer_email TEXT NOT NULL DEFAULT '',
                    current_period_end TEXT NOT NULL DEFAULT '',
                    renewal_reminder_at TEXT NOT NULL DEFAULT '',
                    cancel_at_period_end INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS api_usage (
                    id TEXT PRIMARY KEY,
                    month_key TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    model TEXT NOT NULL,
                    input_tokens INTEGER NOT NULL,
                    output_tokens INTEGER NOT NULL,
                    cache_write_tokens INTEGER NOT NULL,
                    cache_read_tokens INTEGER NOT NULL,
                    estimated_cost_usd REAL NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def _ensure_client(self, conn: sqlite3.Connection, client_id: str) -> sqlite3.Row:
        cid = client_id.strip() or "anon-default"
        now = _now_utc()
        cur_month = _month_key()
        row = conn.execute("SELECT * FROM client_billing WHERE client_id = ?", (cid,)).fetchone()
        if row is None:
            conn.execute(
                """
                INSERT INTO client_billing (
                    client_id, plan_id, subscription_status, free_live_used, monthly_live_used,
                    usage_month, created_at, updated_at
                ) VALUES (?, 'free', 'free_trial', 0, 0, ?, ?, ?)
                """,
                (cid, cur_month, now, now),
            )
            row = conn.execute("SELECT * FROM client_billing WHERE client_id = ?", (cid,)).fetchone()
        elif row["usage_month"] != cur_month:
            conn.execute(
                "UPDATE client_billing SET monthly_live_used = 0, usage_month = ?, updated_at = ? WHERE client_id = ?",
                (cur_month, now, cid),
            )
            row = conn.execute("SELECT * FROM client_billing WHERE client_id = ?", (cid,)).fetchone()
        assert row is not None
        return row

    def get_billing_status(self, client_id: str) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            row = self._ensure_client(conn, client_id)
            plan = PLANS.get(row["plan_id"], PLANS["free"])
            is_paid_active = row["plan_id"] != "free" and row["subscription_status"] == "active"
            free_remaining = max(0, 1 - int(row["free_live_used"]))
            if is_paid_active:
                limit = plan.monthly_statement_limit
                can_convert_live = limit is None or int(row["monthly_live_used"]) < limit
                remaining = None if limit is None else max(0, limit - int(row["monthly_live_used"]))
            else:
                can_convert_live = free_remaining > 0
                remaining = free_remaining

            return {
                "client_id": row["client_id"],
                "plan_id": row["plan_id"],
                "plan_name": plan.name,
                "price_usd": plan.price_usd,
                "subscription_status": row["subscription_status"],
                "free_live_used": int(row["free_live_used"]),
                "free_live_remaining": free_remaining,
                "monthly_live_used": int(row["monthly_live_used"]),
                "monthly_limit": plan.monthly_statement_limit,
                "remaining_live_conversions": remaining,
                "can_convert_live": can_convert_live,
                "paddle_subscription_id": row["paddle_subscription_id"],
                "paddle_customer_email": row["paddle_customer_email"],
                "current_period_end": row["current_period_end"],
                "renewal_reminder_at": row["renewal_reminder_at"],
                "cancel_at_period_end": bool(row["cancel_at_period_end"]),
                "statement_descriptor": STATEMENT_DESCRIPTOR,
                "mor_config": get_paddle_public_config(),
            }

    def activate_subscription(
        self,
        client_id: str,
        *,
        plan_id: str,
        email: str = "",
        paddle_subscription_id: str = "",
    ) -> dict[str, Any]:
        if plan_id not in PLANS or plan_id == "free":
            raise ValueError(f"Invalid paid plan_id: {plan_id}")
        now = _now_utc()
        period_end, reminder_at = compute_billing_dates()
        sub_id = paddle_subscription_id or f"sub_paddle_{uuid.uuid4().hex[:10]}"
        with self._lock, self._connect() as conn:
            self._ensure_client(conn, client_id)
            conn.execute(
                """
                UPDATE client_billing
                SET plan_id = ?, subscription_status = 'active',
                    paddle_subscription_id = ?, paddle_customer_email = ?,
                    current_period_end = ?, renewal_reminder_at = ?,
                    cancel_at_period_end = 0, updated_at = ?
                WHERE client_id = ?
                """,
                (plan_id, sub_id, email, period_end, reminder_at, now, client_id),
            )
        return self.get_billing_status(client_id)

    def cancel_subscription(self, client_id: str, immediate: bool = False) -> dict[str, Any]:
        now = _now_utc()
        with self._lock, self._connect() as conn:
            row = self._ensure_client(conn, client_id)
            if row["plan_id"] == "free":
                return self.get_billing_status(client_id)
            if immediate:
                conn.execute(
                    """
                    UPDATE client_billing
                    SET plan_id = 'free', subscription_status = 'canceled',
                        cancel_at_period_end = 0, updated_at = ?
                    WHERE client_id = ?
                    """,
                    (now, client_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE client_billing
                    SET subscription_status = 'canceled_pending_period_end',
                        cancel_at_period_end = 1, updated_at = ?
                    WHERE client_id = ?
                    """,
                    (now, client_id),
                )
        return self.get_billing_status(client_id)

    def pause_subscription(self, client_id: str) -> dict[str, Any]:
        now = _now_utc()
        with self._lock, self._connect() as conn:
            row = self._ensure_client(conn, client_id)
            if row["plan_id"] != "free":
                conn.execute(
                    "UPDATE client_billing SET subscription_status = 'paused', updated_at = ? WHERE client_id = ?",
                    (now, client_id),
                )
        return self.get_billing_status(client_id)

    def resume_subscription(self, client_id: str) -> dict[str, Any]:
        now = _now_utc()
        with self._lock, self._connect() as conn:
            row = self._ensure_client(conn, client_id)
            if row["plan_id"] != "free":
                conn.execute(
                    """
                    UPDATE client_billing
                    SET subscription_status = 'active', cancel_at_period_end = 0, updated_at = ?
                    WHERE client_id = ?
                    """,
                    (now, client_id),
                )
        return self.get_billing_status(client_id)

    def record_usage(self, usage: ExtractionUsage) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO api_usage (
                    id, month_key, mode, model, input_tokens, output_tokens,
                    cache_write_tokens, cache_read_tokens, estimated_cost_usd, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"use_{uuid.uuid4().hex[:10]}",
                    _month_key(),
                    usage.mode,
                    usage.model,
                    usage.input_tokens,
                    usage.output_tokens,
                    usage.cache_creation_input_tokens,
                    usage.cache_read_input_tokens,
                    usage.estimated_cost_usd,
                    _now_utc(),
                ),
            )

    def get_usage_summary(self) -> dict[str, Any]:
        m = _month_key()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS calls,
                       COALESCE(SUM(input_tokens), 0) AS input_tokens,
                       COALESCE(SUM(output_tokens), 0) AS output_tokens,
                       COALESCE(SUM(estimated_cost_usd), 0.0) AS spend_usd
                FROM api_usage WHERE month_key = ?
                """,
                (m,),
            ).fetchone()
            assert row is not None
            spend = round(float(row["spend_usd"]), 4)
            return {
                "month": m,
                "calls": int(row["calls"]),
                "input_tokens": int(row["input_tokens"]),
                "output_tokens": int(row["output_tokens"]),
                "spend_usd": spend,
                "monthly_budget_usd": float(CLAUDE_MONTHLY_BUDGET_USD),
                "remaining_budget_usd": round(float(CLAUDE_MONTHLY_BUDGET_USD) - spend, 4),
            }

    def _save_statement(
        self,
        *,
        stmt_id: str,
        client_id: str,
        is_sample: bool,
        sample_id: str,
        source_filename: str,
        bank_name: str,
        account_name: str,
        account_number_masked: str,
        account_type: str,
        statement_currency: str,
        base_currency: str,
        fx_rate_statement_to_base: Decimal,
        tax_regime: str,
        statement_period: str,
        opening_balance: Decimal,
        closing_balance: Decimal,
        rows: list[TransactionRow],
        extraction_notes: list[str],
        extraction_mode: str,
        consume_quota: bool,
    ) -> dict[str, Any]:
        proof = verify_statement_balance(
            bank_name=bank_name,
            account_type=account_type,
            statement_currency=statement_currency,
            base_currency=base_currency,
            fx_rate_statement_to_base=fx_rate_statement_to_base,
            tax_regime=tax_regime,
            opening_balance=opening_balance,
            stated_closing=closing_balance,
            rows=rows,
        )
        now = _now_utc()
        rows_payload = [r.to_dict() for r in rows]
        proof_payload = proof.to_dict()

        with self._lock, self._connect() as conn:
            self._ensure_client(conn, client_id)
            if consume_quota and not is_sample:
                conn.execute(
                    """
                    UPDATE client_billing
                    SET free_live_used = free_live_used + CASE WHEN plan_id = 'free' THEN 1 ELSE 0 END,
                        monthly_live_used = monthly_live_used + 1,
                        updated_at = ?
                    WHERE client_id = ?
                    """,
                    (now, client_id),
                )
            conn.execute(
                """
                INSERT INTO statements (
                    id, client_id, is_sample, sample_id, source_filename, bank_name, account_name,
                    account_number_masked, account_type, statement_currency, base_currency,
                    fx_rate_statement_to_base, tax_regime, statement_period, opening_balance,
                    closing_balance, rows_json, proof_json, extraction_notes_json, extraction_mode,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    stmt_id,
                    client_id,
                    1 if is_sample else 0,
                    sample_id,
                    source_filename,
                    bank_name,
                    account_name,
                    account_number_masked,
                    account_type,
                    statement_currency,
                    base_currency,
                    str(fx_rate_statement_to_base),
                    get_tax_regime(tax_regime).regime_id,
                    statement_period,
                    f"{q2(opening_balance):.2f}",
                    f"{q2(closing_balance):.2f}",
                    json.dumps(rows_payload),
                    json.dumps(proof_payload),
                    json.dumps(extraction_notes),
                    extraction_mode,
                    now,
                    now,
                ),
            )
        return self.get_statement(stmt_id)

    def create_statement_from_sample(self, client_id: str, sample_id: str) -> dict[str, Any]:
        if sample_id not in SAMPLE_STATEMENTS:
            raise ValueError(f"Unknown sample_id: {sample_id}")
        s = SAMPLE_STATEMENTS[sample_id]
        regime = s["tax_regime"]
        rows: list[TransactionRow] = []
        for idx, r in enumerate(s["rows"], start=1):
            rate = resolve_tax_rate_pct(regime, r["tax_code"])
            rows.append(
                TransactionRow(
                    id=f"tx_{idx}_{uuid.uuid4().hex[:6]}",
                    row_index=idx,
                    date=r["date"],
                    payee=r["payee"],
                    description=r["description"],
                    reference=r.get("reference", ""),
                    debit=parse_decimal(r["debit"]),
                    credit=parse_decimal(r["credit"]),
                    stated_balance=parse_decimal(r["stated_balance"]) if r.get("stated_balance") is not None else None,
                    original_currency=r.get("original_currency", ""),
                    original_amount=parse_decimal(r["original_amount"]) if r.get("original_amount") is not None else None,
                    fx_rate_to_statement=parse_decimal(r.get("fx_rate_to_statement", "1"), "1"),
                    tax_code=r["tax_code"],
                    tax_rate_pct=rate,
                    account_code=r.get("account_code", "429"),
                    category=r.get("category", "General Operating Expenses"),
                    is_fee_or_fx=bool(r.get("is_fee_or_fx", False)),
                )
            )

        return self._save_statement(
            stmt_id=f"stmt_{uuid.uuid4().hex[:10]}",
            client_id=client_id,
            is_sample=True,
            sample_id=sample_id,
            source_filename=f"sample_{sample_id}.pdf",
            bank_name=s["bank_name"],
            account_name=s["account_name"],
            account_number_masked=s["account_number_masked"],
            account_type=s["account_type"],
            statement_currency=s["statement_currency"],
            base_currency=s["base_currency"],
            fx_rate_statement_to_base=parse_decimal(s["fx_rate_statement_to_base"], "1"),
            tax_regime=regime,
            statement_period=s["statement_period"],
            opening_balance=parse_decimal(s["opening_balance"]),
            closing_balance=parse_decimal(s["closing_balance"]),
            rows=rows,
            extraction_notes=[f"Loaded built-in sample statement ({s['label']})."],
            extraction_mode="sample_fixture",
            consume_quota=False,
        )

    def create_statement_from_parsed(
        self,
        *,
        client_id: str,
        parsed: ParsedStatement,
        usage: ExtractionUsage,
        source_filename: str,
        fx_rate_statement_to_base: Decimal = Decimal("1"),
    ) -> dict[str, Any]:
        self.record_usage(usage)
        return self._save_statement(
            stmt_id=f"stmt_{uuid.uuid4().hex[:10]}",
            client_id=client_id,
            is_sample=False,
            sample_id="",
            source_filename=source_filename,
            bank_name=parsed.bank_name,
            account_name=parsed.account_name,
            account_number_masked=parsed.account_number_masked,
            account_type=parsed.account_type,
            statement_currency=parsed.statement_currency,
            base_currency=parsed.base_currency,
            fx_rate_statement_to_base=fx_rate_statement_to_base,
            tax_regime=parsed.tax_regime,
            statement_period=parsed.statement_period,
            opening_balance=parsed.opening_balance,
            closing_balance=parsed.closing_balance,
            rows=parsed.rows,
            extraction_notes=parsed.extraction_notes,
            extraction_mode=usage.mode,
            consume_quota=True,
        )

    def get_statement(self, stmt_id: str) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM statements WHERE id = ?", (stmt_id,)).fetchone()
            if row is None:
                raise KeyError(f"Statement not found: {stmt_id}")
            return self._hydrate_statement_row(row)

    def list_statements(self, client_id: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if client_id:
                rows = conn.execute(
                    "SELECT * FROM statements WHERE client_id = ? ORDER BY created_at DESC LIMIT ?",
                    (client_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM statements ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            results = []
            for r in rows:
                proof = json.loads(r["proof_json"])
                results.append(
                    {
                        "id": r["id"],
                        "bank_name": r["bank_name"],
                        "account_name": r["account_name"],
                        "statement_currency": r["statement_currency"],
                        "base_currency": r["base_currency"],
                        "verified": proof["verified"],
                        "discrepancy": proof["discrepancy"],
                        "row_count": proof["row_count"],
                        "is_sample": bool(r["is_sample"]),
                        "created_at": r["created_at"],
                    }
                )
            return results

    def update_statement(self, stmt_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Update header balances, currency/FX/tax regime, or edited rows and recompute mathematical proof."""
        current = self.get_statement(stmt_id)

        bank_name = str(payload.get("bank_name", current["bank_name"]))
        account_name = str(payload.get("account_name", current["account_name"]))
        account_type = str(payload.get("account_type", current["account_type"]))
        stmt_ccy = str(payload.get("statement_currency", current["statement_currency"])).upper()
        base_ccy = str(payload.get("base_currency", current["base_currency"])).upper()
        fx_rate = parse_decimal(payload.get("fx_rate_statement_to_base", current["fx_rate_statement_to_base"]), "1")
        if fx_rate <= Decimal("0"):
            fx_rate = Decimal("1")
        tax_regime = get_tax_regime(str(payload.get("tax_regime", current["tax_regime"]))).regime_id
        regime_changed = tax_regime != current["tax_regime"]
        opening_bal = parse_decimal(payload.get("opening_balance", current["opening_balance"]))
        closing_bal = parse_decimal(payload.get("closing_balance", current["closing_balance"]))

        raw_rows = payload.get("rows", current["rows"])
        rows: list[TransactionRow] = []
        for idx, r in enumerate(raw_rows, start=1):
            debit = q2(abs(parse_decimal(r.get("debit"))))
            credit = q2(abs(parse_decimal(r.get("credit"))))
            desc = str(r.get("description") or r.get("payee") or "Transaction")
            if regime_changed and "rows" not in payload:
                tax_code, category, acct, _ = infer_tax_and_category(desc, credit > 0 and debit == 0, tax_regime)
            else:
                tax_code = str(r.get("tax_code") or "NONE").upper()
                category = str(r.get("category") or "General Operating Expenses")
                acct = str(r.get("account_code") or "429")
            stated_bal = (
                q2(parse_decimal(r["stated_balance"]))
                if r.get("stated_balance") not in (None, "")
                else None
            )
            orig_amt = (
                q2(parse_decimal(r["original_amount"]))
                if r.get("original_amount") not in (None, "")
                else None
            )
            rows.append(
                TransactionRow(
                    id=str(r.get("id") or f"tx_{idx}_{uuid.uuid4().hex[:6]}"),
                    row_index=idx,
                    date=str(r.get("date") or ""),
                    payee=str(r.get("payee") or desc[:40]),
                    description=desc,
                    reference=str(r.get("reference") or ""),
                    debit=debit,
                    credit=credit,
                    stated_balance=stated_bal,
                    original_currency=str(r.get("original_currency") or ""),
                    original_amount=orig_amt,
                    fx_rate_to_statement=parse_decimal(r.get("fx_rate_to_statement", "1"), "1"),
                    tax_code=tax_code,
                    tax_rate_pct=resolve_tax_rate_pct(tax_regime, tax_code),
                    account_code=acct,
                    category=category,
                    is_fee_or_fx=bool(r.get("is_fee_or_fx", False)),
                )
            )

        proof = verify_statement_balance(
            bank_name=bank_name,
            account_type=account_type,
            statement_currency=stmt_ccy,
            base_currency=base_ccy,
            fx_rate_statement_to_base=fx_rate,
            tax_regime=tax_regime,
            opening_balance=opening_bal,
            stated_closing=closing_bal,
            rows=rows,
        )
        now = _now_utc()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE statements
                SET bank_name = ?, account_name = ?, account_type = ?, statement_currency = ?,
                    base_currency = ?, fx_rate_statement_to_base = ?, tax_regime = ?,
                    opening_balance = ?, closing_balance = ?, rows_json = ?, proof_json = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    bank_name,
                    account_name,
                    account_type,
                    stmt_ccy,
                    base_ccy,
                    str(fx_rate),
                    tax_regime,
                    f"{q2(opening_bal):.2f}",
                    f"{q2(closing_bal):.2f}",
                    json.dumps([r.to_dict() for r in rows]),
                    json.dumps(proof.to_dict()),
                    now,
                    stmt_id,
                ),
            )
        return self.get_statement(stmt_id)

    def _hydrate_statement_row(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "client_id": row["client_id"],
            "is_sample": bool(row["is_sample"]),
            "sample_id": row["sample_id"],
            "source_filename": row["source_filename"],
            "bank_name": row["bank_name"],
            "account_name": row["account_name"],
            "account_number_masked": row["account_number_masked"],
            "account_type": row["account_type"],
            "statement_currency": row["statement_currency"],
            "base_currency": row["base_currency"],
            "fx_rate_statement_to_base": row["fx_rate_statement_to_base"],
            "tax_regime": row["tax_regime"],
            "statement_period": row["statement_period"],
            "opening_balance": row["opening_balance"],
            "closing_balance": row["closing_balance"],
            "rows": json.loads(row["rows_json"]),
            "proof": json.loads(row["proof_json"]),
            "extraction_notes": json.loads(row["extraction_notes_json"]),
            "extraction_mode": row["extraction_mode"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
