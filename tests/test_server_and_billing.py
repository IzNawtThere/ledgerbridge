import base64
import hashlib
import hmac
import json
import tempfile
import unittest
from pathlib import Path

from ledgerbridge.billing import verify_paddle_signature
from ledgerbridge.sample_statements import generate_sample_pdf_bytes
from ledgerbridge.server import dispatch_request
from ledgerbridge.storage import LedgerBridgeStore


class TestServerAndBilling(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = LedgerBridgeStore(db_path=Path(self.tmp.name) / "srv.sqlite3")
        self.client_hdr = {"X-LedgerBridge-Client": "cli_test_buyer_1"}

    def tearDown(self):
        self.tmp.cleanup()

    def _req(self, method: str, path: str, body: dict | None = None, headers: dict | None = None):
        raw = json.dumps(body).encode("utf-8") if body is not None else b""
        merged = dict(self.client_hdr)
        if headers:
            merged.update(headers)
        status, resp_headers, payload = dispatch_request(method, path, raw, self.store, headers=merged)
        ctype = resp_headers.get("Content-Type", "")
        if "application/json" in ctype:
            return status, resp_headers, json.loads(payload.decode("utf-8"))
        if ctype.startswith("text/") or ctype.startswith("application/xml") or "javascript" in ctype or "x-ofx" in ctype:
            return status, resp_headers, payload.decode("utf-8")
        return status, resp_headers, payload

    def test_ssr_routes_and_geo_endpoints(self):
        for route in ("/", "/banks", "/pricing", "/vs-manual-entry", "/security", "/banks/dbs-business-pdf-to-xero-quickbooks"):
            status, _, body = self._req("GET", route)
            self.assertEqual(status, 200, f"Route {route} failed")
            self.assertIn("LedgerBridge", body)

        status, _, robots = self._req("GET", "/robots.txt")
        self.assertEqual(status, 200)
        self.assertIn("PerplexityBot", robots)

        status, _, banks_json = self._req("GET", "/api/banks?country=SG")
        self.assertEqual(status, 200)
        self.assertEqual(banks_json["count"], 10)

    def test_one_free_live_statement_gate_and_paddle_unlock(self):
        # 1. Unlimited sample testing does not consume free proof
        status, _, sample = self._req("POST", "/api/statements/sample", {"sample_id": "dbs-sg"})
        self.assertEqual(status, 201)
        self.assertTrue(sample["proof"]["verified"])

        status, _, billing = self._req("GET", "/api/billing/status")
        self.assertEqual(billing["free_live_remaining"], 1)
        self.assertTrue(billing["can_convert_live"])

        # 2. Download real sample PDF and upload it as 1st FREE live conversion (no signup)
        status, _, pdf_bytes = self._req("GET", "/api/samples/mercury-us/pdf")
        self.assertEqual(status, 200)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-1.4"))

        status, _, live1 = self._req(
            "POST",
            "/api/statements/convert",
            {
                "filename": "mercury_nov_2026.pdf",
                "mime_type": "application/pdf",
                "content_base64": base64.b64encode(pdf_bytes).decode("ascii"),
            },
        )
        self.assertEqual(status, 201)
        self.assertTrue(live1["proof"]["verified"])
        self.assertEqual(live1["proof"]["discrepancy"], "0.00")

        # 3. 2nd live upload hits 402 Payment Required until Paddle subscription activated
        status, _, blocked = self._req(
            "POST",
            "/api/statements/convert",
            {
                "filename": "mercury_dec_2026.pdf",
                "mime_type": "application/pdf",
                "content_base64": base64.b64encode(pdf_bytes).decode("ascii"),
            },
        )
        self.assertEqual(status, 402)
        self.assertIn("1 free live statement proof", blocked["error"])

        # 4. Simulate signed Paddle webhook subscription.activated
        wh_payload = json.dumps(
            {
                "event_type": "subscription.activated",
                "data": {
                    "id": "sub_01JTESTPADDLE",
                    "status": "active",
                    "custom_data": {
                        "client_id": "cli_test_buyer_1",
                        "plan_id": "starter",
                        "email": "finance@acme.sg",
                    },
                },
            }
        ).encode("utf-8")
        hmac_key = "unit-test-hmac"
        ts = "1733900000"
        sig = hmac.new(hmac_key.encode("utf-8"), f"{ts}:".encode("utf-8") + wh_payload, hashlib.sha256).hexdigest()
        self.assertTrue(verify_paddle_signature(wh_payload, f"ts={ts};h1={sig}", secret=hmac_key))
        self.assertFalse(verify_paddle_signature(wh_payload, f"ts={ts};h1=deadbeef", secret=hmac_key))

        status, _, wh_resp = dispatch_request(
            "POST",
            "/api/billing/paddle-webhook",
            wh_payload,
            self.store,
            headers={"Paddle-Signature": f"ts={ts};h1={sig}"},
        )
        self.assertEqual(status, 200)

        # 5. Live conversion now succeeds under Starter plan
        status, _, live2 = self._req(
            "POST",
            "/api/statements/convert",
            {
                "filename": "mercury_dec_2026.pdf",
                "mime_type": "application/pdf",
                "content_base64": base64.b64encode(pdf_bytes).decode("ascii"),
            },
        )
        self.assertEqual(status, 201)
        self.assertTrue(live2["proof"]["verified"])

        # 6. 2-click self-serve Pause, Resume, and Cancel
        status, _, paused = self._req("POST", "/api/billing/pause", {})
        self.assertEqual(status, 200)
        self.assertEqual(paused["subscription_status"], "paused")

        status, _, resumed = self._req("POST", "/api/billing/resume", {})
        self.assertEqual(status, 200)
        self.assertEqual(resumed["subscription_status"], "active")

        status, _, canceled = self._req("POST", "/api/billing/cancel", {"immediate": False})
        self.assertEqual(status, 200)
        self.assertTrue(canceled["cancel_at_period_end"])
        self.assertEqual(canceled["statement_descriptor"], "LEDGERBRIDGE.COM")

    def test_inline_row_edit_updates_balance_proof_and_exports(self):
        _, _, stmt = self._req("POST", "/api/statements/sample", {"sample_id": "dbs-sg"})
        stmt_id = stmt["id"]
        self.assertTrue(stmt["proof"]["verified"])

        # Simulate editing row 2 debit by +$10.00 -> breaks proof!
        rows = stmt["rows"]
        rows[1]["debit"] = "210.41"
        status, _, broken = self._req("PATCH", f"/api/statements/{stmt_id}", {"rows": rows})
        self.assertEqual(status, 200)
        self.assertFalse(broken["proof"]["verified"])
        self.assertEqual(broken["proof"]["discrepancy"], "10.00")
        self.assertEqual(broken["proof"]["first_break_row_index"], 2)

        # Restore row 2 + switch base reporting currency to USD @ 0.75 -> verifies & translates
        rows[1]["debit"] = "200.41"
        status, _, fixed = self._req(
            "PATCH",
            f"/api/statements/{stmt_id}",
            {
                "base_currency": "USD",
                "fx_rate_statement_to_base": "0.7500",
                "rows": rows,
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(fixed["proof"]["verified"])
        self.assertEqual(fixed["proof"]["base_currency"], "USD")

        # Download Excel export
        status, hdrs, xlsx = self._req("GET", f"/api/statements/{stmt_id}/export?format=xlsx")
        self.assertEqual(status, 200)
        self.assertIn(".xlsx", hdrs["Content-Disposition"])
        self.assertTrue(xlsx.startswith(b"PK"))


if __name__ == "__main__":
    unittest.main()
