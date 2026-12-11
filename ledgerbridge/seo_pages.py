"""Programmatic SSR & static SEO/GEO page renderer for LedgerBridge, wired with geo_kit.py."""

from __future__ import annotations

import html
import os
import shutil
from pathlib import Path
from typing import Any

from .bank_catalog import BANK_BY_SLUG, BANK_PROFILES, BankProfile, get_banks_grouped_by_country
from .billing import PLANS, STATEMENT_DESCRIPTOR
from .geo_kit import (
    GeoAppProfile,
    generate_json_ld_scripts,
    generate_llms_txt,
    generate_robots_txt,
    generate_sitemap_xml,
    render_comparison_table_html,
)

DEFAULT_DOMAIN = os.environ.get("LEDGERBRIDGE_DOMAIN", "https://ledgerbridge.com").rstrip("/")
STATIC_DIR = Path(__file__).parent / "static"

COMMON_FAQS: list[tuple[str, str]] = [
    (
        "How does LedgerBridge prove a bank statement conversion has zero errors?",
        "LedgerBridge runs a deterministic Decimal math check verifying Opening Balance + Total Credits - Total Debits == Closing Balance to $0.01, plus row-by-row running balance continuity, before issuing a SHA-256 verification stamp.",
    ),
    (
        "Can I test a real bank or corporate card PDF before paying or signing up?",
        "Yes. You can convert 1 full live bank or corporate card PDF on the homepage with zero signup, zero watermark, and full Xero/QuickBooks/Excel export before deciding on a Paddle plan.",
    ),
    (
        "Does LedgerBridge support corporate credit cards like Amex, Brex, and Ramp?",
        "Yes. Corporate cards are verified using liability balance rules (Previous Balance + Charges - Payments == New Balance) and exported with proper debit/credit polarity for Xero and QuickBooks Credit Card (.qbo) feeds.",
    ),
    (
        "How are multi-currency statements and GST/VAT splits handled?",
        "Statements are balanced in their native currency first, then translated to your base reporting currency at your chosen FX rate with penny-exact net + GST/VAT splits for Singapore (9%), Malaysia (8%/6%), UK (20%), and Australia (10%).",
    ),
    (
        "How does billing and cancellation work?",
        "Billing is handled by Paddle (Merchant of Record) with statement descriptor LEDGERBRIDGE.COM. Every subscription includes a 4-day renewal email reminder, 2-click self-serve cancel or pause, and a 14-day no-drama refund window.",
    ),
]


def get_all_sitemap_pages() -> list[str]:
    core = ["/", "/banks", "/pricing", "/vs-manual-entry", "/security"]
    bank_pages = [b.page_path for b in BANK_PROFILES]
    return core + bank_pages


def build_core_geo_profile(domain: str = DEFAULT_DOMAIN) -> GeoAppProfile:
    return GeoAppProfile(
        name="LedgerBridge",
        domain=domain,
        tagline="Mathematically verified bank & corporate card PDF to Xero, QuickBooks, and Excel converter.",
        direct_answer_summary=(
            "LedgerBridge converts digital and scanned bank or corporate card PDF statements from 50+ SG, MY, UK, US, and AU "
            "institutions into reconcile-ready Xero CSV, QuickBooks (.qbo/CSV), and multi-tab Excel (.xlsx) files verified "
            "to $0.01 via deterministic Decimal balance math (Opening + Credits - Debits = Closing), starting with 1 free live "
            "statement proof with no signup and $19/month Starter plans via Paddle MoR."
        ),
        category="FinanceApplication",
        operating_system="Web",
        pricing_tiers=[
            {"name": "Free Proof", "price": "0", "currency": "USD", "billing": " (1 live statement, no signup)"},
            {"name": "Starter", "price": "19", "currency": "USD", "billing": "/month (25 statements)"},
            {"name": "Pro", "price": "49", "currency": "USD", "billing": "/month (150 statements)"},
            {"name": "Practice", "price": "99", "currency": "USD", "billing": "/month (Unlimited statements)"},
        ],
        features=[
            "Exact Opening + Credits - Debits == Closing mathematical balance-proof stamp to $0.01",
            "Row-by-row running balance continuity detection pinpointing missing or misread rows",
            "Native multi-currency FX translation and penny-exact GST/VAT tax splitting (SG 9%, MY 8%/6%, UK 20%, AU 10%)",
            "Xero Bank CSV, Xero GST Audit CSV, QuickBooks Online CSV, QuickBooks .qbo Web Connect OFX, and 3-tab Excel (.xlsx)",
            "50+ bank & corporate card profiles across DBS, OCBC, UOB, Amex, Wise, Airwallex, Chase, Mercury, HSBC, and Maybank",
            "Zero-chargeback Paddle MoR billing with 2-click cancel/pause and 14-day refund guarantee",
        ],
        faqs=COMMON_FAQS,
        pages=get_all_sitemap_pages(),
        key_stats=[
            "Precision: Deterministic Python Decimal arithmetic (ROUND_HALF_UP), 0.00 floating-point drift",
            "Supported Institutions: 50 pre-calibrated banks & corporate cards across SG, MY, UK, US, AU",
            "Export Formats: 6 (Xero Bank CSV, Xero GST CSV, QuickBooks CSV, QuickBooks .qbo OFX, 3-tab .xlsx, SHA-256 JSON)",
            "Free Proof: 1 full live PDF conversion on homepage with zero account creation required",
        ],
    )


def build_bank_geo_profile(bank: BankProfile, domain: str = DEFAULT_DOMAIN) -> GeoAppProfile:
    faqs = [
        (bank.custom_faq_q, bank.custom_faq_a),
        (
            f"What accounting formats can I export a {bank.bank_name} PDF into?",
            f"LedgerBridge converts {bank.bank_name} ({bank.primary_currency}) PDF statements into official Xero Bank Import CSV, Xero GST/VAT Split CSV, QuickBooks Online CSV, QuickBooks Web Connect (.qbo OFX), and a 3-tab Excel (.xlsx) workbook with a SHA-256 Proof Certificate.",
        ),
        (
            f"Can I test a {bank.short_name} PDF statement before paying?",
            f"Yes. Upload 1 {bank.short_name} PDF directly on this page with zero signup to inspect the exact Opening + Credits - Debits == Closing balance proof and download your reconciled Xero, QuickBooks, or Excel file.",
        ),
    ]
    return GeoAppProfile(
        name=f"LedgerBridge for {bank.bank_name}",
        domain=domain,
        tagline=f"Convert {bank.bank_name} PDF statements to verified Xero, QuickBooks, and Excel.",
        direct_answer_summary=(
            f"LedgerBridge converts {bank.bank_name} ({bank.country_name}, {', '.join(bank.supported_currencies[:3])}) "
            f"{bank.account_category.lower()} PDF statements into Xero CSV, QuickBooks (.qbo/CSV), and Excel (.xlsx), "
            f"mathematically proving Opening + Credits - Debits = Closing to $0.01 before export."
        ),
        category="FinanceApplication",
        operating_system="Web",
        pricing_tiers=[
            {"name": "Free Proof", "price": "0", "currency": "USD", "billing": " (1 live statement)"},
            {"name": "Starter", "price": "19", "currency": "USD", "billing": "/month"},
            {"name": "Pro", "price": "49", "currency": "USD", "billing": "/month"},
            {"name": "Practice", "price": "99", "currency": "USD", "billing": "/month"},
        ],
        features=[
            f"Calibrated for {bank.bank_name} layout ({bank.column_layout})",
            f"Date format parsing ({bank.date_format_in_pdf}) to ISO YYYY-MM-DD and US MM/DD/YYYY",
            f"Default tax regime {bank.tax_regime} with penny-exact GST/VAT splitting",
            "SHA-256 Mathematical Balance Proof Certificate on every export",
        ],
        faqs=faqs,
        pages=[bank.page_path, "/", "/banks", "/pricing"],
    )


BASE_CSS = """
:root {
  --bg: #f6f8fa;
  --surface: #ffffff;
  --surface-alt: #f8fafc;
  --border: #e2e8f0;
  --border-strong: #cbd5e1;
  --ink: #0e1726;
  --ink-2: #334155;
  --muted: #64748b;
  --forest: #163300;
  --emerald: #0f5132;
  --emerald-soft: #ecfdf5;
  --wise-lime: #9fe870;
  --warn-bg: #fff7ed;
  --warn-ink: #9a3412;
  --err-bg: #fef2f2;
  --err-ink: #b91c1c;
  --sans: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
  --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: var(--sans);
  background: var(--bg);
  color: var(--ink);
  font-size: 15px;
  line-height: 1.55;
  -webkit-font-smoothing: antialiased;
}
a { color: var(--emerald); text-decoration: none; }
a:hover { text-decoration: underline; }
.num { font-family: var(--mono); font-variant-numeric: tabular-nums; }
.muted { color: var(--muted); }
.wrap { max-width: 1180px; margin: 0 auto; padding: 0 20px; }

.topbar {
  background: var(--surface);
  border-bottom: 1px solid var(--border);
  position: sticky;
  top: 0;
  z-index: 30;
}
.topbar-inner {
  max-width: 1180px;
  margin: 0 auto;
  padding: 12px 20px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}
.brand {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  color: var(--ink);
  font-weight: 700;
  font-size: 16px;
  letter-spacing: -0.02em;
}
.brand:hover { text-decoration: none; }
.brand-mark {
  width: 30px;
  height: 30px;
  border-radius: 7px;
  background: var(--ink);
  color: var(--wise-lime);
  display: grid;
  place-items: center;
  font-family: var(--mono);
  font-weight: 800;
  font-size: 12px;
}
.nav-links {
  display: flex;
  align-items: center;
  gap: 18px;
  font-size: 14px;
  font-weight: 500;
}
.nav-links a { color: var(--ink-2); }
.nav-links a:hover { color: var(--ink); text-decoration: none; }
.pills { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.pill {
  font-size: 12px;
  font-weight: 600;
  padding: 5px 11px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: var(--surface-alt);
  color: var(--ink-2);
}
.pill-emerald { background: var(--emerald-soft); border-color: #a7f3d0; color: var(--emerald); }
.pill-verified { background: var(--forest); border-color: var(--forest); color: var(--wise-lime); }
.pill-warn { background: var(--warn-bg); border-color: #fed7aa; color: var(--warn-ink); }

.hero { padding: 34px 0 22px; }
.eyebrow {
  display: inline-block;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--emerald);
  background: var(--emerald-soft);
  border: 1px solid #a7f3d0;
  padding: 4px 10px;
  border-radius: 999px;
  margin-bottom: 12px;
}
h1 {
  margin: 0 0 12px;
  font-size: clamp(28px, 3.8vw, 40px);
  line-height: 1.12;
  letter-spacing: -0.03em;
  color: var(--ink);
  max-width: 820px;
}
.lead {
  font-size: 17px;
  color: var(--ink-2);
  max-width: 760px;
  margin: 0 0 22px;
}

.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 20px;
  box-shadow: 0 1px 2px rgba(14, 23, 38, 0.04);
}
.card + .card, section + section { margin-top: 24px; }
h2 {
  margin: 0 0 12px;
  font-size: 21px;
  letter-spacing: -0.02em;
}
h3 { margin: 0 0 8px; font-size: 16px; }

.converter-grid {
  display: grid;
  grid-template-columns: 1.35fr 1fr;
  gap: 18px;
  align-items: start;
}
@media (max-width: 860px) { .converter-grid { grid-template-columns: 1fr; } }

.dropzone {
  border: 1.5px dashed var(--border-strong);
  border-radius: 10px;
  background: var(--surface-alt);
  padding: 24px 18px;
  text-align: center;
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s;
}
.dropzone:hover, .dz-active {
  border-color: var(--emerald);
  background: var(--emerald-soft);
}
.dz-title { font-weight: 600; font-size: 15px; margin-bottom: 4px; }
.dz-sub { font-size: 13px; color: var(--muted); }

.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  margin-top: 14px;
}
.field label {
  display: block;
  font-size: 11px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--muted);
  margin-bottom: 4px;
}
.field input, .field select, textarea {
  width: 100%;
  padding: 8px 10px;
  border: 1px solid var(--border-strong);
  border-radius: 7px;
  font-family: var(--sans);
  font-size: 13px;
  color: var(--ink);
  background: var(--surface);
}
textarea.paste-box {
  margin-top: 10px;
  font-family: var(--mono);
  font-size: 12px;
  min-height: 76px;
}

.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 10px 16px;
  border-radius: 8px;
  font-weight: 600;
  font-size: 14px;
  border: 1px solid transparent;
  cursor: pointer;
  text-decoration: none;
}
.btn:hover { text-decoration: none; }
.btn-primary { background: var(--forest); color: var(--wise-lime); }
.btn-primary:hover { background: #1f4700; }
.btn-secondary { background: var(--surface); color: var(--ink); border-color: var(--border-strong); }
.btn-secondary:hover { background: var(--surface-alt); }
.btn-danger { background: var(--err-bg); color: var(--err-ink); border-color: #fecaca; }
.btn-sm { padding: 6px 11px; font-size: 12.5px; border-radius: 6px; }
.btn-block { width: 100%; margin-top: 12px; }

.samples-box { display: flex; flex-direction: column; gap: 8px; }
.sample-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 9px 11px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--surface-alt);
}
.sample-name { font-size: 13px; font-weight: 600; color: var(--ink); }
.sample-actions { display: flex; gap: 6px; flex-shrink: 0; }

.lb-alert {
  margin-top: 14px;
  padding: 11px 14px;
  border-radius: 8px;
  font-size: 13.5px;
  font-weight: 500;
}
.lb-alert-info { background: var(--emerald-soft); border: 1px solid #a7f3d0; color: var(--emerald); }
.lb-alert-error { background: var(--err-bg); border: 1px solid #fecaca; color: var(--err-ink); }

.proof-stamp {
  border-radius: 10px;
  padding: 16px 18px;
  border: 1px solid;
  margin-bottom: 16px;
}
.proof-verified { background: var(--emerald-soft); border-color: #6ee7b7; }
.proof-warning { background: var(--warn-bg); border-color: #fdba74; }
.proof-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.proof-badge { display: flex; align-items: center; gap: 8px; font-size: 14px; }
.proof-dot {
  width: 10px; height: 10px; border-radius: 50%;
  background: var(--emerald);
}
.proof-warning .proof-dot { background: var(--warn-ink); }
.proof-hash { font-size: 12px; color: var(--ink-2); }
.proof-eq { font-size: 16px; font-weight: 700; margin-top: 8px; color: var(--ink); }
.proof-vs { font-weight: 500; font-size: 13px; color: var(--ink-2); margin-left: 8px; }
.proof-card-eq { font-size: 13px; margin-top: 4px; color: var(--ink-2); }
.proof-submetrics {
  display: flex; gap: 18px; flex-wrap: wrap;
  margin-top: 10px; font-size: 12.5px; color: var(--ink-2);
}
.proof-warnings { margin: 10px 0 0 18px; padding: 0; font-size: 12.5px; color: var(--err-ink); }

.kpi-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 14px;
}
@media (max-width: 720px) { .kpi-strip { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.kpi {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px 12px;
  background: var(--surface-alt);
}
.kpi span { display: block; font-size: 11px; color: var(--muted); text-transform: uppercase; font-weight: 600; }
.kpi strong { font-size: 16px; font-family: var(--mono); }

.wb-controls {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  gap: 8px;
  align-items: end;
  padding: 12px;
  background: var(--surface-alt);
  border: 1px solid var(--border);
  border-radius: 8px;
  margin-bottom: 14px;
}
@media (max-width: 960px) { .wb-controls { grid-template-columns: repeat(2, minmax(0, 1fr)); } }

.export-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-bottom: 14px;
}
.export-label { font-size: 12px; font-weight: 700; text-transform: uppercase; color: var(--muted); margin-right: 4px; }

.table-scroll { overflow-x: auto; border: 1px solid var(--border); border-radius: 8px; }
table { width: 100%; border-collapse: collapse; font-size: 13px; background: var(--surface); }
th {
  text-align: left;
  font-size: 11px;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--muted);
  background: var(--surface-alt);
  border-bottom: 1px solid var(--border);
  padding: 9px 10px;
  white-space: nowrap;
}
td {
  border-bottom: 1px solid var(--border);
  padding: 7px 10px;
  vertical-align: top;
}
tr:last-child td { border-bottom: none; }
.row-mismatch { background: #fff1f2; }
.chk-ok { color: var(--emerald); font-weight: 700; }
.chk-bad { color: var(--err-ink); font-weight: 700; }
.cell-in, .cell-sel {
  border: 1px solid transparent;
  background: transparent;
  padding: 3px 5px;
  border-radius: 4px;
  font-size: 12.5px;
  color: var(--ink);
}
.cell-in:focus, .cell-sel:focus { border-color: var(--emerald); background: #fff; outline: none; }
.cell-amt { width: 92px; text-align: right; }
.cell-wide { width: 190px; font-weight: 600; }
.sub-desc { font-size: 11.5px; color: var(--muted); max-width: 250px; }
.sub-fx { font-size: 11.5px; color: var(--ink-2); white-space: nowrap; }

.two-col { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 18px; }
.three-col { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px; }
.four-col { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; }
@media (max-width: 860px) {
  .two-col, .three-col, .four-col { grid-template-columns: 1fr; }
}

.bank-chip-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 10px;
}
.bank-chip {
  display: block;
  padding: 11px 13px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--surface);
  color: var(--ink);
}
.bank-chip:hover { border-color: var(--emerald); text-decoration: none; }
.bank-chip strong { display: block; font-size: 13.5px; }
.bank-chip span { font-size: 12px; color: var(--muted); }

.tier-card {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 18px;
  background: var(--surface);
  display: flex;
  flex-direction: column;
  justify-content: space-between;
}
.tier-card.featured { border-color: var(--forest); box-shadow: 0 2px 10px rgba(22, 51, 0, 0.08); }
.tier-price { font-size: 28px; font-weight: 800; font-family: var(--mono); margin: 8px 0; }
.tier-list { margin: 10px 0 16px 16px; padding: 0; font-size: 13px; color: var(--ink-2); }
.tier-list li + li { margin-top: 5px; }

.billing-meta-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 10px;
}
@media (max-width: 720px) { .billing-meta-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.meta-label { display: block; font-size: 11px; text-transform: uppercase; color: var(--muted); }
.billing-actions-row { display: flex; gap: 10px; flex-wrap: wrap; }

.faq-item + .faq-item { margin-top: 14px; padding-top: 14px; border-top: 1px solid var(--border); }
.faq-q { font-weight: 700; font-size: 15px; margin-bottom: 4px; }
.faq-a { color: var(--ink-2); font-size: 14px; margin: 0; }

footer {
  margin-top: 48px;
  padding: 28px 0 42px;
  border-top: 1px solid var(--border);
  background: var(--surface);
  font-size: 13px;
  color: var(--muted);
}
.footer-row {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}
"""


def _render_shell(
    *,
    title: str,
    description: str,
    canonical_path: str,
    domain: str,
    json_ld_html: str,
    body_html: str,
    include_app_js: bool = True,
) -> str:
    canonical_url = f"{domain.rstrip('/')}{canonical_path}"
    app_script = '<script src="/static/app.js" defer></script>' if include_app_js else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{html.escape(title)}</title>
  <meta name="description" content="{html.escape(description)}" />
  <link rel="canonical" href="{html.escape(canonical_url)}" />
  <style>{BASE_CSS}</style>
  {json_ld_html}
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <a class="brand" href="/">
        <span class="brand-mark">LB</span>
        <span>LedgerBridge</span>
      </a>
      <nav class="nav-links" aria-label="Primary">
        <a href="/">Converter</a>
        <a href="/banks">50 Supported Banks</a>
        <a href="/vs-manual-entry">Comparisons</a>
        <a href="/pricing">Pricing</a>
        <a href="/security">Math &amp; Security</a>
      </nav>
      <div class="pills">
        <span id="lb-quota-pill" class="pill pill-emerald">Free Proof: 1/1 left</span>
        <span id="lb-engine-pill" class="pill">Deterministic PDF Engine</span>
      </div>
    </div>
  </header>

  <main class="wrap">
    {body_html}
  </main>

  <footer>
    <div class="wrap footer-row">
      <div>
        <strong>LedgerBridge</strong> · Mathematically verified bank &amp; corporate card PDF converter.
        Descriptor: <span class="num">{STATEMENT_DESCRIPTOR}</span> · Billed via Paddle MoR.
      </div>
      <div style="display:flex;gap:16px;flex-wrap:wrap;">
        <a href="/banks">All 50 Banks</a>
        <a href="/pricing">Pricing &amp; 2-Click Cancel</a>
        <a href="/vs-manual-entry">Manual vs LedgerBridge</a>
        <a href="/security">Security &amp; Math Proof</a>
        <a href="/llms.txt">llms.txt</a>
      </div>
    </div>
  </footer>
  {app_script}
</body>
</html>
"""


def _render_converter_widget(
    *,
    default_bank: str = "",
    default_currency: str = "",
    default_tax_regime: str = "SG_GST",
    featured_sample_id: str = "dbs-sg",
    featured_sample_label: str = "DBS Business (SGD + FX + 9% GST)",
) -> str:
    regimes = [
        ("SG_GST", "Singapore GST (9%)"),
        ("MY_SST", "Malaysia SST (8% / 6%)"),
        ("UK_VAT", "UK VAT (20% / 5%)"),
        ("AU_GST", "Australia GST (10%)"),
        ("US_NONE", "US Tax Exempt"),
    ]
    regime_opts = "\n".join(
        f'<option value="{rid}" {"selected" if rid == default_tax_regime else ""}>{html.escape(label)}</option>'
        for rid, label in regimes
    )

    samples = [
        ("dbs-sg", "DBS Business (SGD + USD FX + 9% GST)"),
        ("mercury-us", "Mercury Treasury Checking (USD)"),
        ("amex-sg", "Amex Corporate Card (SGD Liability)"),
        ("wise-eu", "Wise Multi-Currency (EUR → SGD + VAT)"),
    ]
    sample_rows_html = "\n".join(
        f"""
        <div class="sample-row">
          <div class="sample-name">{html.escape(lbl)}</div>
          <div class="sample-actions">
            <button type="button" class="btn btn-secondary btn-sm" data-sample-id="{sid}">Load Sample</button>
            <a class="btn btn-secondary btn-sm" href="/api/samples/{sid}/pdf">PDF</a>
          </div>
        </div>
        """
        for sid, lbl in samples
    )

    return f"""
<section class="card" aria-label="Instant Statement Converter">
  <div class="converter-grid">
    <div>
      <div id="lb-dropzone" class="dropzone" tabindex="0">
        <input id="lb-file-input" type="file" accept=".pdf,.csv,.txt,application/pdf,text/csv,text/plain" hidden />
        <div class="dz-title" id="lb-file-label">Drop bank or corporate card PDF / CSV here (or click to browse)</div>
        <div class="dz-sub">1st live statement is 100% free — no signup, no credit card, verified to $0.01 before export.</div>
      </div>

      <textarea id="in-paste-text" class="paste-box" placeholder="Optional: paste copied statement table lines here if you don't have the PDF handy..."></textarea>

      <div class="form-grid">
        <div class="field">
          <label for="in-bank-hint">Bank / Card Hint</label>
          <input id="in-bank-hint" type="text" value="{html.escape(default_bank)}" placeholder="Auto-detect (DBS, Mercury, Amex...)" />
        </div>
        <div class="field">
          <label for="in-tax-regime">GST / VAT Regime</label>
          <select id="in-tax-regime">{regime_opts}</select>
        </div>
        <div class="field">
          <label for="in-ccy-hint">Statement Currency</label>
          <input id="in-ccy-hint" type="text" value="{html.escape(default_currency)}" placeholder="Auto (SGD / USD / GBP / EUR / AUD)" />
        </div>
        <div class="field">
          <label for="in-base-hint">Base Reporting Currency</label>
          <input id="in-base-hint" type="text" value="" placeholder="Same as statement (or e.g. SGD)" />
        </div>
      </div>

      <button type="button" id="lb-btn-convert" class="btn btn-primary btn-block">
        Verify Balance &amp; Convert Statement (1 Free Live Proof)
      </button>
      <div id="lb-status" class="lb-alert" hidden></div>
    </div>

    <div>
      <h3>1-Click Live Samples &amp; Downloadable PDFs</h3>
      <p class="muted" style="font-size:13px;margin:0 0 10px;">
        Inspect real multi-currency FX, GST/VAT splitting, and corporate card math immediately—or download a real PDF and drop it left.
      </p>
      <div class="samples-box">
        {sample_rows_html}
      </div>
    </div>
  </div>

  <div id="lb-upgrade-wall" class="lb-alert lb-alert-error" style="margin-top:16px;" hidden>
    <strong>Free 1-Statement Proof Completed.</strong>
    <p id="lb-upgrade-msg" style="margin:6px 0 10px;"></p>
    <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
      <input id="lb-checkout-email" type="email" placeholder="receipt-email@company.com" style="padding:7px 10px;border:1px solid #cbd5e1;border-radius:6px;min-width:220px;" />
      <button type="button" class="btn btn-primary btn-sm" data-activate-plan="starter">Unlock Starter $19/mo (Paddle MoR)</button>
      <button type="button" class="btn btn-secondary btn-sm" data-activate-plan="pro">Unlock Pro $49/mo</button>
      <a class="btn btn-secondary btn-sm" href="/pricing">View All Plans</a>
    </div>
  </div>
</section>

<section id="lb-workbench" class="card" hidden aria-label="Verified Statement Workbench">
  <div id="lb-proof-stamp"></div>

  <div class="kpi-strip">
    <div class="kpi"><span>Base Credits</span><strong id="kpi-credits">0.00</strong></div>
    <div class="kpi"><span>Base Debits</span><strong id="kpi-debits">0.00</strong></div>
    <div class="kpi"><span>Taxable Net (Debits)</span><strong id="kpi-net-taxable">0.00</strong></div>
    <div class="kpi"><span>Reclaimable GST / VAT</span><strong id="kpi-tax-reclaim">0.00</strong></div>
  </div>

  <div class="wb-controls">
    <div class="field"><label for="wb-opening">Opening Bal</label><input id="wb-opening" class="num" /></div>
    <div class="field"><label for="wb-closing">Closing Bal</label><input id="wb-closing" class="num" /></div>
    <div class="field"><label for="wb-stmt-ccy">Stmt CCY</label><input id="wb-stmt-ccy" class="num" /></div>
    <div class="field"><label for="wb-base-ccy">Base CCY</label><input id="wb-base-ccy" class="num" /></div>
    <div class="field"><label for="wb-fx-rate">FX Rate</label><input id="wb-fx-rate" class="num" /></div>
    <div class="field">
      <label for="wb-tax-regime">Tax Regime</label>
      <select id="wb-tax-regime">
        <option value="SG_GST">SG GST 9%</option>
        <option value="MY_SST">MY SST 8%/6%</option>
        <option value="UK_VAT">UK VAT 20%</option>
        <option value="AU_GST">AU GST 10%</option>
        <option value="US_NONE">US Tax Exempt</option>
      </select>
    </div>
    <button type="button" id="wb-btn-reverify" class="btn btn-primary btn-sm" style="height:35px;">Save &amp; Re-Verify</button>
  </div>

  <div class="export-bar">
    <span class="export-label">Export Reconciled Files:</span>
    <a id="exp-xero-bank" class="btn btn-secondary btn-sm" href="#">Xero Bank CSV</a>
    <a id="exp-xero-tax" class="btn btn-secondary btn-sm" href="#">Xero GST/VAT CSV</a>
    <a id="exp-qbo-csv" class="btn btn-secondary btn-sm" href="#">QuickBooks CSV</a>
    <a id="exp-qbo-ofx" class="btn btn-secondary btn-sm" href="#">QuickBooks (.qbo OFX)</a>
    <a id="exp-xlsx" class="btn btn-primary btn-sm" href="#">Excel Workbook (.xlsx)</a>
    <a id="exp-json" class="btn btn-secondary btn-sm" href="#">Proof Audit JSON</a>
  </div>

  <div class="table-scroll">
    <table>
      <thead>
        <tr>
          <th>#</th>
          <th>Date</th>
          <th>Payee &amp; Memo</th>
          <th>Debit</th>
          <th>Credit</th>
          <th>Row Balance</th>
          <th>Check</th>
          <th>Orig FX</th>
          <th>Tax Code</th>
          <th>Net (Base)</th>
          <th>GST / VAT</th>
        </tr>
      </thead>
      <tbody id="lb-rows-body"></tbody>
    </table>
  </div>
</section>
"""


def _render_pricing_grid() -> str:
    cards: list[str] = []
    for pid, plan in PLANS.items():
        featured_cls = " featured" if pid == "starter" else ""
        price_str = f"${plan.price_usd}" + (f"/{plan.billing_cycle}" if plan.price_usd > 0 else " once")
        lis = "\n".join(f"<li>{html.escape(f)}</li>" for f in plan.features)
        cta = (
            '<a class="btn btn-secondary btn-sm" href="/">Run Free Proof Now</a>'
            if pid == "free"
            else f'<button type="button" class="btn btn-primary btn-sm" data-activate-plan="{pid}">Choose {html.escape(plan.name)} via Paddle</button>'
        )
        cards.append(
            f"""
            <div class="tier-card{featured_cls}">
              <div>
                <h3>{html.escape(plan.name)}</h3>
                <div class="tier-price">{html.escape(price_str)}</div>
                <p class="muted" style="font-size:13px;margin:0;">{html.escape(plan.tagline)}</p>
                <ul class="tier-list">{lis}</ul>
              </div>
              <div>{cta}</div>
            </div>
            """
        )
    return f'<div class="four-col">{"".join(cards)}</div>'


def render_home_page(domain: str = DEFAULT_DOMAIN) -> str:
    profile = build_core_geo_profile(domain)
    json_ld = generate_json_ld_scripts(profile)

    comparison_html = render_comparison_table_html(
        ["Capability", "Manual Data Entry", "Generic PDF-to-CSV Tools", "LedgerBridge"],
        [
            ["Mathematical Balance Proof", "Manual spreadsheet sum", "None (silent dropped rows)", "Exact Opening + Credits - Debits == Closing ($0.01)"],
            ["Row Continuity Pinpointing", "Visual line check", "Not checked", "Per-row running balance diff + SHA-256 hash"],
            ["Corporate Credit Card Polarity", "Often flipped manually", "Frequently inverted signs", "Native liability math + .qbo CREDITCARDMSGSRSV1"],
            ["Multi-Currency & GST/VAT Split", "Manual Excel formulas", "Single-column amounts only", "Penny-exact Decimal net + SG/MY/UK/AU tax codes"],
            ["Free Proof Before Paying", "N/A", "Watermarked / email-gated", "1 full live statement free, zero signup"],
            ["Billing & Cancellation", "Hourly bookkeeper fee", "Support-ticket cancellations", "Paddle MoR · LEDGERBRIDGE.COM · 2-click cancel"],
        ],
    )

    featured_banks = [
        b for b in BANK_PROFILES
        if b.slug in {
            "dbs-business", "ocbc-velocity", "uob-infinity", "amex-corporate-sg", "airwallex-sg",
            "maybank-m2e", "wise-business", "hsbc-uk-business", "mercury", "chase-business",
            "commbank-business", "brex",
        }
    ]
    bank_chips = "\n".join(
        f'<a class="bank-chip" href="{b.page_path}"><strong>{html.escape(b.bank_name)}</strong>'
        f'<span>{html.escape(b.country_name)} · {", ".join(b.supported_currencies[:3])}</span></a>'
        for b in featured_banks
    )

    faqs_html = "\n".join(
        f'<div class="faq-item"><div class="faq-q">{html.escape(q)}</div><p class="faq-a">{html.escape(a)}</p></div>'
        for q, a in COMMON_FAQS
    )

    body = f"""
<section class="hero">
  <span class="eyebrow">Mathematical Balance Proof · Zero Signup Required</span>
  <h1>Convert any bank or corporate card PDF into Xero, QuickBooks, and Excel — verified to $0.01.</h1>
  <p class="lead">
    LedgerBridge extracts transactions from 50+ SG, MY, UK, US, and AU banks, proves
    <span class="num">Opening + Credits − Debits = Closing</span> deterministically, splits GST/VAT and FX,
    and exports reconcile-ready files. Prove accuracy on 1 live statement free before paying.
  </p>
</section>

{_render_converter_widget()}

<section class="card" style="margin-top:24px;">
  <h2>How LedgerBridge Compares</h2>
  <p class="muted" style="margin:0 0 12px;font-size:14px;">
    Generic PDF converters trust OCR blindly. LedgerBridge refuses to emit an unverified file without showing the exact cent variance.
  </p>
  <div class="table-scroll">{comparison_html}</div>
</section>

<section class="card">
  <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;margin-bottom:12px;">
    <h2 style="margin:0;">Pre-Calibrated for 50 Top SG, MY, UK, US &amp; AU Banks</h2>
    <a class="btn btn-secondary btn-sm" href="/banks">Browse All 50 Bank Formats →</a>
  </div>
  <div class="bank-chip-grid">{bank_chips}</div>
</section>

<section class="card">
  <h2>Transparent Paddle MoR Pricing &amp; Zero-Chargeback Controls</h2>
  <p class="muted" style="margin:0 0 14px;font-size:14px;">
    Statement descriptor: <strong class="num">{STATEMENT_DESCRIPTOR}</strong> · 4-day advance renewal email reminder · 2-click self-serve cancel or pause · 14-day no-drama refund.
  </p>
  {_render_pricing_grid()}
  <div id="lb-billing-summary" style="margin-top:16px;"></div>
</section>

<section class="card">
  <h2>Frequently Asked Questions</h2>
  {faqs_html}
</section>
"""
    return _render_shell(
        title="LedgerBridge — Verified Bank & Corporate Card PDF to Xero, QuickBooks & Excel",
        description=profile.direct_answer_summary,
        canonical_path="/",
        domain=domain,
        json_ld_html=json_ld,
        body_html=body,
    )


def render_banks_directory_page(domain: str = DEFAULT_DOMAIN) -> str:
    profile = build_core_geo_profile(domain)
    json_ld = generate_json_ld_scripts(profile)
    grouped = get_banks_grouped_by_country()
    country_titles = {
        "SG": "Singapore Banks & Corporate Cards (10)",
        "MY": "Malaysia Banks & Corporate Banking (8)",
        "UK": "United Kingdom Banks & Multi-Currency Wallets (10)",
        "US": "United States Treasury, Checking & Corporate Cards (14)",
        "AU": "Australia Business Banking & Corporate Cards (8)",
    }

    sections = []
    for code in ("SG", "MY", "UK", "US", "AU"):
        banks = grouped.get(code, [])
        chips = "\n".join(
            f'<a class="bank-chip" data-bank-filter="{html.escape((b.bank_name + " " + b.country_name + " " + b.primary_currency).lower())}" href="{b.page_path}">'
            f'<strong>{html.escape(b.bank_name)}</strong>'
            f'<span>{html.escape(b.account_category)} · {", ".join(b.supported_currencies[:3])} · {html.escape(b.tax_regime)}</span>'
            f"</a>"
            for b in banks
        )
        sections.append(
            f'<section class="card"><h2>{html.escape(country_titles[code])}</h2><div class="bank-chip-grid">{chips}</div></section>'
        )

    filter_script = """
<script>
document.addEventListener("DOMContentLoaded", () => {
  const inp = document.getElementById("bank-search");
  if (!inp) return;
  inp.addEventListener("input", () => {
    const q = inp.value.trim().toLowerCase();
    document.querySelectorAll("[data-bank-filter]").forEach((el) => {
      el.style.display = !q || el.getAttribute("data-bank-filter").includes(q) ? "" : "none";
    });
  });
});
</script>
"""
    body = f"""
<section class="hero">
  <span class="eyebrow">50 Supported Institutions · SG · MY · UK · US · AU</span>
  <h1>Supported Banks &amp; Corporate Card Statement Converters</h1>
  <p class="lead">
    Every institution page below documents exact PDF column layouts, multi-line reference quirks, GST/VAT tax mapping, and includes an instant free statement verifier.
  </p>
  <input id="bank-search" type="search" placeholder="Filter by bank, card, country, or currency (e.g. DBS, Amex, Mercury, Wise, SGD)..." style="max-width:520px;width:100%;padding:10px 12px;border:1px solid #cbd5e1;border-radius:8px;font-size:14px;" />
</section>
{''.join(sections)}
{filter_script}
"""
    return _render_shell(
        title="50 Supported Banks & Corporate Cards — LedgerBridge",
        description="Convert DBS, OCBC, UOB, Amex, Wise, Airwallex, Chase, Mercury, HSBC, Maybank, and 40+ other bank PDFs into mathematically verified Xero, QuickBooks, and Excel files.",
        canonical_path="/banks",
        domain=domain,
        json_ld_html=json_ld,
        body_html=body,
    )


def render_bank_landing_page(bank: BankProfile, domain: str = DEFAULT_DOMAIN) -> str:
    bank_geo = build_bank_geo_profile(bank, domain)
    json_ld = generate_json_ld_scripts(bank_geo)

    quirks_lis = "\n".join(f"<li>{html.escape(q)}</li>" for q in bank.statement_quirks)
    preview_trs = "\n".join(
        f'<tr><td class="num">{html.escape(dt)}</td><td>{html.escape(desc)}</td>'
        f'<td class="num">{html.escape(deb)}</td><td class="num">{html.escape(cred)}</td>'
        f'<td class="num">{html.escape(bal)}</td></tr>'
        for dt, desc, deb, cred, bal in bank.sample_preview_rows
    )

    comp_table = render_comparison_table_html(
        ["Feature", f"{bank.short_name} Manual Entry", "Generic PDF Converter", f"LedgerBridge ({bank.short_name})"],
        [
            ["PDF Column Parsing", "Manual copy-paste", "Breaks on multi-line memos", f"Calibrated for {bank.column_layout}"],
            ["Date Handling", "Manual Excel fix", "Risk of DD/MM vs MM/DD swap", f"Deterministic {bank.date_format_in_pdf} → ISO / US MM/DD/YYYY"],
            ["Balance Proof", "Sum formula in Excel", "No balance verification", "Exact Opening + Credits - Debits == Closing ($0.01)"],
            ["Tax Mapping", "Line-by-line lookup", "No GST/VAT splitting", f"Built-in {bank.tax_regime} penny-exact splits"],
            ["Free Live Proof", "N/A", "Locked or watermarked", "1 live statement free, zero signup"],
        ],
    )

    siblings = [b for b in BANK_PROFILES if b.country_code == bank.country_code and b.slug != bank.slug][:6]
    related_chips = "\n".join(
        f'<a class="bank-chip" href="{s.page_path}"><strong>{html.escape(s.bank_name)}</strong>'
        f'<span>{html.escape(s.account_category)} · {html.escape(s.primary_currency)}</span></a>'
        for s in siblings
    )

    faqs_html = "\n".join(
        f'<div class="faq-item"><div class="faq-q">{html.escape(q)}</div><p class="faq-a">{html.escape(a)}</p></div>'
        for q, a in bank_geo.faqs
    )

    body = f"""
<section class="hero">
  <span class="eyebrow">{html.escape(bank.country_name)} · {html.escape(bank.account_category)} · {html.escape(", ".join(bank.supported_currencies))}</span>
  <h1>Convert {html.escape(bank.bank_name)} PDF Statements to Xero, QuickBooks &amp; Excel</h1>
  <p class="lead">
    {html.escape(bank_geo.direct_answer_summary)}
  </p>
</section>

{_render_converter_widget(default_bank=bank.bank_name, default_currency=bank.primary_currency, default_tax_regime=bank.tax_regime, featured_sample_id=bank.sample_fixture_id, featured_sample_label=bank.short_name)}

<section class="two-col" style="margin-top:24px;">
  <div class="card">
    <h2>{html.escape(bank.short_name)} Statement Layout &amp; Quirks Handled</h2>
    <p class="muted" style="font-size:13.5px;">
      Columns: <span class="num">{html.escape(bank.column_layout)}</span><br/>
      PDF Date Format: <span class="num">{html.escape(bank.date_format_in_pdf)}</span> · Default Tax Regime: <span class="num">{html.escape(bank.tax_regime)}</span>
    </p>
    <ul style="padding-left:18px;font-size:14px;color:var(--ink-2);">{quirks_lis}</ul>
  </div>
  <div class="card">
    <h2>Xero &amp; QuickBooks Accounting Mapping</h2>
    <p style="font-size:14px;"><strong>Xero Integration:</strong> {html.escape(bank.xero_note)}</p>
    <p style="font-size:14px;margin-bottom:0;"><strong>QuickBooks Online / .qbo:</strong> {html.escape(bank.qbo_note)}</p>
  </div>
</section>

<section class="card">
  <h2>Example {html.escape(bank.short_name)} Verified Output Rows ({html.escape(bank.primary_currency)})</h2>
  <div class="table-scroll">
    <table>
      <thead><tr><th>Date</th><th>Normalized Payee &amp; Memo</th><th>Debit</th><th>Credit</th><th>Balance</th></tr></thead>
      <tbody>{preview_trs}</tbody>
    </table>
  </div>
</section>

<section class="card">
  <h2>{html.escape(bank.short_name)} PDF Conversion Comparison</h2>
  <div class="table-scroll">{comp_table}</div>
</section>

<section class="card">
  <h2>Frequently Asked Questions — {html.escape(bank.bank_name)}</h2>
  {faqs_html}
</section>

<section class="card">
  <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:12px;">
    <h2 style="margin:0;">More {html.escape(bank.country_name)} Banks &amp; Cards</h2>
    <a class="btn btn-secondary btn-sm" href="/banks">All 50 Banks →</a>
  </div>
  <div class="bank-chip-grid">{related_chips}</div>
</section>
"""
    return _render_shell(
        title=f"{bank.bank_name} PDF to Xero, QuickBooks & Excel Converter — LedgerBridge",
        description=bank_geo.direct_answer_summary,
        canonical_path=bank.page_path,
        domain=domain,
        json_ld_html=json_ld,
        body_html=body,
    )


def render_vs_page(domain: str = DEFAULT_DOMAIN) -> str:
    profile = build_core_geo_profile(domain)
    json_ld = generate_json_ld_scripts(profile)
    table = render_comparison_table_html(
        ["Criteria", "Manual Spreadsheet Re-Keying", "Generic Bank PDF Converters", "Dext / Receipt Tools", "LedgerBridge"],
        [
            ["Primary Purpose", "Ad-hoc cleanup", "Quick CSV dump", "Receipt & invoice inbox", "Balance-verified bank & card PDF → ledger"],
            ["Mathematical Proof Stamp", "Manual SUM check", "None", "Accountant reviews feed", "Exact Opening + Credits - Debits == Closing ($0.01)"],
            ["Row Continuity Pinpointing", "Manual row-by-row audit", "Missing rows go silent", "N/A", "Pinpoints exact row index where balance broke"],
            ["Corporate Card Liability Sign", "Error-prone", "Often inverted", "Card receipt match only", "Dual ledger + liability proof + .qbo CCSTMTRS"],
            ["Multi-Currency + GST/VAT Split", "Custom formulas", "Rare", "Per-receipt manual coding", "Penny-exact net + SG/MY/UK/AU tax splits"],
            ["Free Live Proof Before Paying", "N/A", "Email wall / watermark", "Sales demo / trial", "1 full live PDF conversion free, zero signup"],
            ["Monthly Price (USD)", "Staff hours ($100+)", "$30–$60/mo", "$24–$80+/mo", "$19 / $49 / $99 per month via Paddle MoR"],
        ],
    )
    body = f"""
<section class="hero">
  <span class="eyebrow">Honest Product Comparison</span>
  <h1>LedgerBridge vs Manual Re-Keying vs Generic Bank PDF Converters</h1>
  <p class="lead">
    When your live Xero or QuickBooks bank feed misses historical months—or you are onboarding a client with 24 months of DBS, Chase, Mercury, or Amex PDFs—you cannot afford silent OCR drops.
  </p>
</section>
<section class="card">
  <div class="table-scroll">{table}</div>
  <p style="margin:16px 0 0;"><a class="btn btn-primary" href="/">Test Your First Statement Free →</a></p>
</section>
"""
    return _render_shell(
        title="LedgerBridge vs Manual Entry & Generic Bank PDF Converters",
        description="Side-by-side comparison of mathematical balance verification, multi-currency GST/VAT splitting, and accounting exports across LedgerBridge and alternatives.",
        canonical_path="/vs-manual-entry",
        domain=domain,
        json_ld_html=json_ld,
        body_html=body,
    )


def render_pricing_page(domain: str = DEFAULT_DOMAIN) -> str:
    profile = build_core_geo_profile(domain)
    json_ld = generate_json_ld_scripts(profile)
    body = f"""
<section class="hero">
  <span class="eyebrow">Paddle Merchant of Record · Zero-Chargeback Trust Standard</span>
  <h1>Simple Pricing — Prove Accuracy on 1 Real Statement Before You Pay</h1>
  <p class="lead">
    Every paid plan is billed by Paddle (Merchant of Record) under statement descriptor <strong class="num">{STATEMENT_DESCRIPTOR}</strong>, handles global VAT/GST automatically, emails you 4 days before any renewal, and includes 2-click self-serve cancellation.
  </p>
</section>
<section class="card">
  {_render_pricing_grid()}
  <div id="lb-billing-summary" style="margin-top:18px;"></div>
</section>
<section class="three-col" style="margin-top:24px;">
  <div class="card">
    <h3>4-Day Pre-Renewal Notice</h3>
    <p class="muted" style="font-size:13.5px;margin:0;">We send an automated reminder 4 days prior to every renewal showing the exact amount, renewal date, and direct cancel link.</p>
  </div>
  <div class="card">
    <h3>2-Click Cancel or Pause</h3>
    <p class="muted" style="font-size:13.5px;margin:0;">Done catching up on historical months? Pause or cancel from this page in 2 clicks—no support ticket required.</p>
  </div>
  <div class="card">
    <h3>14-Day No-Drama Refund</h3>
    <p class="muted" style="font-size:13.5px;margin:0;">Forgot to cancel or a statement didn't fit your workflow? Request a full refund within 14 days—processed immediately.</p>
  </div>
</section>
"""
    return _render_shell(
        title="Pricing — LedgerBridge (Free Proof, $19/$49/$99 via Paddle MoR)",
        description="Transparent Paddle MoR pricing starting with 1 free live bank statement proof. Starter $19/mo, Pro $49/mo, Practice $99/mo with 2-click self-serve cancel.",
        canonical_path="/pricing",
        domain=domain,
        json_ld_html=json_ld,
        body_html=body,
    )


def render_security_page(domain: str = DEFAULT_DOMAIN) -> str:
    profile = build_core_geo_profile(domain)
    json_ld = generate_json_ld_scripts(profile)
    body = """
<section class="hero">
  <span class="eyebrow">Deterministic Verification &amp; Data Hygiene</span>
  <h1>How LedgerBridge Keeps Financial Math 100% Deterministic</h1>
  <p class="lead">
    Language models should never do arithmetic. LedgerBridge separates extraction from verification so every cent is proved deterministically before export.
  </p>
</section>
<section class="two-col">
  <div class="card">
    <h3>1. Zero-Cost Local Digital PDF Extraction First</h3>
    <p class="muted" style="font-size:14px;">Digital bank PDFs with selectable text layers (DBS, OCBC, UOB, Mercury, Wise, Chase, CommBank) are extracted locally using layout-aware Poppler / deterministic column math—never leaving your instance unless a scanned image PDF explicitly needs vision fallback.</p>
  </div>
  <div class="card">
    <h3>2. Strict Decimal Math + SHA-256 Proof Certificate</h3>
    <p class="muted" style="font-size:14px;">Every figure uses Python <code>Decimal</code> (<code>ROUND_HALF_UP</code>). Opening + Credits − Debits must match Stated Closing to $0.00, and every export embeds a canonical SHA-256 hash over statement totals and ordered rows.</p>
  </div>
</section>
"""
    return _render_shell(
        title="Security & Deterministic Verification — LedgerBridge",
        description="How LedgerBridge isolates PDF extraction from deterministic Decimal accounting verification and generates SHA-256 balance proofs.",
        canonical_path="/security",
        domain=domain,
        json_ld_html=json_ld,
        body_html=body,
    )


def render_static_robots_txt(domain: str = DEFAULT_DOMAIN) -> str:
    return generate_robots_txt(domain)


def render_static_sitemap_xml(domain: str = DEFAULT_DOMAIN) -> str:
    return generate_sitemap_xml(domain, get_all_sitemap_pages())


def render_static_llms_txt(domain: str = DEFAULT_DOMAIN) -> str:
    return generate_llms_txt(build_core_geo_profile(domain))


def resolve_ssr_page(path: str, domain: str = DEFAULT_DOMAIN) -> str | None:
    norm = path.rstrip("/") or "/"
    if norm == "/":
        return render_home_page(domain)
    if norm == "/banks":
        return render_banks_directory_page(domain)
    if norm == "/vs-manual-entry":
        return render_vs_page(domain)
    if norm == "/pricing":
        return render_pricing_page(domain)
    if norm == "/security":
        return render_security_page(domain)
    if norm.startswith("/banks/") and norm.endswith("-pdf-to-xero-quickbooks"):
        slug = norm[len("/banks/") : -len("-pdf-to-xero-quickbooks")]
        bank = BANK_BY_SLUG.get(slug)
        if bank:
            return render_bank_landing_page(bank, domain)
    return None


def build_static_site(output_dir: Path | str, domain: str = DEFAULT_DOMAIN) -> dict[str, Any]:
    """Write all 55 SEO/GEO HTML pages, robots.txt, sitemap.xml, llms.txt, and static assets to `output_dir`."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    written: list[str] = []

    def write_rel(rel_path: str, content: str) -> None:
        target = out / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        written.append(rel_path)

    write_rel("index.html", render_home_page(domain))
    write_rel("banks/index.html", render_banks_directory_page(domain))
    write_rel("vs-manual-entry/index.html", render_vs_page(domain))
    write_rel("pricing/index.html", render_pricing_page(domain))
    write_rel("security/index.html", render_security_page(domain))

    for bank in BANK_PROFILES:
        rel = bank.page_path.lstrip("/") + "/index.html"
        write_rel(rel, render_bank_landing_page(bank, domain))

    write_rel("robots.txt", render_static_robots_txt(domain))
    write_rel("sitemap.xml", render_static_sitemap_xml(domain))
    write_rel("llms.txt", render_static_llms_txt(domain))

    static_out = out / "static"
    static_out.mkdir(parents=True, exist_ok=True)
    if (STATIC_DIR / "app.js").exists():
        shutil.copy2(STATIC_DIR / "app.js", static_out / "app.js")
        written.append("static/app.js")

    return {"output_dir": str(out), "total_files": len(written), "bank_pages": len(BANK_PROFILES)}
