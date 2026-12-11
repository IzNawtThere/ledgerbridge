import json
import unittest
from decimal import Decimal
from unittest.mock import patch

from ledgerbridge.claude_extractor import extract_statement
from ledgerbridge.math_engine import parse_decimal, verify_statement_balance
from ledgerbridge.pdf_parser import (
    _extract_pdf_text_pure_python,
    build_simple_pdf,
    parse_csv_statement,
    parse_statement_text,
)
from ledgerbridge.sample_statements import SAMPLE_STATEMENTS, generate_sample_pdf_bytes


class TestPdfAndSamples(unittest.TestCase):
    def test_all_builtin_samples_verify_to_zero_discrepancy(self):
        from ledgerbridge.models import TransactionRow

        for sample_id, s in SAMPLE_STATEMENTS.items():
            rows = [
                TransactionRow(
                    id=f"r{i}",
                    row_index=i,
                    date=r["date"],
                    payee=r["payee"],
                    description=r["description"],
                    debit=parse_decimal(r["debit"]),
                    credit=parse_decimal(r["credit"]),
                    stated_balance=parse_decimal(r["stated_balance"]) if r.get("stated_balance") is not None else None,
                    tax_code=r["tax_code"],
                )
                for i, r in enumerate(s["rows"], start=1)
            ]
            proof = verify_statement_balance(
                bank_name=s["bank_name"],
                account_type=s["account_type"],
                statement_currency=s["statement_currency"],
                base_currency=s["base_currency"],
                fx_rate_statement_to_base=parse_decimal(s["fx_rate_statement_to_base"], "1"),
                tax_regime=s["tax_regime"],
                opening_balance=parse_decimal(s["opening_balance"]),
                stated_closing=parse_decimal(s["closing_balance"]),
                rows=rows,
            )
            self.assertTrue(proof.verified, f"Sample {sample_id} failed math proof: {proof.warnings}")
            self.assertEqual(proof.discrepancy, Decimal("0.00"))

    def test_generated_sample_pdfs_parse_deterministically_at_zero_cost(self):
        for sample_id in SAMPLE_STATEMENTS:
            fname, pdf_bytes = generate_sample_pdf_bytes(sample_id)
            self.assertTrue(pdf_bytes.startswith(b"%PDF-1.4"))
            parsed, usage = extract_statement(
                filename=fname,
                mime_type="application/pdf",
                raw_bytes=pdf_bytes,
            )
            self.assertEqual(usage.mode, "deterministic_pdf")
            self.assertEqual(usage.estimated_cost_usd, 0.0)
            proof = verify_statement_balance(
                bank_name=parsed.bank_name,
                account_type=parsed.account_type,
                statement_currency=parsed.statement_currency,
                base_currency=parsed.base_currency,
                fx_rate_statement_to_base=Decimal("1"),
                tax_regime=parsed.tax_regime,
                opening_balance=parsed.opening_balance,
                stated_closing=parsed.closing_balance,
                rows=parsed.rows,
            )
            self.assertTrue(
                proof.verified,
                f"Sample PDF {sample_id} failed verification: {proof.warnings} / eq={proof.equation_display}",
            )
            self.assertEqual(proof.discrepancy, Decimal("0.00"))
            self.assertEqual(len(parsed.rows), len(SAMPLE_STATEMENTS[sample_id]["rows"]))

    def test_pure_python_pdf_fallback_when_pdftotext_missing(self):
        _, pdf_bytes = generate_sample_pdf_bytes("mercury-us")
        text = _extract_pdf_text_pure_python(pdf_bytes)
        self.assertIn("MERCURY", text)
        self.assertIn("ANTHROPIC API", text)
        parsed = parse_statement_text(text)
        self.assertGreaterEqual(len(parsed.rows), 6)

    def test_csv_upload_parses_cleanly(self):
        csv_body = (
            "Date,Description,Debit,Credit,Balance\n"
            "2026-11-01,Opening Stripe Payout,,5000.00,15000.00\n"
            "2026-11-04,AWS Cloud,250.00,,14750.00\n"
        )
        parsed = parse_csv_statement(csv_body, bank_hint="DBS Bank", currency_hint="SGD")
        self.assertEqual(parsed.opening_balance, Decimal("10000.00"))
        self.assertEqual(parsed.closing_balance, Decimal("14750.00"))
        proof = verify_statement_balance(
            bank_name=parsed.bank_name,
            account_type=parsed.account_type,
            statement_currency=parsed.statement_currency,
            base_currency=parsed.base_currency,
            fx_rate_statement_to_base=Decimal("1"),
            tax_regime=parsed.tax_regime,
            opening_balance=parsed.opening_balance,
            stated_closing=parsed.closing_balance,
            rows=parsed.rows,
        )
        self.assertTrue(proof.verified)

    def test_scanned_pdf_escalates_to_claude_when_api_key_present(self):
        empty_pdf = build_simple_pdf([["   "]])
        fake_response = json.dumps(
            {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "bank_name": "OCBC Velocity",
                                "account_name": "OCBC SGD",
                                "account_number_masked": "****1122",
                                "account_type": "bank_account",
                                "statement_currency": "SGD",
                                "statement_period": "Nov 2026",
                                "opening_balance": "1000.00",
                                "closing_balance": "1400.00",
                                "rows": [
                                    {
                                        "date": "2026-11-05",
                                        "payee": "Client Deposit",
                                        "description": "FAST Deposit",
                                        "reference": "F-1",
                                        "debit": "0.00",
                                        "credit": "400.00",
                                        "stated_balance": "1400.00",
                                    }
                                ],
                            }
                        ),
                    }
                ],
                "usage": {"input_tokens": 1200, "output_tokens": 250, "cache_read_input_tokens": 800},
            }
        ).encode("utf-8")

        class _MockResp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return fake_response

        dummy_val = "unit-test-" + "dummy"
        with patch.dict("os.environ", {"ANTHROPIC_API_KEY": dummy_val}), patch(
            "urllib.request.urlopen", return_value=_MockResp()
        ):
            parsed, usage = extract_statement(
                filename="scanned_ocbc.pdf",
                mime_type="application/pdf",
                raw_bytes=empty_pdf,
            )
        self.assertEqual(usage.mode, "claude_pdf")
        self.assertEqual(parsed.bank_name, "OCBC Velocity")
        self.assertEqual(len(parsed.rows), 1)
        self.assertGreater(usage.estimated_cost_usd, 0.0)

    def test_us_chase_mmddyyyy_and_uk_hsbc_ddmmmyy_pdf_formats(self):
        chase_lines = [
            "JPMORGAN CHASE BUSINESS COMPLETE",
            "Currency: USD   Statement Period: 11/01/2026 - 11/30/2026",
            "Beginning Balance: $10,000.00",
            "Ending Balance: $12,150.25",
            "Date          Description                        Amount        Balance",
            "11/18/2026    STRIPE DEPOSIT                   +$2,500.00     $12,500.00",
            "11/24/2026    ADOBE CREATIVE CLOUD              -$349.75     $12,150.25",
        ]
        chase_pdf = build_simple_pdf([chase_lines])
        parsed_us, _ = extract_statement(
            filename="chase_nov.pdf", mime_type="application/pdf", raw_bytes=chase_pdf
        )
        self.assertEqual(parsed_us.rows[0].date, "2026-11-18")
        self.assertEqual(parsed_us.rows[1].date, "2026-11-24")
        proof_us = verify_statement_balance(
            bank_name=parsed_us.bank_name,
            account_type=parsed_us.account_type,
            statement_currency=parsed_us.statement_currency,
            base_currency=parsed_us.base_currency,
            fx_rate_statement_to_base=Decimal("1"),
            tax_regime=parsed_us.tax_regime,
            opening_balance=parsed_us.opening_balance,
            stated_closing=parsed_us.closing_balance,
            rows=parsed_us.rows,
        )
        self.assertTrue(proof_us.verified)

        hsbc_lines = [
            "HSBC UK BUSINESS BANKING",
            "Currency: GBP   Statement Period: 01 Nov 2026 - 30 Nov 2026",
            "Opening Balance: GBP 5,000.00",
            "Closing Balance: GBP 5,880.00",
            "Date         Payment Type & Details             Paid Out     Paid In      Balance",
            "04 Nov 26    CLIENT INVOICE FAST PAY                        1,000.00     6,000.00",
            "19 Nov 26    AWS EMEA SARL                        120.00                 5,880.00",
        ]
        hsbc_pdf = build_simple_pdf([hsbc_lines])
        parsed_uk, _ = extract_statement(
            filename="hsbc_uk.pdf", mime_type="application/pdf", raw_bytes=hsbc_pdf
        )
        self.assertEqual(parsed_uk.rows[0].date, "2026-11-04")
        proof_uk = verify_statement_balance(
            bank_name=parsed_uk.bank_name,
            account_type=parsed_uk.account_type,
            statement_currency=parsed_uk.statement_currency,
            base_currency=parsed_uk.base_currency,
            fx_rate_statement_to_base=Decimal("1"),
            tax_regime=parsed_uk.tax_regime,
            opening_balance=parsed_uk.opening_balance,
            stated_closing=parsed_uk.closing_balance,
            rows=parsed_uk.rows,
        )
        self.assertTrue(proof_uk.verified)


if __name__ == "__main__":
    unittest.main()
