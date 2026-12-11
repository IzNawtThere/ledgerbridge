import unittest
from decimal import Decimal

from ledgerbridge.math_engine import (
    infer_tax_and_category,
    split_inclusive_tax,
    verify_statement_balance,
)
from ledgerbridge.models import TransactionRow


class TestMathEngine(unittest.TestCase):
    def test_exact_bank_balance_and_row_continuity(self):
        rows = [
            TransactionRow(
                id="r1", row_index=1, date="2026-11-01", payee="Client A",
                description="Client Retainer", credit=Decimal("5000.00"), debit=Decimal("0.00"),
                stated_balance=Decimal("15000.00"), tax_code="OP",
            ),
            TransactionRow(
                id="r2", row_index=2, date="2026-11-02", payee="Singtel",
                description="Singtel Fibre", credit=Decimal("0.00"), debit=Decimal("218.00"),
                stated_balance=Decimal("14782.00"), tax_code="TX",
            ),
            TransactionRow(
                id="r3", row_index=3, date="2026-11-03", payee="DBS Fee",
                description="Wire Fee", credit=Decimal("0.00"), debit=Decimal("30.00"),
                stated_balance=Decimal("14752.00"), tax_code="ES",
            ),
        ]
        proof = verify_statement_balance(
            bank_name="DBS Bank",
            account_type="bank_account",
            statement_currency="SGD",
            base_currency="SGD",
            fx_rate_statement_to_base=Decimal("1"),
            tax_regime="SG_GST",
            opening_balance=Decimal("10000.00"),
            stated_closing=Decimal("14752.00"),
            rows=rows,
        )
        self.assertTrue(proof.verified)
        self.assertEqual(proof.discrepancy, Decimal("0.00"))
        self.assertEqual(proof.rows_with_running_balance, 3)
        self.assertEqual(proof.rows_continuity_passed, 3)
        self.assertIsNone(proof.first_break_row_index)
        # 218.00 @ 9% GST -> Net 200.00, Tax 18.00
        self.assertEqual(proof.total_tax_reclaimable, Decimal("18.00"))
        self.assertEqual(proof.total_net_taxable, Decimal("200.00"))
        self.assertEqual(len(proof.proof_hash), 64)

    def test_pinpoints_exact_row_continuity_break(self):
        rows = [
            TransactionRow(
                id="r1", row_index=1, date="2026-11-01", payee="Deposit",
                description="Deposit", credit=Decimal("100.00"), debit=Decimal("0.00"),
                stated_balance=Decimal("1100.00"),
            ),
            TransactionRow(
                id="r2", row_index=2, date="2026-11-02", payee="Coffee",
                description="Coffee", credit=Decimal("0.00"), debit=Decimal("15.00"),
                stated_balance=Decimal("1080.00"),  # Should be 1085.00 -> missing $5.00!
            ),
            TransactionRow(
                id="r3", row_index=3, date="2026-11-03", payee="Taxi",
                description="Taxi", credit=Decimal("0.00"), debit=Decimal("20.00"),
                stated_balance=Decimal("1060.00"),  # Re-anchored after row 2, 1080 - 20 = 1060
            ),
        ]
        proof = verify_statement_balance(
            bank_name="OCBC",
            account_type="bank_account",
            statement_currency="SGD",
            base_currency="SGD",
            fx_rate_statement_to_base=Decimal("1"),
            tax_regime="SG_GST",
            opening_balance=Decimal("1000.00"),
            stated_closing=Decimal("1060.00"),
            rows=rows,
        )
        self.assertFalse(proof.verified)
        self.assertEqual(proof.discrepancy, Decimal("-5.00"))
        self.assertEqual(proof.first_break_row_index, 2)
        self.assertEqual(proof.rows_continuity_passed, 2)
        self.assertFalse(proof.row_checks[1].continuity_ok)
        self.assertEqual(proof.row_checks[1].expected_running_balance, Decimal("1085.00"))
        self.assertTrue(proof.row_checks[2].continuity_ok)

    def test_corporate_card_liability_equation(self):
        # Previous Balance Owed $2,400.00 (-2400), Payment $2,400.00, New Charges $654.00 -> New Balance Owed $654.00 (-654)
        rows = [
            TransactionRow(
                id="c1", row_index=1, date="2026-11-04", payee="GIRO Payment",
                description="GIRO PAYMENT", credit=Decimal("2400.00"), debit=Decimal("0.00"),
                tax_code="OP",
            ),
            TransactionRow(
                id="c2", row_index=2, date="2026-11-20", payee="Marriott",
                description="MARRIOTT SG", credit=Decimal("0.00"), debit=Decimal("654.00"),
                tax_code="TX",
            ),
        ]
        proof = verify_statement_balance(
            bank_name="Amex Corporate",
            account_type="corporate_card",
            statement_currency="SGD",
            base_currency="SGD",
            fx_rate_statement_to_base=Decimal("1"),
            tax_regime="SG_GST",
            opening_balance=Decimal("-2400.00"),
            stated_closing=Decimal("-654.00"),
            rows=rows,
        )
        self.assertTrue(proof.verified)
        self.assertEqual(proof.discrepancy, Decimal("0.00"))
        self.assertIn("Prev Balance SGD 2,400.00 + Charges 654.00 - Payments 2,400.00 = New Balance SGD 654.00", proof.card_liability_equation)

    def test_inclusive_gst_vat_splits_penny_exact(self):
        for gross_str, rate_str in [("109.00", "9"), ("120.00", "20"), ("110.00", "10"), ("33.33", "9"), ("19.99", "20")]:
            gross = Decimal(gross_str)
            net, tax = split_inclusive_tax(gross, Decimal(rate_str))
            self.assertEqual(net + tax, gross)

    def test_multicurrency_fx_translation_and_tax(self):
        rows = [
            TransactionRow(
                id="w1", row_index=1, date="2026-11-09", payee="Hetzner",
                description="HETZNER SERVERS", debit=Decimal("100.00"), credit=Decimal("0.00"),
                stated_balance=Decimal("900.00"), tax_code="VAT20",
            )
        ]
        proof = verify_statement_balance(
            bank_name="Wise Business",
            account_type="bank_account",
            statement_currency="EUR",
            base_currency="SGD",
            fx_rate_statement_to_base=Decimal("1.4400"),
            tax_regime="UK_VAT",
            opening_balance=Decimal("1000.00"),
            stated_closing=Decimal("900.00"),
            rows=rows,
        )
        self.assertTrue(proof.verified)
        self.assertEqual(proof.base_total_debits, Decimal("144.00"))
        # 144.00 inclusive of 20% VAT -> Net 120.00, Tax 24.00
        self.assertEqual(proof.total_net_taxable, Decimal("120.00"))
        self.assertEqual(proof.total_tax_reclaimable, Decimal("24.00"))

    def test_tax_and_category_inference(self):
        code, cat, acct, is_fee = infer_tax_and_category("DBS IDEAL TELEGRAPHIC WIRE FEE", False, "SG_GST")
        self.assertEqual(code, "ES")
        self.assertEqual(acct, "404")
        self.assertTrue(is_fee)


if __name__ == "__main__":
    unittest.main()
