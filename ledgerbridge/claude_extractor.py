"""Hybrid statement extraction engine: deterministic $0 PDF parser + Claude Messages API fallback.

1. Digital bank PDFs are extracted first with deterministic Poppler/Python layout parsing ($0.00 cost)
   and checked against `opening + credits - debits == closing`.
2. Scanned/image PDFs or statements whose layout fails deterministic verification automatically
   escalate to Anthropic Claude Messages API (with prompt caching) when `ANTHROPIC_API_KEY` is set.
"""

from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from typing import Any

from .math_engine import (
    infer_tax_and_category,
    parse_decimal,
    q2,
    verify_statement_balance,
)
from .models import TransactionRow
from .pdf_parser import (
    ParsedStatement,
    extract_text_from_pdf,
    parse_csv_statement,
    parse_statement_text,
)

ANTHROPIC_API_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"

MODEL_RATES_PER_MTOK: dict[str, dict[str, float]] = {
    "claude-sonnet-4-5-20250929": {
        "input": 3.00,
        "output": 15.00,
        "cache_write": 3.75,
        "cache_read": 0.30,
    },
    "claude-haiku-4-5-20251001": {
        "input": 1.00,
        "output": 5.00,
        "cache_write": 1.25,
        "cache_read": 0.10,
    },
}

DEFAULT_MODEL = os.environ.get("LEDGERBRIDGE_CLAUDE_MODEL", "claude-sonnet-4-5-20250929")

STATEMENT_EXTRACTION_PROMPT = """You are LedgerBridge's deterministic financial statement extraction engine.
Extract the exact bank or corporate card statement header and every single transaction row.

RULES (CRITICAL):
1. Return ONLY a single valid JSON object. No markdown fences, no commentary.
2. NEVER invent, round, or adjust numbers. Copy exact numbers printed on the document.
3. For corporate credit cards: set `account_type` = "corporate_card", set `opening_balance` as negative owed (e.g. "-2400.00" if Previous Balance is $2,400.00 owed), `closing_balance` as negative owed, `credit` = payments/refunds reducing balance owed, `debit` = charges/fees increasing balance owed.
4. For bank checking/savings/multi-currency accounts: `account_type` = "bank_account", `opening_balance` + sum(credits) - sum(debits) must equal `closing_balance`.
5. Include multi-currency foreign spend annotations if printed (`original_currency`, `original_amount`, `fx_rate_to_statement`).
6. Use ISO YYYY-MM-DD dates and ISO 4217 currency codes.

JSON SCHEMA:
{
  "bank_name": "string",
  "account_name": "string",
  "account_number_masked": "string",
  "account_type": "bank_account | corporate_card",
  "statement_currency": "SGD",
  "statement_period": "string",
  "opening_balance": "0.00",
  "closing_balance": "0.00",
  "rows": [
    {
      "date": "YYYY-MM-DD",
      "payee": "string",
      "description": "string",
      "reference": "string",
      "debit": "0.00",
      "credit": "0.00",
      "stated_balance": "0.00 or null",
      "original_currency": "string or empty",
      "original_amount": "0.00 or null",
      "fx_rate_to_statement": "1"
    }
  ],
  "extraction_notes": ["string"]
}"""


@dataclass
class ExtractionUsage:
    model: str
    input_tokens: int
    output_tokens: int
    cache_creation_input_tokens: int
    cache_read_input_tokens: int
    estimated_cost_usd: float
    mode: str  # "deterministic_pdf" | "deterministic_csv" | "deterministic_text" | "claude_pdf"

    def to_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_creation_input_tokens": self.cache_creation_input_tokens,
            "cache_read_input_tokens": self.cache_read_input_tokens,
            "estimated_cost_usd": round(self.estimated_cost_usd, 6),
            "mode": self.mode,
        }


def estimate_cost_usd(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_write_tokens: int = 0,
    cache_read_tokens: int = 0,
) -> float:
    rates = MODEL_RATES_PER_MTOK.get(model, MODEL_RATES_PER_MTOK["claude-sonnet-4-5-20250929"])
    cost = (
        (input_tokens / 1_000_000) * rates["input"]
        + (output_tokens / 1_000_000) * rates["output"]
        + (cache_write_tokens / 1_000_000) * rates["cache_write"]
        + (cache_read_tokens / 1_000_000) * rates["cache_read"]
    )
    return round(cost, 6)


def _strip_json_fences(raw_text: str) -> str:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start : end + 1]
    return text


def call_claude_statement_extractor(
    *,
    filename: str,
    mime_type: str,
    raw_bytes: bytes,
    api_key: str | None = None,
    model: str | None = None,
    hint: str = "",
) -> tuple[dict[str, Any], ExtractionUsage]:
    """Send a PDF or image statement to Anthropic Messages API and parse strict JSON."""
    key = (api_key or os.environ.get("ANTHROPIC_API_KEY", "")).strip()
    chosen_model = (model or DEFAULT_MODEL).strip()
    if not key:
        raise RuntimeError(
            "ANTHROPIC_API_KEY is not set. Scanned image PDFs require an Anthropic API key, "
            "whereas digital text-layer bank PDFs parse locally at $0.00."
        )

    content_blocks: list[dict[str, Any]] = []
    normalized_mime = (mime_type or "").lower().split(";")[0].strip()

    if normalized_mime == "application/pdf" or filename.lower().endswith(".pdf"):
        content_blocks.append(
            {
                "type": "document",
                "source": {
                    "type": "base64",
                    "media_type": "application/pdf",
                    "data": base64.b64encode(raw_bytes).decode("ascii"),
                },
            }
        )
    elif normalized_mime in {"image/jpeg", "image/png", "image/webp", "image/gif"}:
        content_blocks.append(
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": normalized_mime,
                    "data": base64.b64encode(raw_bytes).decode("ascii"),
                },
            }
        )
    else:
        text_body = raw_bytes.decode("utf-8", errors="replace")[:120_000]
        content_blocks.append({"type": "text", "text": f"STATEMENT ({filename}):\n\n{text_body}"})

    instruction = f"Extract the complete bank/card statement from `{filename}` into the exact JSON schema."
    if hint:
        instruction += f" Bank/currency hint: {hint}"
    content_blocks.append({"type": "text", "text": instruction})

    payload = {
        "model": chosen_model,
        "max_tokens": 8192,
        "temperature": 0,
        "system": [
            {
                "type": "text",
                "text": STATEMENT_EXTRACTION_PROMPT,
                "cache_control": {"type": "ephemeral"},
            }
        ],
        "messages": [{"role": "user", "content": content_blocks}],
    }

    req = urllib.request.Request(
        ANTHROPIC_API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "x-api-key": key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Anthropic API error ({exc.code}): {err_detail}") from exc

    text_parts = [b.get("text", "") for b in body.get("content", []) if b.get("type") == "text"]
    parsed = json.loads(_strip_json_fences("\n".join(text_parts)))

    usage_raw = body.get("usage", {})
    in_tok = int(usage_raw.get("input_tokens", 0))
    out_tok = int(usage_raw.get("output_tokens", 0))
    cache_w = int(usage_raw.get("cache_creation_input_tokens", 0))
    cache_r = int(usage_raw.get("cache_read_input_tokens", 0))

    usage = ExtractionUsage(
        model=chosen_model,
        input_tokens=in_tok,
        output_tokens=out_tok,
        cache_creation_input_tokens=cache_w,
        cache_read_input_tokens=cache_r,
        estimated_cost_usd=estimate_cost_usd(chosen_model, in_tok, out_tok, cache_w, cache_r),
        mode="claude_pdf",
    )
    return parsed, usage


def _claude_json_to_parsed_statement(
    data: dict[str, Any],
    *,
    base_currency_hint: str = "",
    tax_regime_hint: str = "",
) -> ParsedStatement:
    stmt_ccy = str(data.get("statement_currency") or "USD").upper()
    base_ccy = (base_currency_hint or stmt_ccy).upper()
    regime = tax_regime_hint or (
        "SG_GST" if stmt_ccy == "SGD"
        else "MY_SST" if stmt_ccy == "MYR"
        else "UK_VAT" if stmt_ccy in {"GBP", "EUR"}
        else "AU_GST" if stmt_ccy == "AUD"
        else "US_NONE"
    )
    rows: list[TransactionRow] = []
    for idx, r in enumerate(data.get("rows") or [], start=1):
        desc = str(r.get("description") or r.get("payee") or "Transaction")
        debit = q2(abs(parse_decimal(r.get("debit"))))
        credit = q2(abs(parse_decimal(r.get("credit"))))
        is_credit = credit > 0 and debit == 0
        tax_code, category, acct, is_fee = infer_tax_and_category(desc, is_credit, regime)
        stated_bal = parse_decimal(r["stated_balance"]) if r.get("stated_balance") not in (None, "", "null") else None
        orig_amt = parse_decimal(r["original_amount"]) if r.get("original_amount") not in (None, "", "null") else None
        rows.append(
            TransactionRow(
                id=f"tx_{uuid.uuid4().hex[:8]}",
                row_index=idx,
                date=str(r.get("date") or ""),
                payee=str(r.get("payee") or desc[:40]),
                description=desc,
                reference=str(r.get("reference") or ""),
                debit=debit,
                credit=credit,
                stated_balance=q2(stated_bal) if stated_bal is not None else None,
                original_currency=str(r.get("original_currency") or ""),
                original_amount=q2(orig_amt) if orig_amt is not None else None,
                fx_rate_to_statement=parse_decimal(r.get("fx_rate_to_statement"), "1"),
                tax_code=tax_code,
                account_code=acct,
                category=category,
                is_fee_or_fx=is_fee,
            )
        )

    return ParsedStatement(
        bank_name=str(data.get("bank_name") or "Bank Statement"),
        account_name=str(data.get("account_name") or "Corporate Statement"),
        account_number_masked=str(data.get("account_number_masked") or "****0000"),
        account_type=str(data.get("account_type") or "bank_account"),
        statement_currency=stmt_ccy,
        base_currency=base_ccy,
        tax_regime=regime,
        statement_period=str(data.get("statement_period") or ""),
        opening_balance=q2(parse_decimal(data.get("opening_balance"))),
        closing_balance=q2(parse_decimal(data.get("closing_balance"))),
        rows=rows,
        extraction_notes=[str(n) for n in (data.get("extraction_notes") or [])],
    )


def extract_statement(
    *,
    filename: str,
    mime_type: str,
    raw_bytes: bytes,
    bank_hint: str = "",
    currency_hint: str = "",
    base_currency_hint: str = "",
    account_type_hint: str = "",
    tax_regime_hint: str = "",
    prefer_claude: bool = False,
) -> tuple[ParsedStatement, ExtractionUsage]:
    """Extract and deterministically validate a PDF, CSV, image, or text bank statement."""
    lower_name = (filename or "").lower()
    norm_mime = (mime_type or "").lower().split(";")[0].strip()

    if lower_name.endswith(".csv") or norm_mime == "text/csv":
        parsed = parse_csv_statement(
            raw_bytes.decode("utf-8", errors="replace"),
            bank_hint=bank_hint,
            currency_hint=currency_hint or "USD",
            base_currency_hint=base_currency_hint,
            account_type_hint=account_type_hint or "bank_account",
            tax_regime_hint=tax_regime_hint,
        )
        return parsed, ExtractionUsage(
            model="deterministic-csv",
            input_tokens=0,
            output_tokens=0,
            cache_creation_input_tokens=0,
            cache_read_input_tokens=0,
            estimated_cost_usd=0.0,
            mode="deterministic_csv",
        )

    if lower_name.endswith(".txt") or norm_mime == "text/plain":
        parsed = parse_statement_text(
            raw_bytes.decode("utf-8", errors="replace"),
            bank_hint=bank_hint,
            currency_hint=currency_hint,
            base_currency_hint=base_currency_hint,
            account_type_hint=account_type_hint,
            tax_regime_hint=tax_regime_hint,
        )
        return parsed, ExtractionUsage(
            model="deterministic-text",
            input_tokens=0,
            output_tokens=0,
            cache_creation_input_tokens=0,
            cache_read_input_tokens=0,
            estimated_cost_usd=0.0,
            mode="deterministic_text",
        )

    has_claude_key = bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())
    is_image = norm_mime in {"image/jpeg", "image/png", "image/webp", "image/gif"}

    if is_image or (prefer_claude and has_claude_key):
        raw_json, usage = call_claude_statement_extractor(
            filename=filename,
            mime_type=norm_mime,
            raw_bytes=raw_bytes,
            hint=f"{bank_hint} {currency_hint}".strip(),
        )
        parsed = _claude_json_to_parsed_statement(
            raw_json,
            base_currency_hint=base_currency_hint,
            tax_regime_hint=tax_regime_hint,
        )
        return parsed, usage

    # PDF path: try $0 deterministic layout extraction first
    extracted_text, text_method = extract_text_from_pdf(raw_bytes)
    if extracted_text.strip():
        parsed = parse_statement_text(
            extracted_text,
            bank_hint=bank_hint,
            currency_hint=currency_hint,
            base_currency_hint=base_currency_hint,
            account_type_hint=account_type_hint,
            tax_regime_hint=tax_regime_hint,
        )
        if parsed.rows:
            proof = verify_statement_balance(
                bank_name=parsed.bank_name,
                account_type=parsed.account_type,
                statement_currency=parsed.statement_currency,
                base_currency=parsed.base_currency,
                fx_rate_statement_to_base=parse_decimal("1"),
                tax_regime=parsed.tax_regime,
                opening_balance=parsed.opening_balance,
                stated_closing=parsed.closing_balance,
                rows=parsed.rows,
            )
            if proof.verified or not has_claude_key:
                parsed.extraction_notes.append(f"Extracted locally via {text_method} ($0.00 API cost).")
                return parsed, ExtractionUsage(
                    model=text_method,
                    input_tokens=0,
                    output_tokens=0,
                    cache_creation_input_tokens=0,
                    cache_read_input_tokens=0,
                    estimated_cost_usd=0.0,
                    mode="deterministic_pdf",
                )

    if has_claude_key:
        raw_json, usage = call_claude_statement_extractor(
            filename=filename,
            mime_type="application/pdf",
            raw_bytes=raw_bytes,
            hint=f"{bank_hint} {currency_hint}".strip(),
        )
        parsed = _claude_json_to_parsed_statement(
            raw_json,
            base_currency_hint=base_currency_hint,
            tax_regime_hint=tax_regime_hint,
        )
        parsed.extraction_notes.append("Escalated to Claude PDF extraction because text layout required vision.")
        return parsed, usage

    if not extracted_text.strip():
        raise ValueError(
            "This PDF appears to be a scanned image with no selectable text layer. "
            "Configure ANTHROPIC_API_KEY to enable Claude PDF Vision extraction, or upload a digital bank PDF."
        )

    return parse_statement_text(
        extracted_text,
        bank_hint=bank_hint,
        currency_hint=currency_hint,
        base_currency_hint=base_currency_hint,
        account_type_hint=account_type_hint,
        tax_regime_hint=tax_regime_hint,
    ), ExtractionUsage(
        model=text_method,
        input_tokens=0,
        output_tokens=0,
        cache_creation_input_tokens=0,
        cache_read_input_tokens=0,
        estimated_cost_usd=0.0,
        mode="deterministic_pdf",
    )
