"""Pure-Python HTTP server & REST API for LedgerBridge.

`dispatch_request(...)` is cleanly separated from `ThreadingHTTPServer` so every SSR page,
conversion endpoint, export format, free-proof gate, and Paddle webhook can be unit-tested
in-process without binding sockets.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import urllib.parse
import uuid
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .bank_catalog import BANK_PROFILES
from .billing import verify_paddle_signature
from .claude_extractor import DEFAULT_MODEL, extract_statement
from .exporters import (
    export_excel_xlsx,
    export_proof_json,
    export_qbo_csv,
    export_qbo_ofx,
    export_xero_bank_csv,
    export_xero_tax_csv,
)
from .math_engine import parse_decimal
from .sample_statements import generate_sample_pdf_bytes, get_sample_list
from .seo_pages import (
    DEFAULT_DOMAIN,
    render_static_llms_txt,
    render_static_robots_txt,
    render_static_sitemap_xml,
    resolve_ssr_page,
)
from .storage import LedgerBridgeStore

STATIC_DIR = Path(__file__).parent / "static"


def _json_resp(
    status: int, data: Any, extra_headers: dict[str, str] | None = None
) -> tuple[int, dict[str, str], bytes]:
    headers = {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"}
    if extra_headers:
        headers.update(extra_headers)
    return status, headers, json.dumps(data, indent=2).encode("utf-8")


def _bytes_resp(
    status: int,
    payload: bytes,
    content_type: str,
    filename: str | None = None,
    extra_headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    headers = {"Content-Type": content_type}
    if filename:
        headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    if extra_headers:
        headers.update(extra_headers)
    return status, headers, payload


def _text_resp(
    status: int,
    body: str,
    content_type: str,
    filename: str | None = None,
    extra_headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    return _bytes_resp(status, body.encode("utf-8"), content_type, filename=filename, extra_headers=extra_headers)


def _resolve_client_id(headers: dict[str, str]) -> tuple[str, dict[str, str]]:
    norm = {k.lower(): v for k, v in headers.items()}
    explicit = (norm.get("x-ledgerbridge-client") or "").strip()
    if explicit:
        return explicit, {}

    cookie_hdr = norm.get("cookie") or ""
    if cookie_hdr:
        c: SimpleCookie[str] = SimpleCookie()
        try:
            c.load(cookie_hdr)
            if "lb_client" in c and c["lb_client"].value.strip():
                return c["lb_client"].value.strip(), {}
        except Exception:
            pass

    new_id = f"cli_{uuid.uuid4().hex[:14]}"
    return new_id, {"Set-Cookie": f"lb_client={new_id}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000"}


def dispatch_request(
    method: str,
    raw_path: str,
    body_bytes: bytes,
    store: LedgerBridgeStore,
    headers: dict[str, str] | None = None,
    domain: str = DEFAULT_DOMAIN,
) -> tuple[int, dict[str, str], bytes]:
    req_headers = headers or {}
    client_id, cookie_headers = _resolve_client_id(req_headers)
    parsed = urllib.parse.urlparse(raw_path)
    path = parsed.path.rstrip("/") or "/"
    query = urllib.parse.parse_qs(parsed.query)
    parts = [p for p in path.split("/") if p]
    method_upper = method.upper()

    try:
        if method_upper == "GET":
            # GEO/AEO root artifacts
            if path == "/robots.txt":
                return _text_resp(HTTPStatus.OK, render_static_robots_txt(domain), "text/plain; charset=utf-8")
            if path == "/sitemap.xml":
                return _text_resp(HTTPStatus.OK, render_static_sitemap_xml(domain), "application/xml; charset=utf-8")
            if path == "/llms.txt":
                return _text_resp(HTTPStatus.OK, render_static_llms_txt(domain), "text/markdown; charset=utf-8")
            if path == "/static/app.js":
                js_body = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
                return _text_resp(HTTPStatus.OK, js_body, "application/javascript; charset=utf-8")

            # SSR HTML pages
            ssr_html = resolve_ssr_page(path, domain=domain)
            if ssr_html is not None:
                return _text_resp(
                    HTTPStatus.OK, ssr_html, "text/html; charset=utf-8", extra_headers=cookie_headers
                )

            if path == "/api/health":
                return _json_resp(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "service": "ledgerbridge",
                        "claude_api_configured": bool(os.environ.get("ANTHROPIC_API_KEY", "").strip()),
                        "claude_model": DEFAULT_MODEL,
                        "pdftotext_available": bool(shutil.which("pdftotext")),
                        "supported_banks": len(BANK_PROFILES),
                        "db_path": str(store.db_path),
                    },
                    extra_headers=cookie_headers,
                )

            if path == "/api/banks":
                country = (query.get("country", [""])[0] or "").upper()
                items = [
                    b.to_dict()
                    for b in BANK_PROFILES
                    if not country or b.country_code == country
                ]
                return _json_resp(HTTPStatus.OK, {"count": len(items), "banks": items})

            if path == "/api/samples":
                return _json_resp(HTTPStatus.OK, {"samples": get_sample_list()})

            if len(parts) == 4 and parts[:2] == ["api", "samples"] and parts[3] == "pdf":
                fname, pdf_bytes = generate_sample_pdf_bytes(parts[2])
                return _bytes_resp(HTTPStatus.OK, pdf_bytes, "application/pdf", filename=fname)

            if path == "/api/usage":
                return _json_resp(HTTPStatus.OK, store.get_usage_summary())

            if path == "/api/billing/status":
                return _json_resp(
                    HTTPStatus.OK, store.get_billing_status(client_id), extra_headers=cookie_headers
                )

            if path == "/api/statements":
                return _json_resp(
                    HTTPStatus.OK,
                    {"statements": store.list_statements(client_id=client_id)},
                    extra_headers=cookie_headers,
                )

            if len(parts) == 3 and parts[:2] == ["api", "statements"]:
                return _json_resp(HTTPStatus.OK, store.get_statement(parts[2]))

            if len(parts) == 4 and parts[:2] == ["api", "statements"] and parts[3] == "export":
                stmt = store.get_statement(parts[2])
                fmt = (query.get("format", ["xero_bank"])[0] or "xero_bank").lower()
                safe_bank = "".join(c if c.isalnum() else "_" for c in stmt["bank_name"].lower()).strip("_")
                if fmt in {"xero", "xero_bank"}:
                    return _text_resp(
                        HTTPStatus.OK,
                        export_xero_bank_csv(stmt),
                        "text/csv; charset=utf-8",
                        filename=f"ledgerbridge_xero_{safe_bank}.csv",
                    )
                if fmt == "xero_tax":
                    return _text_resp(
                        HTTPStatus.OK,
                        export_xero_tax_csv(stmt),
                        "text/csv; charset=utf-8",
                        filename=f"ledgerbridge_xero_gst_{safe_bank}.csv",
                    )
                if fmt == "qbo_csv":
                    return _text_resp(
                        HTTPStatus.OK,
                        export_qbo_csv(stmt),
                        "text/csv; charset=utf-8",
                        filename=f"ledgerbridge_qbo_{safe_bank}.csv",
                    )
                if fmt in {"qbo", "qbo_ofx", "ofx"}:
                    return _text_resp(
                        HTTPStatus.OK,
                        export_qbo_ofx(stmt),
                        "application/x-ofx; charset=utf-8",
                        filename=f"ledgerbridge_{safe_bank}.qbo",
                    )
                if fmt == "xlsx":
                    return _bytes_resp(
                        HTTPStatus.OK,
                        export_excel_xlsx(stmt),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        filename=f"ledgerbridge_verified_{safe_bank}.xlsx",
                    )
                if fmt == "json":
                    return _text_resp(
                        HTTPStatus.OK,
                        export_proof_json(stmt),
                        "application/json; charset=utf-8",
                        filename=f"ledgerbridge_proof_{safe_bank}.json",
                    )
                raise ValueError(f"Unsupported export format: {fmt}")

            return _json_resp(HTTPStatus.NOT_FOUND, {"error": f"Route not found: {path}"})

        # Webhook validates raw body signature prior to JSON parsing
        if method_upper == "POST" and path == "/api/billing/paddle-webhook":
            sig = next((v for k, v in req_headers.items() if k.lower() == "paddle-signature"), "")
            if not verify_paddle_signature(body_bytes, sig):
                return _json_resp(HTTPStatus.UNAUTHORIZED, {"error": "Invalid Paddle-Signature header."})
            wh = json.loads(body_bytes.decode("utf-8")) if body_bytes.strip() else {}
            event_type = str(wh.get("event_type") or "")
            data = wh.get("data") or {}
            custom = data.get("custom_data") or {}
            target_client = str(custom.get("client_id") or client_id)
            plan_id = str(custom.get("plan_id") or "starter")
            sub_id = str(data.get("id") or "")
            email = str(custom.get("email") or "")

            if event_type in {"subscription.activated", "subscription.created", "subscription.updated"}:
                status = str(data.get("status") or "active").lower()
                if status == "paused":
                    res = store.pause_subscription(target_client)
                elif status == "canceled":
                    res = store.cancel_subscription(target_client, immediate=False)
                else:
                    res = store.activate_subscription(
                        target_client, plan_id=plan_id, email=email, paddle_subscription_id=sub_id
                    )
                return _json_resp(HTTPStatus.OK, {"handled": event_type, "billing": res})
            if event_type == "subscription.canceled":
                return _json_resp(
                    HTTPStatus.OK,
                    {"handled": event_type, "billing": store.cancel_subscription(target_client, immediate=False)},
                )
            if event_type == "subscription.paused":
                return _json_resp(
                    HTTPStatus.OK,
                    {"handled": event_type, "billing": store.pause_subscription(target_client)},
                )
            return _json_resp(HTTPStatus.OK, {"handled": event_type or "ignored"})

        if len(body_bytes) > 25 * 1024 * 1024:
            raise ValueError("Payload exceeds 25MB limit.")
        body: dict[str, Any] = json.loads(body_bytes.decode("utf-8")) if body_bytes.strip() else {}

        if method_upper == "POST":
            if path == "/api/statements/sample":
                sample_id = str(body.get("sample_id") or "dbs-sg")
                stmt = store.create_statement_from_sample(client_id, sample_id)
                return _json_resp(HTTPStatus.CREATED, stmt, extra_headers=cookie_headers)

            if path == "/api/statements/convert":
                billing = store.get_billing_status(client_id)
                if not billing["can_convert_live"]:
                    return _json_resp(
                        HTTPStatus.PAYMENT_REQUIRED,
                        {
                            "error": (
                                "Your 1 free live statement proof has been used. "
                                "Activate Starter ($19/mo) via Paddle MoR to continue converting statements."
                            ),
                            "billing": billing,
                        },
                        extra_headers=cookie_headers,
                    )

                filename = str(body.get("filename") or "statement.pdf")
                mime_type = str(body.get("mime_type") or "application/pdf")
                content_b64 = str(body.get("content_base64") or "")
                raw_text = str(body.get("raw_text") or "")

                if content_b64:
                    raw_bytes = base64.b64decode(content_b64)
                elif raw_text.strip():
                    raw_bytes = raw_text.encode("utf-8")
                    filename = "statement.txt"
                    mime_type = "text/plain"
                else:
                    raise ValueError("Provide `content_base64` file payload or `raw_text`.")

                fx_rate = parse_decimal(body.get("fx_rate_statement_to_base", "1"), "1")
                parsed_stmt, usage = extract_statement(
                    filename=filename,
                    mime_type=mime_type,
                    raw_bytes=raw_bytes,
                    bank_hint=str(body.get("bank_hint") or ""),
                    currency_hint=str(body.get("currency_hint") or ""),
                    base_currency_hint=str(body.get("base_currency_hint") or ""),
                    account_type_hint=str(body.get("account_type_hint") or ""),
                    tax_regime_hint=str(body.get("tax_regime_hint") or ""),
                    prefer_claude=bool(body.get("prefer_claude", False)),
                )
                created = store.create_statement_from_parsed(
                    client_id=client_id,
                    parsed=parsed_stmt,
                    usage=usage,
                    source_filename=filename,
                    fx_rate_statement_to_base=fx_rate,
                )
                return _json_resp(HTTPStatus.CREATED, created, extra_headers=cookie_headers)

            if path == "/api/billing/activate":
                plan_id = str(body.get("plan_id") or "starter")
                email = str(body.get("email") or "")
                res = store.activate_subscription(client_id, plan_id=plan_id, email=email)
                return _json_resp(HTTPStatus.OK, res, extra_headers=cookie_headers)

            if path == "/api/billing/cancel":
                immediate = bool(body.get("immediate", False))
                return _json_resp(
                    HTTPStatus.OK,
                    store.cancel_subscription(client_id, immediate=immediate),
                    extra_headers=cookie_headers,
                )

            if path == "/api/billing/pause":
                return _json_resp(
                    HTTPStatus.OK, store.pause_subscription(client_id), extra_headers=cookie_headers
                )

            if path == "/api/billing/resume":
                return _json_resp(
                    HTTPStatus.OK, store.resume_subscription(client_id), extra_headers=cookie_headers
                )

            return _json_resp(HTTPStatus.NOT_FOUND, {"error": f"Route not found: {path}"})

        if method_upper == "PATCH":
            if len(parts) == 3 and parts[:2] == ["api", "statements"]:
                return _json_resp(HTTPStatus.OK, store.update_statement(parts[2], body))
            return _json_resp(HTTPStatus.NOT_FOUND, {"error": f"Route not found: {path}"})

        return _json_resp(HTTPStatus.METHOD_NOT_ALLOWED, {"error": f"Method not allowed: {method_upper}"})

    except KeyError as exc:
        return _json_resp(HTTPStatus.NOT_FOUND, {"error": str(exc)})
    except ValueError as exc:
        return _json_resp(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
    except RuntimeError as exc:
        return _json_resp(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
    except Exception as exc:  # pragma: no cover - safeguard
        return _json_resp(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})


def make_handler(store: LedgerBridgeStore, domain: str = DEFAULT_DOMAIN) -> type[BaseHTTPRequestHandler]:
    class LedgerBridgeHandler(BaseHTTPRequestHandler):
        def _handle(self) -> None:
            length = int(self.headers.get("Content-Length", "0") or "0")
            body = self.rfile.read(length) if length > 0 else b""
            req_headers = {k: v for k, v in self.headers.items()}
            status, resp_headers, payload = dispatch_request(
                self.command, self.path, body, store, headers=req_headers, domain=domain
            )
            self.send_response(status)
            for k, v in resp_headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self) -> None:
            self._handle()

        def do_POST(self) -> None:
            self._handle()

        def do_PATCH(self) -> None:
            self._handle()

        def do_DELETE(self) -> None:
            self._handle()

        def log_message(self, format: str, *args: Any) -> None:
            return

    return LedgerBridgeHandler


def serve(
    *,
    host: str = "127.0.0.1",
    port: int = 8770,
    db_path: str | Path | None = None,
    domain: str = DEFAULT_DOMAIN,
) -> None:
    store = LedgerBridgeStore(db_path=db_path or os.environ.get("LEDGERBRIDGE_DB", "ledgerbridge.sqlite3"))
    handler = make_handler(store, domain=domain)
    server = ThreadingHTTPServer((host, port), handler)
    print(f"LedgerBridge listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
