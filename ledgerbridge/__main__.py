"""CLI entrypoint for LedgerBridge: serve, build-static, verify."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .claude_extractor import extract_statement
from .math_engine import parse_decimal, verify_statement_balance
from .seo_pages import DEFAULT_DOMAIN, build_static_site
from .server import serve


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ledgerbridge",
        description="LedgerBridge — Mathematically verified bank & corporate card statement converter.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_serve = sub.add_parser("serve", help="Run the LedgerBridge SSR & API server.")
    p_serve.add_argument("--host", default=os.environ.get("LEDGERBRIDGE_HOST", "127.0.0.1"))
    p_serve.add_argument("--port", type=int, default=int(os.environ.get("LEDGERBRIDGE_PORT", "8770")))
    p_serve.add_argument("--db", default=os.environ.get("LEDGERBRIDGE_DB", "ledgerbridge.sqlite3"))
    p_serve.add_argument("--domain", default=DEFAULT_DOMAIN)

    p_static = sub.add_parser("build-static", help="Generate all 50+ SEO/GEO HTML pages, robots.txt, sitemap.xml, llms.txt.")
    p_static.add_argument("--out", default="dist")
    p_static.add_argument("--domain", default=DEFAULT_DOMAIN)

    p_verify = sub.add_parser("verify", help="Verify a local bank/card PDF or CSV statement from the CLI.")
    p_verify.add_argument("file", help="Path to PDF, CSV, or TXT bank statement.")
    p_verify.add_argument("--bank", default="")
    p_verify.add_argument("--currency", default="")
    p_verify.add_argument("--base-currency", default="")
    p_verify.add_argument("--fx-rate", default="1")
    p_verify.add_argument("--tax-regime", default="")

    args = parser.parse_args(argv)

    if args.cmd == "serve":
        serve(host=args.host, port=args.port, db_path=args.db, domain=args.domain)
        return 0

    if args.cmd == "build-static":
        summary = build_static_site(args.out, domain=args.domain)
        print(json.dumps(summary, indent=2))
        return 0

    if args.cmd == "verify":
        p = Path(args.file)
        raw = p.read_bytes()
        parsed, usage = extract_statement(
            filename=p.name,
            mime_type="application/pdf" if p.suffix.lower() == ".pdf" else "text/plain",
            raw_bytes=raw,
            bank_hint=args.bank,
            currency_hint=args.currency,
            base_currency_hint=args.base_currency,
            tax_regime_hint=args.tax_regime,
        )
        proof = verify_statement_balance(
            bank_name=parsed.bank_name,
            account_type=parsed.account_type,
            statement_currency=parsed.statement_currency,
            base_currency=parsed.base_currency,
            fx_rate_statement_to_base=parse_decimal(args.fx_rate, "1"),
            tax_regime=parsed.tax_regime,
            opening_balance=parsed.opening_balance,
            stated_closing=parsed.closing_balance,
            rows=parsed.rows,
        )
        print(
            json.dumps(
                {
                    "bank_name": parsed.bank_name,
                    "extraction_mode": usage.mode,
                    "proof": proof.to_dict(),
                },
                indent=2,
            )
        )
        return 0 if proof.verified else 2

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
