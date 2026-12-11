/* LedgerBridge progressive workbench client script (zero dependencies, zero AI hype). */
(function () {
  "use strict";

  const TAX_CODES_BY_REGIME = {
    SG_GST: [
      ["TX", "TX (9% GST)"],
      ["ZP", "ZP (0% Zero)"],
      ["ES", "ES (Exempt)"],
      ["OP", "OP (Out of Scope)"],
      ["BL", "BL (Disallowed)"],
      ["NONE", "No GST"],
    ],
    MY_SST: [
      ["ST8", "ST8 (8% Service)"],
      ["ST6", "ST6 (6% F&B/Tel)"],
      ["EX", "EX (Exempt)"],
      ["NONE", "No SST"],
    ],
    UK_VAT: [
      ["VAT20", "VAT20 (20%)"],
      ["VAT5", "VAT5 (5%)"],
      ["ZERO", "ZERO (0%)"],
      ["EXEMPT", "EXEMPT"],
      ["NONE", "No VAT"],
    ],
    AU_GST: [
      ["GST10", "GST10 (10%)"],
      ["GSTFREE", "GSTFREE (0%)"],
      ["BASEXCL", "BAS Excluded"],
      ["NONE", "No GST"],
    ],
    US_NONE: [
      ["DEDUCT", "Deductible"],
      ["NONTAX", "Transfer / Non-Tax"],
      ["NONE", "Tax Exempt"],
    ],
  };

  let currentStatement = null;
  let currentBilling = null;
  let selectedFile = null;

  function $(id) {
    return document.getElementById(id);
  }

  function esc(val) {
    const d = document.createElement("div");
    d.textContent = val == null ? "" : String(val);
    return d.innerHTML;
  }

  function fmtMoney(val, ccy) {
    const n = Number(val || 0);
    const formatted = n.toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
    return ccy ? `${ccy} ${formatted}` : formatted;
  }

  async function api(method, url, body) {
    const opts = {
      method,
      headers: { "Content-Type": "application/json" },
    };
    if (body !== undefined) {
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(url, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const err = new Error(data.error || `HTTP ${res.status}`);
      err.status = res.status;
      err.payload = data;
      throw err;
    }
    return data;
  }

  function setStatus(msg, isError) {
    const el = $("lb-status");
    if (!el) return;
    if (!msg) {
      el.hidden = true;
      el.textContent = "";
      return;
    }
    el.hidden = false;
    el.className = "lb-alert " + (isError ? "lb-alert-error" : "lb-alert-info");
    el.textContent = msg;
  }

  function showUpgradeWall(msg) {
    const wall = $("lb-upgrade-wall");
    if (wall) {
      wall.hidden = false;
      const note = $("lb-upgrade-msg");
      if (note && msg) note.textContent = msg;
      wall.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }

  function hideUpgradeWall() {
    const wall = $("lb-upgrade-wall");
    if (wall) wall.hidden = true;
  }

  async function refreshStatusPills() {
    try {
      const [health, billing, usage] = await Promise.all([
        api("GET", "/api/health"),
        api("GET", "/api/billing/status"),
        api("GET", "/api/usage"),
      ]);
      currentBilling = billing;

      const quotaPill = $("lb-quota-pill");
      if (quotaPill) {
        if (billing.plan_id !== "free" && billing.subscription_status === "active") {
          const lim = billing.monthly_limit == null ? "Unlimited" : `${billing.remaining_live_conversions} left`;
          quotaPill.textContent = `${billing.plan_name} · ${lim}`;
          quotaPill.className = "pill pill-verified";
        } else if (billing.free_live_remaining > 0) {
          quotaPill.textContent = `Free Proof: ${billing.free_live_remaining}/1 left`;
          quotaPill.className = "pill pill-emerald";
        } else {
          quotaPill.textContent = "Free Proof Used · Upgrade via Paddle";
          quotaPill.className = "pill pill-warn";
        }
      }

      const enginePill = $("lb-engine-pill");
      if (enginePill) {
        if (health.claude_api_configured) {
          enginePill.textContent = `PDF + Claude Vision · $${usage.spend_usd.toFixed(2)} / $${usage.monthly_budget_usd.toFixed(0)}`;
        } else {
          enginePill.textContent = "Deterministic Local PDF Engine ($0 API)";
        }
      }

      renderBillingPanel(billing);
    } catch (_e) {
      // Static-only pages (e.g. Cloudflare Pages preview) gracefully skip API pills
    }
  }

  function renderBillingPanel(billing) {
    const box = $("lb-billing-summary");
    if (!box || !billing) return;
    const isPaid = billing.plan_id !== "free";
    box.innerHTML = `
      <div class="billing-meta-grid">
        <div><span class="meta-label">Current Plan</span><strong class="num">${esc(billing.plan_name)} (${esc(billing.subscription_status)})</strong></div>
        <div><span class="meta-label">Descriptor</span><strong class="num">${esc(billing.statement_descriptor)}</strong></div>
        <div><span class="meta-label">Monthly Live Usage</span><strong class="num">${esc(billing.monthly_live_used)} / ${billing.monthly_limit == null ? "Unlimited" : esc(billing.monthly_limit)}</strong></div>
        <div><span class="meta-label">Renewal Notice</span><strong class="num">${billing.renewal_reminder_at ? esc(billing.renewal_reminder_at.slice(0, 10)) : "4 days before renewal"}</strong></div>
      </div>
      ${
        isPaid
          ? `<div class="billing-actions-row">
               ${
                 billing.subscription_status === "paused"
                   ? `<button type="button" class="btn btn-primary btn-sm" id="lb-btn-resume">Resume Subscription</button>`
                   : `<button type="button" class="btn btn-secondary btn-sm" id="lb-btn-pause">Pause Subscription</button>`
               }
               <button type="button" class="btn btn-danger btn-sm" id="lb-btn-cancel">2-Click Cancel Subscription</button>
             </div>`
          : ""
      }
    `;

    const pauseBtn = $("lb-btn-pause");
    if (pauseBtn) {
      pauseBtn.onclick = async () => {
        await api("POST", "/api/billing/pause", {});
        setStatus("Subscription paused cleanly via self-serve control.", false);
        await refreshStatusPills();
      };
    }
    const resumeBtn = $("lb-btn-resume");
    if (resumeBtn) {
      resumeBtn.onclick = async () => {
        await api("POST", "/api/billing/resume", {});
        setStatus("Subscription resumed.", false);
        await refreshStatusPills();
      };
    }
    const cancelBtn = $("lb-btn-cancel");
    if (cancelBtn) {
      cancelBtn.onclick = async () => {
        await api("POST", "/api/billing/cancel", { immediate: false });
        setStatus("Subscription canceled at period end — zero future charges.", false);
        await refreshStatusPills();
      };
    }
  }

  function renderStatement(stmt) {
    currentStatement = stmt;
    const wb = $("lb-workbench");
    if (!wb) return;
    wb.hidden = false;

    const proof = stmt.proof;
    const stamp = $("lb-proof-stamp");
    const verified = Boolean(proof.verified);

    stamp.className = "proof-stamp " + (verified ? "proof-verified" : "proof-warning");
    stamp.innerHTML = `
      <div class="proof-head">
        <div class="proof-badge">
          <span class="proof-dot"></span>
          <strong>${verified ? "MATH VERIFIED · DISCREPANCY 0.00" : `VARIANCE DETECTED · ${esc(proof.discrepancy)} ${esc(proof.statement_currency)}`}</strong>
        </div>
        <div class="proof-hash num" title="Canonical SHA-256 over opening, rows, and closing balance">
          SHA-256 ${esc(proof.proof_hash.slice(0, 16))}…${esc(proof.proof_hash.slice(-8))}
        </div>
      </div>
      <div class="proof-eq num">${esc(proof.equation_display)}
        <span class="proof-vs">vs Stated Closing ${esc(proof.statement_currency)} ${esc(fmtMoney(proof.stated_closing))}</span>
      </div>
      ${
        proof.card_liability_equation
          ? `<div class="proof-card-eq num">${esc(proof.card_liability_equation)}</div>`
          : ""
      }
      <div class="proof-submetrics">
        <span>Bank: <strong>${esc(stmt.bank_name)}</strong> (${esc(stmt.account_number_masked)})</span>
        <span>Rows: <strong class="num">${esc(proof.row_count)}</strong></span>
        <span>Running Continuity: <strong class="num">${proof.rows_with_running_balance ? `${proof.rows_continuity_passed}/${proof.rows_with_running_balance} exact` : "Header balance proof"}</strong></span>
        <span>Extraction: <strong>${esc(stmt.extraction_mode)}</strong></span>
      </div>
      ${
        proof.warnings && proof.warnings.length
          ? `<ul class="proof-warnings">${proof.warnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul>`
          : ""
      }
    `;

    // Sync editable header controls
    if ($("wb-opening")) $("wb-opening").value = stmt.opening_balance;
    if ($("wb-closing")) $("wb-closing").value = stmt.closing_balance;
    if ($("wb-stmt-ccy")) $("wb-stmt-ccy").value = stmt.statement_currency;
    if ($("wb-base-ccy")) $("wb-base-ccy").value = stmt.base_currency;
    if ($("wb-fx-rate")) $("wb-fx-rate").value = stmt.fx_rate_statement_to_base;
    if ($("wb-tax-regime")) $("wb-tax-regime").value = stmt.tax_regime;

    // Summary KPIs
    $("kpi-credits").textContent = fmtMoney(proof.base_total_credits, proof.base_currency);
    $("kpi-debits").textContent = fmtMoney(proof.base_total_debits, proof.base_currency);
    $("kpi-net-taxable").textContent = fmtMoney(proof.total_net_taxable, proof.base_currency);
    $("kpi-tax-reclaim").textContent = fmtMoney(proof.total_tax_reclaimable, proof.base_currency);

    // Export links
    const exportMap = {
      "exp-xero-bank": `/api/statements/${stmt.id}/export?format=xero_bank`,
      "exp-xero-tax": `/api/statements/${stmt.id}/export?format=xero_tax`,
      "exp-qbo-csv": `/api/statements/${stmt.id}/export?format=qbo_csv`,
      "exp-qbo-ofx": `/api/statements/${stmt.id}/export?format=qbo_ofx`,
      "exp-xlsx": `/api/statements/${stmt.id}/export?format=xlsx`,
      "exp-json": `/api/statements/${stmt.id}/export?format=json`,
    };
    Object.entries(exportMap).forEach(([id, href]) => {
      const el = $(id);
      if (el) el.setAttribute("href", href);
    });

    // Transaction table
    const tbody = $("lb-rows-body");
    const checks = {};
    (proof.row_checks || []).forEach((c) => {
      checks[c.row_id] = c;
    });
    const taxOpts = TAX_CODES_BY_REGIME[stmt.tax_regime] || TAX_CODES_BY_REGIME.SG_GST;

    tbody.innerHTML = stmt.rows
      .map((row) => {
        const chk = checks[row.id] || {};
        const ok = chk.continuity_ok !== false;
        const fxNote =
          row.original_currency && row.original_amount
            ? `${row.original_currency} ${row.original_amount} @ ${row.fx_rate_to_statement}`
            : "—";
        const optionsHtml = taxOpts
          .map(
            ([code, label]) =>
              `<option value="${esc(code)}" ${code === row.tax_code ? "selected" : ""}>${esc(label)}</option>`
          )
          .join("");
        return `
          <tr data-row-id="${esc(row.id)}" class="${ok ? "" : "row-mismatch"}">
            <td class="num muted">${esc(row.row_index)}</td>
            <td><input class="cell-in num" data-field="date" value="${esc(row.date)}" /></td>
            <td>
              <input class="cell-in cell-wide" data-field="payee" value="${esc(row.payee)}" />
              <div class="sub-desc">${esc(row.description)}</div>
            </td>
            <td class="num"><input class="cell-in cell-amt num" data-field="debit" value="${esc(row.debit)}" /></td>
            <td class="num"><input class="cell-in cell-amt num" data-field="credit" value="${esc(row.credit)}" /></td>
            <td class="num">${row.stated_balance !== null ? esc(fmtMoney(row.stated_balance)) : "—"}</td>
            <td class="num">${ok ? '<span class="chk-ok">✓</span>' : `<span class="chk-bad">${esc(chk.balance_diff)}</span>`}</td>
            <td class="num sub-fx">${esc(fxNote)}</td>
            <td><select class="cell-sel" data-field="tax_code">${optionsHtml}</select></td>
            <td class="num">${esc(fmtMoney(chk.tax_net_amount))}</td>
            <td class="num">${esc(fmtMoney(chk.tax_amount))}</td>
          </tr>
        `;
      })
      .join("");

    wb.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  async function loadSample(sampleId) {
    setStatus(`Loading verified sample statement (${sampleId})…`, false);
    hideUpgradeWall();
    try {
      const stmt = await api("POST", "/api/statements/sample", { sample_id: sampleId });
      setStatus("", false);
      renderStatement(stmt);
      await refreshStatusPills();
    } catch (e) {
      setStatus(e.message, true);
    }
  }

  async function convertSelectedOrText() {
    hideUpgradeWall();
    const bankHint = ($("in-bank-hint") && $("in-bank-hint").value) || "";
    const ccyHint = ($("in-ccy-hint") && $("in-ccy-hint").value) || "";
    const baseHint = ($("in-base-hint") && $("in-base-hint").value) || "";
    const fxRate = ($("in-fx-rate") && $("in-fx-rate").value) || "1";
    const regimeHint = ($("in-tax-regime") && $("in-tax-regime").value) || "";
    const rawPaste = ($("in-paste-text") && $("in-paste-text").value.trim()) || "";

    let payload = {
      bank_hint: bankHint,
      currency_hint: ccyHint,
      base_currency_hint: baseHint,
      fx_rate_statement_to_base: fxRate,
      tax_regime_hint: regimeHint,
    };

    if (selectedFile) {
      setStatus(`Extracting & mathematically verifying ${selectedFile.name}…`, false);
      const buf = await selectedFile.arrayBuffer();
      const bytes = new Uint8Array(buf);
      let bin = "";
      for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
      payload.filename = selectedFile.name;
      payload.mime_type = selectedFile.type || "application/pdf";
      payload.content_base64 = btoa(bin);
    } else if (rawPaste) {
      setStatus("Parsing pasted statement text & running balance proof…", false);
      const bytes = new TextEncoder().encode(rawPaste);
      let bin = "";
      for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
      payload.filename = "pasted_statement.txt";
      payload.mime_type = "text/plain";
      payload.content_base64 = btoa(bin);
    } else {
      setStatus("Drop a bank PDF/CSV file, paste statement text, or click a 1-click sample below.", true);
      return;
    }

    try {
      const stmt = await api("POST", "/api/statements/convert", payload);
      setStatus("", false);
      renderStatement(stmt);
      await refreshStatusPills();
    } catch (e) {
      if (e.status === 402) {
        setStatus("", false);
        showUpgradeWall(e.message);
      } else {
        setStatus(e.message, true);
      }
    }
  }

  async function saveWorkbenchEdits() {
    if (!currentStatement) return;
    const trs = Array.from(document.querySelectorAll("#lb-rows-body tr"));
    const rowsById = {};
    currentStatement.rows.forEach((r) => {
      rowsById[r.id] = Object.assign({}, r);
    });
    const updatedRows = trs.map((tr) => {
      const id = tr.getAttribute("data-row-id");
      const base = rowsById[id] || { id };
      tr.querySelectorAll("[data-field]").forEach((el) => {
        base[el.getAttribute("data-field")] = el.value;
      });
      return base;
    });

    const payload = {
      opening_balance: $("wb-opening").value,
      closing_balance: $("wb-closing").value,
      statement_currency: $("wb-stmt-ccy").value,
      base_currency: $("wb-base-ccy").value,
      fx_rate_statement_to_base: $("wb-fx-rate").value,
      tax_regime: $("wb-tax-regime").value,
      rows: updatedRows,
    };

    try {
      setStatus("Re-calculating Decimal balance proof & tax splits…", false);
      const updated = await api("PATCH", `/api/statements/${currentStatement.id}`, payload);
      setStatus("", false);
      renderStatement(updated);
    } catch (e) {
      setStatus(e.message, true);
    }
  }

  async function activatePlan(planId) {
    try {
      const emailEl = $("lb-checkout-email");
      const email = emailEl ? emailEl.value.trim() : "";
      await api("POST", "/api/billing/activate", { plan_id: planId, email });
      hideUpgradeWall();
      setStatus(`Paddle MoR plan (${planId}) activated. Descriptor: LEDGERBRIDGE.COM`, false);
      await refreshStatusPills();
    } catch (e) {
      setStatus(e.message, true);
    }
  }

  function wireDropzone() {
    const dz = $("lb-dropzone");
    const fileIn = $("lb-file-input");
    const fileLabel = $("lb-file-label");
    if (!dz || !fileIn) return;

    dz.addEventListener("click", (e) => {
      if (e.target.tagName !== "INPUT" && e.target.tagName !== "BUTTON") {
        fileIn.click();
      }
    });
    fileIn.addEventListener("change", () => {
      if (fileIn.files && fileIn.files[0]) {
        selectedFile = fileIn.files[0];
        if (fileLabel) fileLabel.textContent = `${selectedFile.name} (${Math.max(1, Math.round(selectedFile.size / 1024))} KB)`;
      }
    });
    dz.addEventListener("dragover", (e) => {
      e.preventDefault();
      dz.classList.add("dz-active");
    });
    dz.addEventListener("dragleave", () => dz.classList.remove("dz-active"));
    dz.addEventListener("drop", (e) => {
      e.preventDefault();
      dz.classList.remove("dz-active");
      if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0]) {
        selectedFile = e.dataTransfer.files[0];
        if (fileLabel) fileLabel.textContent = `${selectedFile.name} (${Math.max(1, Math.round(selectedFile.size / 1024))} KB)`;
      }
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    wireDropzone();
    refreshStatusPills();

    const convertBtn = $("lb-btn-convert");
    if (convertBtn) convertBtn.addEventListener("click", convertSelectedOrText);

    const saveBtn = $("wb-btn-reverify");
    if (saveBtn) saveBtn.addEventListener("click", saveWorkbenchEdits);

    document.querySelectorAll("[data-sample-id]").forEach((btn) => {
      btn.addEventListener("click", () => loadSample(btn.getAttribute("data-sample-id")));
    });

    document.querySelectorAll("[data-activate-plan]").forEach((btn) => {
      btn.addEventListener("click", () => activatePlan(btn.getAttribute("data-activate-plan")));
    });
  });
})();
