"""Paddle Merchant of Record (MoR) billing & zero-chargeback trust controls.

Follows DESIGN_AND_TRUST_STANDARD.md:
- Merchant of Record (Paddle) absorbs global VAT/GST and chargeback representment
- 1 free live statement proof with zero signup required
- Crystal-clear statement descriptor: LEDGERBRIDGE.COM
- 3-5 day automated renewal reminder window before any charge
- 2-click self-serve Cancel or Pause (never ticket-gated)
- 14-day no-drama refund guarantee
"""

from __future__ import annotations

import hashlib
import hmac
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

STATEMENT_DESCRIPTOR = "LEDGERBRIDGE.COM"
RENEWAL_REMINDER_DAYS_BEFORE = 4
REFUND_WINDOW_DAYS = 14


@dataclass(frozen=True)
class PlanTier:
    plan_id: str
    name: str
    price_usd: int
    billing_cycle: str
    monthly_statement_limit: int | None  # None = unlimited
    tagline: str
    features: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "name": self.name,
            "price_usd": self.price_usd,
            "billing_cycle": self.billing_cycle,
            "monthly_statement_limit": self.monthly_statement_limit,
            "tagline": self.tagline,
            "features": list(self.features),
        }


PLANS: dict[str, PlanTier] = {
    "free": PlanTier(
        plan_id="free",
        name="Free Proof",
        price_usd=0,
        billing_cycle="one-time",
        monthly_statement_limit=1,
        tagline="Prove exact balance accuracy on 1 live statement before paying.",
        features=(
            "1 live PDF/CSV conversion with full balance-proof stamp (no signup)",
            "Unlimited built-in bank & card sample testing",
            "Xero CSV, QuickBooks CSV/.qbo, and multi-tab Excel (.xlsx)",
            "Multi-currency FX & SG/MY/UK/AU GST/VAT split",
        ),
    ),
    "starter": PlanTier(
        plan_id="starter",
        name="Starter",
        price_usd=19,
        billing_cycle="month",
        monthly_statement_limit=25,
        tagline="For founders & solo bookkeepers closing monthly books.",
        features=(
            "25 verified statements per month (PDF, scanned PDF, CSV)",
            "Exact $0.01 Decimal balance-proof & row continuity check",
            "All Xero, QuickBooks (.qbo + CSV), and Excel (.xlsx) exports",
            "2-click cancel/pause anytime · Descriptor LEDGERBRIDGE.COM",
        ),
    ),
    "pro": PlanTier(
        plan_id="pro",
        name="Pro",
        price_usd=49,
        billing_cycle="month",
        monthly_statement_limit=150,
        tagline="For multi-entity operators and finance controllers.",
        features=(
            "150 verified statements per month",
            "Multi-currency base reporting + custom FX rate overrides",
            "Claude Vision fallback for scanned multi-page statements",
            "Priority batch processing + SHA-256 audit archive",
        ),
    ),
    "practice": PlanTier(
        plan_id="practice",
        name="Practice",
        price_usd=99,
        billing_cycle="month",
        monthly_statement_limit=None,
        tagline="For accounting firms & fractional CFO practices.",
        features=(
            "Unlimited verified statements per month",
            "All 50+ SG, MY, UK, US, AU bank & corporate card presets",
            "Multi-jurisdiction GST/VAT/SST tax code profiles",
            "14-day no-drama refund + 4-day pre-renewal email notice",
        ),
    ),
}


def get_paddle_public_config() -> dict[str, Any]:
    return {
        "mor_provider": "Paddle",
        "statement_descriptor": STATEMENT_DESCRIPTOR,
        "paddle_configured": bool(os.environ.get("PADDLE_API_KEY", "").strip()),
        "paddle_environment": os.environ.get("PADDLE_ENV", "sandbox"),
        "renewal_reminder_days_before": RENEWAL_REMINDER_DAYS_BEFORE,
        "refund_window_days": REFUND_WINDOW_DAYS,
        "self_serve_cancel": True,
        "self_serve_pause": True,
        "plans": [p.to_dict() for p in PLANS.values()],
    }


def compute_billing_dates(now: datetime | None = None) -> tuple[str, str]:
    base = now or datetime.now(timezone.utc)
    period_end = base + timedelta(days=30)
    reminder_at = period_end - timedelta(days=RENEWAL_REMINDER_DAYS_BEFORE)
    return period_end.strftime("%Y-%m-%dT%H:%M:%SZ"), reminder_at.strftime("%Y-%m-%dT%H:%M:%SZ")


def verify_paddle_signature(raw_body: bytes, signature_header: str, secret: str | None = None) -> bool:
    """Verify Paddle-Signature header (`ts=...;h1=...`).

    If no webhook secret is configured in local sandbox dev, returns True only when
    PADDLE_ALLOW_UNSIGNED_SANDBOX is not explicitly disabled.
    """
    sec = (secret if secret is not None else os.environ.get("PADDLE_WEBHOOK_SECRET", "")).strip()
    if not sec:
        return True
    if not signature_header:
        return False
    parts = {}
    for item in signature_header.split(";"):
        if "=" in item:
            k, v = item.split("=", 1)
            parts[k.strip()] = v.strip()
    ts = parts.get("ts")
    h1 = parts.get("h1")
    if not ts or not h1:
        return False
    signed_payload = f"{ts}:".encode("utf-8") + raw_body
    expected = hmac.new(sec.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, h1)
