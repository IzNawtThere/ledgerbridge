import base64
import json
import tempfile
import unittest
from pathlib import Path

from ledgerbridge.server import dispatch_request
from ledgerbridge.storage import LedgerBridgeStore


class TestServer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = LedgerBridgeStore(db_path=Path(self.tmp.name) / "srv.sqlite3")
        self.client_hdr = {"X-LedgerBridge-Client": "cli_test_user_1"}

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
        for route in ("/", "/banks", "/vs-manual-entry", "/security", "/banks/dbs-business-pdf-to-xero-quickbooks"):
            status, _, body = self._req("GET", route)
            self.assertEqual(status, 200, f"Route {route} failed")
            self.assertIn("LedgerBridge", body)

        for removed_route in ("/pricing", "/billing"):
            status, _, _ = self._req("GET", removed_route)
            self.assertEqual(status, 404, f"Removed route {removed_route} should return 404")

        for method, removed_api in (
            ("GET", "/api/billing/status"),
            ("POST", "/api/billing/activate"),
            ("POST", "/api/billing/cancel"),
            ("POST", "/api/billing/pause"),
            ("POST", "/api/billing/resume"),
            ("POST", "/api/billing/paddle-webhook"),
            ("POST", "/webhooks/paddle"),
        ):
            status, _, _ = self._req(method, removed_api, {} if method == "POST" else None)
            self.assertEqual(status, 404, f"Removed route {method} {removed_api} should return 404")

        status, _, robots = self._req("GET", "/robots.txt")
        self.assertEqual(status, 200)
        self.assertIn("PerplexityBot", robots)

        status, _, sitemap = self._req("GET", "/sitemap.xml")
        self.assertEqual(status, 200)
        self.assertNotIn("/pricing", sitemap)

        status, _, llms = self._req("GET", "/llms.txt")
        self.assertEqual(status, 200)
        self.assertIn("# LedgerBridge", llms)
        self.assertNotIn("/pricing", llms)

        status, _, health = self._req("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(health["ok"])
        self.assertEqual(health["supported_banks"], 50)

        status, _, banks_json = self._req("GET", "/api/banks?country=SG")
        self.assertEqual(status, 200)
        self.assertEqual(banks_json["count"], 10)

    def test_unlimited_sample_and_live_conversions(self):
        # 1. Sample statement loads and verifies cleanly
        status, _, sample = self._req("POST", "/api/statements/sample", {"sample_id": "dbs-sg"})
        self.assertEqual(status, 201)
        self.assertTrue(sample["proof"]["verified"])

        # 2. Download real sample PDF and convert multiple live statements with no gating
        status, _, pdf_bytes = self._req("GET", "/api/samples/mercury-us/pdf")
        self.assertEqual(status, 200)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-1.4"))

        encoded = base64.b64encode(pdf_bytes).decode("ascii")
        for month in ("oct", "nov", "dec"):
            status, _, live = self._req(
                "POST",
                "/api/statements/convert",
                {
                    "filename": f"mercury_{month}_2026.pdf",
                    "mime_type": "application/pdf",
                    "content_base64": encoded,
                },
            )
            self.assertEqual(status, 201, f"Live conversion {month} should succeed without limit")
            self.assertTrue(live["proof"]["verified"])
            self.assertEqual(live["proof"]["discrepancy"], "0.00")

        status, _, listed = self._req("GET", "/api/statements")
        self.assertEqual(status, 200)
        self.assertEqual(len(listed["statements"]), 4)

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

        # Download all 6 export formats freely
        for fmt, ext in (
            ("xero_bank", ".csv"),
            ("xero_tax", ".csv"),
            ("qbo_csv", ".csv"),
            ("qbo_ofx", ".qbo"),
            ("xlsx", ".xlsx"),
            ("json", ".json"),
        ):
            status, hdrs, payload = self._req("GET", f"/api/statements/{stmt_id}/export?format={fmt}")
            self.assertEqual(status, 200, f"Export format {fmt} failed")
            self.assertIn(ext, hdrs["Content-Disposition"])
            if fmt == "xlsx":
                self.assertTrue(payload.startswith(b"PK"))


if __name__ == "__main__":
    unittest.main()
