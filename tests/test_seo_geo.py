import html
import json
import re
import tempfile
import unittest
from pathlib import Path

from ledgerbridge.bank_catalog import BANK_PROFILES
from ledgerbridge.seo_pages import (
    build_static_site,
    render_static_llms_txt,
    render_static_robots_txt,
    render_static_sitemap_xml,
    resolve_ssr_page,
)


class TestSeoAndGeo(unittest.TestCase):
    def test_exactly_50_banks_with_required_institutions(self):
        self.assertEqual(len(BANK_PROFILES), 50)
        names_joined = " | ".join(b.bank_name for b in BANK_PROFILES)
        for required in ("DBS", "OCBC", "UOB", "American Express", "Wise", "Airwallex", "Chase", "Mercury", "HSBC", "Maybank"):
            self.assertIn(required, names_joined)

    def test_all_50_bank_pages_render_unique_content_and_valid_json_ld(self):
        titles = set()
        for bank in BANK_PROFILES:
            html_out = resolve_ssr_page(bank.page_path, domain="https://ledgerbridge.com")
            self.assertIsNotNone(html_out)
            assert html_out is not None
            unescaped = html.unescape(html_out)
            self.assertIn(bank.bank_name, unescaped)
            self.assertIn(bank.statement_quirks[0], unescaped)
            self.assertIn(bank.custom_faq_q, unescaped)
            self.assertIn("Opening + Credits", unescaped)

            # Extract title uniqueness
            title_match = re.search(r"<title>(.*?)</title>", html_out)
            self.assertIsNotNone(title_match)
            titles.add(title_match.group(1))

            # Validate JSON-LD scripts parse cleanly
            ld_blocks = re.findall(
                r'<script type="application/ld\+json">\s*(.*?)\s*</script>',
                html_out,
                re.DOTALL,
            )
            self.assertGreaterEqual(len(ld_blocks), 2)
            for block in ld_blocks:
                parsed = json.loads(block)
                self.assertIn(parsed["@type"], {"SoftwareApplication", "FAQPage"})
                if parsed["@type"] == "SoftwareApplication":
                    self.assertTrue(parsed.get("isAccessibleForFree"))
                    self.assertEqual(parsed.get("license"), "https://opensource.org/licenses/MIT")
                    self.assertNotIn("offers", parsed)

        self.assertEqual(len(titles), 50)

    def test_robots_sitemap_llms_txt(self):
        robots = render_static_robots_txt("https://ledgerbridge.com")
        for bot in ("OAI-SearchBot", "ChatGPT-User", "PerplexityBot", "ClaudeBot", "Googlebot", "Bingbot"):
            self.assertIn(bot, robots)
        self.assertIn("Sitemap: https://ledgerbridge.com/sitemap.xml", robots)

        sitemap = render_static_sitemap_xml("https://ledgerbridge.com")
        for bank in BANK_PROFILES:
            self.assertIn(f"https://ledgerbridge.com{bank.page_path}", sitemap)
        self.assertNotIn("/pricing", sitemap)

        llms = render_static_llms_txt("https://ledgerbridge.com")
        self.assertIn("# LedgerBridge", llms)
        self.assertIn("DBS", llms)
        self.assertNotIn("/pricing", llms)
        self.assertNotIn("## Pricing", llms)
        self.assertIn("MIT License", llms)

    def test_static_site_builder_outputs_all_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary = build_static_site(Path(tmp), domain="https://ledgerbridge.com")
            self.assertEqual(summary["bank_pages"], 50)
            self.assertEqual(summary["total_files"], 58)
            self.assertTrue((Path(tmp) / "index.html").exists())
            self.assertTrue((Path(tmp) / "robots.txt").exists())
            self.assertTrue((Path(tmp) / "sitemap.xml").exists())
            self.assertTrue((Path(tmp) / "llms.txt").exists())
            self.assertTrue((Path(tmp) / "static" / "app.js").exists())
            self.assertTrue((Path(tmp) / "banks" / "dbs-business-pdf-to-xero-quickbooks" / "index.html").exists())
            self.assertFalse((Path(tmp) / "pricing" / "index.html").exists())


if __name__ == "__main__":
    unittest.main()
