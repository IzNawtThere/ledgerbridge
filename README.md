# LedgerBridge

**Open-source, mathematically verified bank & corporate card statement PDF → Xero / QuickBooks / Excel converter (MIT License).**

Every statement converted by LedgerBridge is verified deterministically using `Decimal` math (`Opening + Credits − Debits == Closing` to `$0.01`) plus row-level running balance continuity before generating a SHA-256 verification stamp — so OCR or LLMs can never silently drop a transaction row.

## Core Capabilities

- **Zero-Cost Digital PDF Parsing + Optional Claude Vision Fallback:** Digital PDFs (DBS, OCBC, UOB, Mercury, Wise, Chase, CommBank, HSBC, Maybank, etc.) parse locally at **$0.00 API cost** using layout-aware Poppler `pdftotext` + pure-Python fallback; scanned PDFs can optionally escalate to Claude Messages API when you provide your own `ANTHROPIC_API_KEY`.
- **Multi-Currency & GST/VAT Split:** Reconciles in statement currency, translates to base reporting currency, and computes penny-exact net + GST/VAT splits for **Singapore (9%)**, **Malaysia (8%/6%)**, **UK (20%/5%)**, **Australia (10%)**, and **US**.
- **6 Accounting Exports:** Xero Bank CSV, Xero GST Audit CSV, QuickBooks Online 4-col CSV, QuickBooks Web Connect (`.qbo` OFX for bank & credit cards), 3-tab Excel (`.xlsx` built with zero external dependencies), and SHA-256 Proof JSON.
- **50 Programmatic SSR Bank & Card Guides:** Pre-calibrated guides for SG, MY, UK, US, and AU banks & corporate cards with static site build support (`dist/`).

## Quick Start (Zero External Dependencies)

```bash
git clone https://github.com/IzNawtThere/ledgerbridge.git
cd ledgerbridge
python3 -m ledgerbridge serve --port 8770
```

Open **http://127.0.0.1:8770** to test built-in sample statements, download sample PDFs, or drop your own bank PDF.

### Generate Static Docs & 50 Bank Pages (`dist/`)

```bash
python3 -m ledgerbridge build-static --out dist --domain https://ledgerbridge.pages.dev
```

### Verify a Statement PDF from CLI

```bash
python3 -m ledgerbridge verify path/to/statement.pdf
```

## Running the Test Suite

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT License — see [LICENSE](LICENSE).
