/* Handy page behaviour: bearer-token calls, records rendered as they now are,
   people and records picked by name from lists, refusals shown where the user
   can see them, and sign-out clears what the last person saw. */
(function () {
  "use strict";

  const state = { token: null, user: null, jobs: [], bids: [], certs: [], invoices: [], users: [] };
  const TOKEN_KEY = "handy_token";

  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
  const money = (v) => (v === null || v === undefined || v === "") ? "—" : Number(v).toFixed(2);

  function notify(message, isError) {
    const box = $("notice");
    box.textContent = message;
    box.className = "notice show " + (isError === false ? "ok" : "error");
  }

  function hasRole(role) {
    return !!(state.user && Array.isArray(state.user.roles) && state.user.roles.includes(role));
  }

  async function api(path, method, body) {
    const headers = {};
    if (state.token) headers["Authorization"] = "Bearer " + state.token;
    let payload = null;
    if (body instanceof FormData) {
      payload = body;
    } else if (body !== undefined && body !== null) {
      headers["Content-Type"] = "application/json";
      payload = JSON.stringify(body);
    }
    const res = await fetch(path, { method: method || "GET", headers: headers, body: payload });
    const text = await res.text();
    let data = null;
    if (text) {
      try { data = JSON.parse(text); } catch (e) { data = text; }
    }
    if (!res.ok) {
      let detail = (data && typeof data === "object" && data.detail) ? data.detail : (data || res.statusText);
      if (typeof detail !== "string") detail = JSON.stringify(detail);
      throw new Error(detail || ("HTTP " + res.status));
    }
    return data;
  }

  function table(container, columns, rowsHtml) {
    if (!rowsHtml.length) {
      container.innerHTML = '<p class="hint">No records.</p>';
      return;
    }
    let html = "<table><thead><tr>";
    columns.forEach((c) => { html += "<th>" + esc(c) + "</th>"; });
    html += "</tr></thead><tbody>";
    rowsHtml.forEach((r) => { html += "<tr>" + r.map((cell) => "<td>" + cell + "</td>").join("") + "</tr>"; });
    html += "</tbody></table>";
    container.innerHTML = html;
  }

  function options(select, items, placeholder) {
    const current = select.value;
    let html = "";
    if (placeholder !== undefined) html += '<option value="">' + esc(placeholder) + "</option>";
    items.forEach((it) => { html += '<option value="' + esc(it.value) + '">' + esc(it.label) + "</option>"; });
    select.innerHTML = html;
    if (current && Array.from(select.options).some((o) => o.value === current)) select.value = current;
  }

  function clearDynamic() {
    const ids = ["account-info", "jobs-list", "job-bids", "action-job", "action-bid", "bids-list",
      "my-bid-select", "certs-list", "review-cert", "cert-detail", "invoices-list", "invoice-detail",
      "correct-invoice-select", "payouts-list", "ledger-list", "export-result", "audit-result",
      "audit-list", "notify-user", "notifications-list", "notify-result", "answer-result", "users-list",
      "job-bids", "session-info"];
    ids.forEach((id) => { const el = $(id); if (el) el.innerHTML = ""; });
    state.jobs = []; state.bids = []; state.certs = []; state.invoices = []; state.users = [];
  }

  function showAuth() {
    $("auth-section").hidden = false;
    $("app-section").hidden = true;
  }

  function showApp() {
    $("auth-section").hidden = true;
    $("app-section").hidden = false;
  }

  async function refreshMe() {
    const me = await api("/v1/auth/me");
    state.user = me;
    showApp();
    $("session-info").innerHTML = "<strong>" + esc(me.full_name) + "</strong><br>" +
      esc(me.email) + "<br>Roles: " + esc(me.roles.join(", "));
    $("account-info").innerHTML = '<div class="box">Signed in as <strong>' + esc(me.full_name) +
      "</strong> (" + esc(me.email) + "). Roles: " + esc(me.roles.join(", ")) +
      ". Party profiles: " + esc(Object.keys(me.profiles || {}).map((role) => role + "=" + me.profiles[role]).join(", ")) + "</div>";
    $("name-input").value = me.full_name;
    await loadAll();
  }

  async function safe(fn) {
    try { await fn(); } catch (err) { notify(err.message || String(err)); }
  }

  async function loadAll() {
    await safe(refreshJobs);
    await safe(refreshBids);
    if (hasRole("contractor") || hasRole("admin")) await safe(refreshCerts);
    await safe(refreshInvoices);
    if (hasRole("contractor") || hasRole("admin")) await safe(refreshPayouts);
    if (hasRole("admin")) {
      await safe(refreshLedger);
      await safe(refreshAudit);
      await safe(refreshNotifications);
      await safe(refreshUsers);
    }
  }

  // ---------- Jobs ----------
  function jobLabel(job) {
    return job.description + " — " + job.trade_category + " [" + job.job_id.slice(-6) + "] (" + job.status + ")";
  }

  function updateJobSelects() {
    options($("action-job"), state.jobs.map((j) => ({ value: j.job_id, label: jobLabel(j) })), "Pick a job");
    const openJobs = state.jobs.filter((j) => j.status === "open");
    options($("bid-job"), openJobs.map((j) => ({ value: j.job_id, label: jobLabel(j) })), "Pick an open job");
    const invoiceJobs = state.jobs.filter((j) => j.status !== "open" && j.status !== "cancelled");
    options($("invoice-job"), invoiceJobs.map((j) => ({ value: j.job_id, label: jobLabel(j) })), "Pick an awarded job");
    updateJobActions();
  }

  function myProfileId(role) {
    const profiles = state.user && state.user.profiles;
    if (!profiles || typeof profiles !== "object") return null;
    return profiles[role] || null;
  }

  function canEditJob(job) {
    if (!job || job.status !== "open") return false;
    const customerProfile = myProfileId("customer");
    return !!(customerProfile && job.customer_profile_id === customerProfile);
  }

  function clearJobEdit() {
    ["edit-description", "edit-location", "edit-date", "edit-budget"].forEach((id) => {
      const input = $(id);
      if (input) input.value = "";
    });
  }

  function fillJobEdit(job) {
    if (!canEditJob(job)) { clearJobEdit(); return; }
    $("edit-description").value = job.description;
    $("edit-location").value = job.location_text;
    $("edit-date").value = job.preferred_date;
    $("edit-budget").value = job.budget_aed;
  }

  function updateJobActions() {
    const job = state.jobs.find((j) => j.job_id === $("action-job").value);
    const visible = {
      "btn-award": false, "btn-start": false, "btn-mark-done": false, "btn-release": false,
      "btn-remove": false, "btn-cancel": false, "btn-close": false,
    };
    if (job) {
      const customerProfile = myProfileId("customer");
      const isOwner = !!(customerProfile && job.customer_profile_id === customerProfile);
      const isAdmin = hasRole("admin");
      const isAwardedContractor = !!(
        hasRole("contractor") && job.contractor_name &&
        state.user && job.contractor_name === state.user.full_name
      );
      visible["btn-award"] = job.status === "open" && isOwner;
      visible["btn-start"] = job.status === "awarded" && (isAdmin || isAwardedContractor);
      visible["btn-mark-done"] = job.status === "in_progress" && isOwner;
      visible["btn-release"] = job.status === "marked_done" && isOwner;
      visible["btn-remove"] = job.status === "open" && isOwner;
      visible["btn-cancel"] = ["open", "awarded", "in_progress"].includes(job.status) &&
        (isOwner || isAdmin);
      visible["btn-close"] = job.status === "paid" && (isOwner || isAdmin);
    }
    Object.keys(visible).forEach((id) => {
      const button = $(id);
      if (button) button.hidden = !visible[id];
    });
    const editDetails = $("job-edit-details");
    const editable = canEditJob(job);
    if (editDetails) editDetails.hidden = !editable;
    ["edit-description", "edit-location", "edit-date", "edit-budget"].forEach((id) => {
      const input = $(id);
      if (input) input.disabled = !editable;
    });
    if (!editable) clearJobEdit();
  }

  async function refreshJobs() {
    const params = new URLSearchParams();
    if ($("jobs-filter-status").value) params.set("status", $("jobs-filter-status").value);
    if ($("jobs-filter-trade").value) params.set("trade_category", $("jobs-filter-trade").value);
    if ($("jobs-filter-keyword").value.trim()) params.set("keyword", $("jobs-filter-keyword").value.trim());
    const qs = params.toString();
    const jobs = await api("/v1/jobs" + (qs ? "?" + qs : ""));
    state.jobs = jobs;
    const cols = ["Job", "Trade", "Description", "Location", "Status", "Budget AED", "Agreed", "Fee", "VAT",
      "Net", "Customer", "Contractor", "Actions"];
    const rows = jobs.map((j) => [
      esc(j.job_id),
      esc(j.trade_category),
      esc(j.description),
      esc(j.location_text),
      '<span class="status status-' + esc(j.status) + '">' + esc(j.status) + "</span>",
      money(j.budget_aed), money(j.agreed_price_aed), money(j.fee_aed), money(j.vat_aed),
      money(j.contractor_net_aed), esc(j.customer_name || j.customer_profile_id),
      esc(j.contractor_name || j.contractor_profile_id || "—"),
      '<button class="small secondary" data-use-job="' + esc(j.job_id) + '">Use</button>' +
      (canEditJob(j) ? '<button class="small secondary" data-edit-job="' + esc(j.job_id) + '">Edit</button>' : '') +
      '<button class="small secondary" data-show-bids="' + esc(j.job_id) + '">Bids</button>',
    ]);
    table($("jobs-list"), cols, rows);
    updateJobSelects();
  }

  async function showBidsFor(jobId) {
    if (!jobId) { notify("Pick a job first."); return; }
    try {
      const bids = await api("/v1/jobs/" + encodeURIComponent(jobId) + "/bids");
      const cols = ["Bid", "Contractor", "Amount AED", "Currency", "Days", "Note", "Status", "Created", "Pick"];
      const rows = bids.map((b) => [
        esc(b.bid_id), esc(b.contractor_name || b.contractor_profile_id), money(b.amount_aed), esc(b.currency),
        esc(b.duration_days), esc(b.note || "—"),
        '<span class="status status-' + esc(b.status) + '">' + esc(b.status) + "</span>",
        esc(b.created_at),
        '<button class="small" data-pick-bid="' + esc(b.bid_id) + '">Pick bid</button>',
      ]);
      table($("job-bids"), cols, rows);
      options($("action-bid"), bids.map((b) => ({
        value: b.bid_id,
        label: "Bid " + b.bid_id.slice(-6) + " — " + (b.contractor_name || b.contractor_profile_id) +
          " — AED " + money(b.amount_aed) + " (" + b.status + ")",
      })), "Pick a bid");
      notify("Loaded " + bids.length + " visible bid(s) for job " + jobId + ".", false);
    } catch (err) { notify(err.message || String(err)); }
  }

  function actionJobId() {
    const id = $("action-job").value;
    if (!id) { notify("Pick a job in the Job actions list first."); return null; }
    return id;
  }

  async function afterAction(message) {
    notify(message, false);
    await loadAll();
  }

  // ---------- Bids ----------
  async function refreshBids() {
    const bids = await api("/v1/bids");
    state.bids = bids;
    const cols = ["Bid", "Job", "Contractor", "Amount AED", "Currency", "Days", "Note", "Status", "Created"];
    const rows = bids.map((b) => [
      esc(b.bid_id), esc(b.job_id), esc(b.contractor_name || b.contractor_profile_id), money(b.amount_aed),
      esc(b.currency), esc(b.duration_days), esc(b.note || "—"),
      '<span class="status status-' + esc(b.status) + '">' + esc(b.status) + "</span>", esc(b.created_at),
    ]);
    table($("bids-list"), cols, rows);
    options($("my-bid-select"), bids.map((b) => ({
      value: b.bid_id,
      label: "Job " + b.job_id.slice(-6) + " — AED " + money(b.amount_aed) + " — " + b.status,
    })), "Pick one of my bids");
  }

  function fillBidEdit() {
    const bid = state.bids.find((b) => b.bid_id === $("my-bid-select").value);
    if (!bid) return;
    $("bid-edit-amount").value = bid.amount_aed;
    $("bid-edit-days").value = bid.duration_days;
    $("bid-edit-note").value = bid.note || "";
  }

  // ---------- Certificates ----------
  async function refreshCerts() {
    const certs = await api("/v1/certificates");
    state.certs = certs;
    const cols = ["Certificate", "Contractor", "Trade", "Type", "Number", "Expires", "Status", "Document SHA-256"];
    const rows = certs.map((c) => [
      esc(c.certificate_id), esc(c.contractor_profile_id), esc(c.trade_category), esc(c.certificate_type),
      esc(c.certificate_number), esc(c.expires_on),
      '<span class="status status-' + esc(c.status) + '">' + esc(c.status) + "</span>",
      esc(String(c.document_sha256 || "").slice(0, 16) + "…"),
    ]);
    table($("certs-list"), cols, rows);
    options($("review-cert"), certs.map((c) => ({
      value: c.certificate_id,
      label: c.certificate_type + " " + c.certificate_number + " (" + c.trade_category + ") [" + c.status + "]",
    })), "Pick a certificate");
  }

  // ---------- Invoices ----------
  async function refreshInvoices() {
    const invoices = await api("/v1/invoices");
    state.invoices = invoices;
    const cols = ["Invoice", "Job", "Customer", "Contractor", "Version", "Kind", "Status", "Agreed AED",
      "Fee AED", "VAT AED", "Net AED", "Currency", "Issued"];
    const rows = invoices.map((i) => [
      esc(i.invoice_id), esc(i.job_id), esc(i.customer_name || i.customer_profile_id || "—"),
      esc(i.contractor_name || i.contractor_profile_id || "—"), esc(i.version), esc(i.kind),
      '<span class="status status-' + esc(i.status) + '">' + esc(i.status) + "</span>",
      money(i.agreed_price_aed), money(i.fee_aed), money(i.vat_aed), money(i.contractor_net_aed),
      esc(i.currency), esc(i.issued_at),
    ]);
    table($("invoices-list"), cols, rows);
    options($("correct-invoice-select"), invoices.map((i) => ({
      value: i.invoice_id,
      label: "Invoice " + i.invoice_id.slice(-8) + " job " + i.job_id.slice(-6) + " v" + i.version +
        " " + i.kind + " (" + i.status + ")",
    })), "Pick an invoice");
  }

  function renderInvoiceDetail(inv) {
    $("invoice-detail").innerHTML = '<div class="box"><strong>Invoice ' + esc(inv.invoice_id) +
      "</strong> — job " + esc(inv.job_id) + ", version " + esc(inv.version) + ", kind " + esc(inv.kind) +
      ", status " + esc(inv.status) + "<br>Customer: " +
      esc(inv.customer_name || inv.customer_profile_id || "—") + " · Contractor: " +
      esc(inv.contractor_name || inv.contractor_profile_id || "—") +
      "<br>Agreed price: AED " + money(inv.agreed_price_aed) +
      " · Platform fee: AED " + money(inv.fee_aed) + " · VAT: AED " + money(inv.vat_aed) +
      " · Contractor net: AED " + money(inv.contractor_net_aed) + " · Currency: " + esc(inv.currency) +
      "<br>Rounding rule: " + esc(inv.rounding_rule || "") +
      (inv.tax_inclusive ? " · price includes VAT" : " · VAT added on top of the price") + "</div>";
  }

  // ---------- Ledger ----------
  async function refreshPayouts() {
    const payouts = await api("/v1/payouts");
    const cols = ["Entry", "Job", "Type", "Amount AED", "Currency", "Created", "Actor"];
    table($("payouts-list"), cols, payouts.map((p) => [
      esc(p.entry_id), esc(p.job_id), esc(p.entry_type), money(p.amount_aed), esc(p.currency),
      esc(p.created_at), esc(p.actor_user_id || "—"),
    ]));
  }

  async function refreshLedger() {
    if (!hasRole("admin")) return;
    const lines = await api("/v1/ledger");
    const cols = ["Entry", "Job", "Type", "Amount AED", "Currency", "Created", "Actor"];
    table($("ledger-list"), cols, lines.map((p) => [
      esc(p.entry_id), esc(p.job_id), esc(p.entry_type), money(p.amount_aed), esc(p.currency),
      esc(p.created_at), esc(p.actor_user_id || "—"),
    ]));
  }

  // ---------- Audit ----------
  async function refreshAudit() {
    if (!hasRole("admin")) return;
    const params = new URLSearchParams();
    if ($("audit-action").value.trim()) params.set("action", $("audit-action").value.trim());
    if ($("audit-from").value) params.set("date_from", $("audit-from").value);
    if ($("audit-to").value) params.set("date_to", $("audit-to").value);
    const qs = params.toString();
    const rows = await api("/v1/audit" + (qs ? "?" + qs : ""));
    const cols = ["Seq", "When", "Actor", "Action", "Entity", "Id", "Before", "After", "Entry hash"];
    table($("audit-list"), cols, rows.map((a) => [
      esc(a.audit_id), esc(a.created_at), esc(a.actor_email || "—"), esc(a.action),
      esc(a.entity_type || "—"), esc(a.entity_id || "—"),
      "<code>" + esc(JSON.stringify(a.before)) + "</code>",
      "<code>" + esc(JSON.stringify(a.after)) + "</code>",
      "<code>" + esc(String(a.entry_hash || "").slice(0, 16) + "…") + "</code>",
    ]));
  }

  // ---------- Notifications ----------
  async function refreshUsers() {
    if (!hasRole("admin")) return;
    const users = await api("/v1/admin/users");
    state.users = users;
    const cols = ["User", "Email", "Full name", "Roles"];
    table($("users-list"), cols, users.map((u) => [
      esc(u.user_id), esc(u.email), esc(u.full_name), esc(u.roles.join(", ")),
    ]));
    options($("notify-user"), users.map((u) => ({
      value: u.user_id, label: u.full_name + " <" + u.email + "> (" + u.roles.join(", ") + ")",
    })), "Pick a stored user");
  }

  async function refreshNotifications() {
    if (!hasRole("admin")) return;
    const rows = await api("/v1/admin/notifications");
    const cols = ["Notification", "To user", "Channel", "Subject", "Status", "Sent", "Attempts", "Message id", "Error", "Created"];
    table($("notifications-list"), cols, rows.map((n) => [
      esc(n.notification_id), esc(n.to_user_id || "—"), esc(n.channel), esc(n.subject),
      '<span class="status status-' + esc(n.status) + '">' + esc(n.status) + "</span>",
      n.sent ? "yes" : "no", esc(n.attempts), esc(n.message_id || "—"), esc(n.error || "—"), esc(n.created_at),
    ]));
  }

  // ---------- Auth forms ----------
  async function signIn(email, password) {
    const res = await api("/v1/auth/signin", "POST", { email: email, password: password });
    state.token = res.access_token;
    localStorage.setItem(TOKEN_KEY, res.access_token);
    await refreshMe();
    notify("Signed in as " + res.full_name + ".", false);
  }

  function signOut(showMessage) {
    localStorage.removeItem(TOKEN_KEY);
    state.token = null;
    state.user = null;
    clearDynamic();
    document.querySelectorAll("form").forEach((f) => { try { f.reset(); } catch (e) { /* ignore */ } });
    $("session-info").innerHTML = "";
    ["btn-award", "btn-start", "btn-mark-done", "btn-release", "btn-remove", "btn-cancel", "btn-close"]
      .forEach((id) => { const button = $(id); if (button) button.hidden = true; });
    showAuth();
    if (showMessage !== false) notify("Signed out. What the last person saw has been cleared.", false);
  }

  // ---------- Wiring ----------
  function wire() {
    $("signin-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      try { await signIn($("signin-email").value.trim(), $("signin-password").value); }
      catch (err) { notify(err.message || String(err)); }
    });

    $("signup-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const roles = [];
      if ($("role-customer").checked) roles.push("customer");
      if ($("role-contractor").checked) roles.push("contractor");
      if ($("role-admin").checked) roles.push("admin");
      const email = $("signup-email").value.trim();
      const password = $("signup-password").value;
      try {
        await api("/v1/auth/signup", "POST", {
          email: email, password: password, full_name: $("signup-name").value.trim(), roles: roles,
        });
        await signIn(email, password);
      } catch (err) { notify(err.message || String(err)); }
    });

    $("signout-btn").addEventListener("click", () => signOut(true));

    $("name-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      try {
        await api("/v1/users/me", "PATCH", { full_name: $("name-input").value.trim() });
        notify("Name updated.", false);
        await refreshMe();
      } catch (err) { notify(err.message || String(err)); }
    });

    $("password-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      try {
        await api("/v1/auth/change-password", "POST", {
          current_password: $("password-current").value, new_password: $("password-new").value,
        });
        $("password-current").value = ""; $("password-new").value = "";
        notify("Password changed.", false);
      } catch (err) { notify(err.message || String(err)); }
    });

    $("jobs-refresh").addEventListener("click", () => safe(refreshJobs));
    $("job-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      try {
        const job = await api("/v1/jobs", "POST", {
          trade_category: $("job-trade").value,
          description: $("job-description").value.trim(),
          location_text: $("job-location").value.trim(),
          latitude: Number($("job-lat").value),
          longitude: Number($("job-lon").value),
          preferred_date: $("job-date").value,
          budget_aed: Number($("job-budget").value),
          currency: $("job-currency").value,
          tax_inclusive: $("job-tax-inclusive").checked,
        });
        notify("Job posted: " + job.job_id, false);
        await loadAll();
      } catch (err) { notify(err.message || String(err)); }
    });

    $("jobs-list").addEventListener("click", async (ev) => {
      const t = ev.target;
      if (!(t instanceof HTMLElement)) return;
      if (t.dataset.useJob) {
        $("action-job").value = t.dataset.useJob;
        $("invoice-job").value = t.dataset.useJob;
        updateJobActions();
        notify("Selected job " + t.dataset.useJob + ".", false);
      } else if (t.dataset.editJob) {
        const job = state.jobs.find((j) => j.job_id === t.dataset.editJob);
        if (job && canEditJob(job)) {
          $("action-job").value = job.job_id;
          updateJobActions();
          fillJobEdit(job);
          notify("Job " + job.job_id + " loaded into the edit form.", false);
        } else if (job) {
          notify("Only the customer can edit an open job. Closed and cancelled jobs are locked.", true);
        }
      } else if (t.dataset.showBids) {
        $("action-job").value = t.dataset.showBids;
        updateJobActions();
        await showBidsFor(t.dataset.showBids);
      }
    });

    $("action-job").addEventListener("change", () => {
      updateJobActions();
      const jobId = $("action-job").value;
      if (!jobId) return;
      const job = state.jobs.find((j) => j.job_id === jobId);
      fillJobEdit(job);
      showBidsFor(jobId);
    });

    $("job-bids").addEventListener("click", (ev) => {
      const t = ev.target;
      if (t instanceof HTMLElement && t.dataset.pickBid) {
        $("action-bid").value = t.dataset.pickBid;
        notify("Selected bid " + t.dataset.pickBid + ".", false);
      }
    });

    $("btn-load-bids").addEventListener("click", () => {
      const jobId = actionJobId();
      if (jobId) showBidsFor(jobId);
    });

    $("btn-award").addEventListener("click", async () => {
      const jobId = actionJobId(); if (!jobId) return;
      const bidId = $("action-bid").value;
      if (!bidId) { notify("Pick a bid on the job first (Show bids, then Pick bid)."); return; }
      try {
        await api("/v1/jobs/" + encodeURIComponent(jobId) + "/award", "POST", { bid_id: bidId });
        await afterAction("Job " + jobId + " awarded. The hold froze the price, fee, VAT and net.");
      } catch (err) { notify(err.message || String(err)); }
    });

    $("btn-start").addEventListener("click", async () => {
      const jobId = actionJobId(); if (!jobId) return;
      try { await api("/v1/jobs/" + encodeURIComponent(jobId) + "/start", "POST", {}); await afterAction("Job started."); }
      catch (err) { notify(err.message || String(err)); }
    });

    $("btn-mark-done").addEventListener("click", async () => {
      const jobId = actionJobId(); if (!jobId) return;
      try {
        await api("/v1/jobs/" + encodeURIComponent(jobId) + "/mark-done", "POST",
          { completion_note: $("mark-done-note").value.trim() });
        await afterAction("Job marked done.");
      } catch (err) { notify(err.message || String(err)); }
    });

    $("btn-release").addEventListener("click", async () => {
      const jobId = actionJobId(); if (!jobId) return;
      try {
        const res = await api("/v1/jobs/" + encodeURIComponent(jobId) + "/release", "POST", {});
        await afterAction("Payment released: net AED " + money(res.contractor_net_aed) + ", fee AED " +
          money(res.fee_aed) + ", VAT AED " + money(res.vat_aed) + ".");
      } catch (err) { notify(err.message || String(err)); }
    });

    $("btn-remove").addEventListener("click", async () => {
      const jobId = actionJobId(); if (!jobId) return;
      try { await api("/v1/jobs/" + encodeURIComponent(jobId), "DELETE"); await afterAction("Job removed."); }
      catch (err) { notify(err.message || String(err)); }
    });

    $("btn-cancel").addEventListener("click", async () => {
      const jobId = actionJobId(); if (!jobId) return;
      try {
        const res = await api("/v1/jobs/" + encodeURIComponent(jobId) + "/cancel", "POST",
          { reason: $("action-reason").value.trim() });
        await afterAction("Job cancelled. Refund: " + res.refund_status + " AED " + money(res.refund_amount_aed) + ".");
      } catch (err) { notify(err.message || String(err)); }
    });

    $("btn-close").addEventListener("click", async () => {
      const jobId = actionJobId(); if (!jobId) return;
      try {
        await api("/v1/jobs/" + encodeURIComponent(jobId) + "/close", "POST",
          { reason: $("action-reason").value.trim() });
        await afterAction("Job closed.");
      } catch (err) { notify(err.message || String(err)); }
    });

    $("job-edit-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const jobId = actionJobId(); if (!jobId) return;
      const job = state.jobs.find((j) => j.job_id === jobId);
      if (!canEditJob(job)) {
        notify("Only the customer can edit an open job. Closed and cancelled jobs are locked.", true);
        return;
      }
      const body = { description: $("edit-description").value.trim() };
      if ($("edit-location").value.trim()) body.location_text = $("edit-location").value.trim();
      if ($("edit-date").value) body.preferred_date = $("edit-date").value;
      if ($("edit-budget").value) body.budget_aed = Number($("edit-budget").value);
      try { await api("/v1/jobs/" + encodeURIComponent(jobId), "PATCH", body); await afterAction("Job edited."); }
      catch (err) { notify(err.message || String(err)); }
    });

    $("job-correct-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const jobId = actionJobId(); if (!jobId) return;
      try {
        await api("/v1/jobs/" + encodeURIComponent(jobId) + "/correct", "POST", {
          field: $("correct-field").value,
          new_value: $("correct-value").value.trim(),
          reason: $("correct-reason").value.trim(),
        });
        await afterAction("Job corrected; the old value is kept in the audit history.");
      } catch (err) { notify(err.message || String(err)); }
    });

    $("bids-refresh").addEventListener("click", () => safe(refreshBids));
    $("bid-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const jobId = $("bid-job").value;
      if (!jobId) { notify("Pick an open job first."); return; }
      try {
        const bid = await api("/v1/jobs/" + encodeURIComponent(jobId) + "/bids", "POST", {
          amount_aed: Number($("bid-amount").value),
          currency: $("bid-currency").value,
          duration_days: parseInt($("bid-days").value, 10),
          note: $("bid-note").value.trim(),
        });
        notify("Bid placed: " + bid.bid_id, false);
        await loadAll();
      } catch (err) { notify(err.message || String(err)); }
    });

    $("my-bid-select").addEventListener("change", fillBidEdit);

    $("bid-edit-btn").addEventListener("click", async () => {
      const bidId = $("my-bid-select").value;
      if (!bidId) { notify("Pick one of your bids first."); return; }
      const body = {
        amount_aed: Number($("bid-edit-amount").value),
        currency: "AED",
      };
      if ($("bid-edit-days").value) body.duration_days = parseInt($("bid-edit-days").value, 10);
      body.note = $("bid-edit-note").value.trim();
      try { await api("/v1/bids/" + encodeURIComponent(bidId), "PATCH", body); await afterAction("Bid updated."); }
      catch (err) { notify(err.message || String(err)); }
    });

    $("bid-withdraw-btn").addEventListener("click", async () => {
      const bidId = $("my-bid-select").value;
      if (!bidId) { notify("Pick one of your bids first."); return; }
      try { await api("/v1/bids/" + encodeURIComponent(bidId), "DELETE"); await afterAction("Bid withdrawn."); }
      catch (err) { notify(err.message || String(err)); }
    });

    $("certs-refresh").addEventListener("click", () => safe(refreshCerts));
    $("cert-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const fileInput = $("cert-document");
      if (!fileInput.files.length) { notify("Choose a certificate document file."); return; }
      const fd = new FormData();
      fd.append("trade_category", $("cert-trade").value);
      fd.append("certificate_type", $("cert-type").value);
      fd.append("certificate_number", $("cert-number").value.trim());
      fd.append("expires_on", $("cert-expires").value);
      fd.append("document", fileInput.files[0], fileInput.files[0].name);
      try {
        const cert = await api("/v1/certificates", "POST", fd);
        notify("Certificate uploaded: " + cert.certificate_id + " (pending review).", false);
        await loadAll();
      } catch (err) { notify(err.message || String(err)); }
    });

    async function reviewCert(decision) {
      const certId = $("review-cert").value;
      if (!certId) { notify("Pick a certificate first."); return; }
      try {
        await api("/v1/certificates/" + encodeURIComponent(certId) + "/review", "POST",
          { decision: decision, reason: $("review-reason").value.trim() });
        await afterAction("Certificate " + decision + ".");
      } catch (err) { notify(err.message || String(err)); }
    }
    $("btn-approve").addEventListener("click", () => reviewCert("approved"));
    $("btn-reject").addEventListener("click", () => reviewCert("rejected"));

    $("btn-revoke").addEventListener("click", async () => {
      const certId = $("review-cert").value;
      if (!certId) { notify("Pick a certificate first."); return; }
      try {
        await api("/v1/certificates/" + encodeURIComponent(certId) + "/revoke", "POST",
          { reason: $("review-reason").value.trim() });
        await afterAction("Certificate approval revoked.");
      } catch (err) { notify(err.message || String(err)); }
    });

    $("btn-cert-detail").addEventListener("click", async () => {
      const certId = $("review-cert").value;
      if (!certId) { notify("Pick a certificate first."); return; }
      try {
        const c = await api("/v1/certificates/" + encodeURIComponent(certId));
        $("cert-detail").innerHTML = '<div class="box"><strong>' + esc(c.certificate_id) + "</strong> — " +
          esc(c.certificate_type) + " " + esc(c.certificate_number) + " (" + esc(c.trade_category) + "), status " +
          esc(c.status) + ", expires " + esc(c.expires_on) + ", version " + esc(c.version) +
          "<br>Reviewed by: " + esc(c.reviewed_by_user_id || "—") + " · reason: " + esc(c.reason || "—") +
          "<br>Document: " + esc(c.document_filename || "—") + " · SHA-256 " + esc(c.document_sha256) +
          '<pre>' + esc(c.document_text || "") + "</pre></div>";
      } catch (err) { notify(err.message || String(err)); }
    });

    $("btn-resubmit").addEventListener("click", async () => {
      const certId = $("review-cert").value;
      if (!certId) { notify("Pick a certificate first."); return; }
      const fileInput = $("resubmit-file");
      if (!fileInput.files.length) { notify("Choose the corrected document file."); return; }
      const fd = new FormData();
      fd.append("document", fileInput.files[0], fileInput.files[0].name);
      try {
        const res = await api("/v1/certificates/" + encodeURIComponent(certId) + "/resubmit", "POST", fd);
        await afterAction("Certificate resubmitted under the same reference (version " + res.version + ").");
      } catch (err) { notify(err.message || String(err)); }
    });

    $("btn-generate-invoice").addEventListener("click", async () => {
      const jobId = $("invoice-job").value;
      if (!jobId) { notify("Pick an awarded job first."); return; }
      try {
        const inv = await api("/v1/jobs/" + encodeURIComponent(jobId) + "/invoices", "POST",
          { kind: $("invoice-kind").value });
        renderInvoiceDetail(inv);
        notify("Invoice generated: " + inv.invoice_id + " (version " + inv.version + ").", false);
        await refreshInvoices();
      } catch (err) { notify(err.message || String(err)); }
    });

    $("btn-current-invoice").addEventListener("click", async () => {
      const jobId = $("invoice-job").value;
      if (!jobId) { notify("Pick a job first."); return; }
      try {
        const inv = await api("/v1/jobs/" + encodeURIComponent(jobId) + "/invoice");
        renderInvoiceDetail(inv);
        notify("Loaded invoice " + inv.invoice_id + ".", false);
      } catch (err) { notify(err.message || String(err)); }
    });

    $("invoices-refresh").addEventListener("click", () => safe(refreshInvoices));

    $("btn-correct-invoice").addEventListener("click", async () => {
      const invoiceId = $("correct-invoice-select").value;
      if (!invoiceId) { notify("Pick an invoice first."); return; }
      try {
        const res = await api("/v1/invoices/" + encodeURIComponent(invoiceId) + "/correct", "POST", {
          corrected_price_aed: Number($("correct-price").value),
          reason: $("invoice-correct-reason").value.trim(),
        });
        notify("Corrected invoice issued: version " + res.version + ", delta AED " + money(res.delta_price_aed) +
          " (fee " + money(res.adjustment_fee_aed) + ", VAT " + money(res.adjustment_vat_aed) +
          ", net " + money(res.adjustment_net_aed) + "). The hold was not edited.", false);
        await loadAll();
      } catch (err) { notify(err.message || String(err)); }
    });

    $("payouts-refresh").addEventListener("click", () => safe(refreshPayouts));
    $("ledger-refresh").addEventListener("click", () => safe(refreshLedger));

    $("export-btn").addEventListener("click", async () => {
      const params = new URLSearchParams();
      params.set("kind", $("export-kind").value);
      params.set("format", $("export-format").value);
      if ($("export-from").value) params.set("date_from", $("export-from").value);
      if ($("export-to").value) params.set("date_to", $("export-to").value);
      if ($("export-status").value) params.set("status", $("export-status").value);
      if ($("export-trade").value) params.set("trade_category", $("export-trade").value);
      if ($("export-contractor-email").value.trim()) params.set("contractor_email", $("export-contractor-email").value.trim());
      try {
        const res = await api("/v1/exports?" + params.toString());
        let html = '<div class="box">' + esc(res.filename) + " · " + esc(res.media_type) + " · rows: " +
          esc(res.row_count) + " · ";
        if (res.media_type === "application/pdf") {
          html += '<a download="' + esc(res.filename) + '" href="data:application/pdf;base64,' +
            esc(res.content) + '">Download PDF</a></div>';
        } else {
          const blob = new Blob([res.content], { type: "text/csv" });
          const url = URL.createObjectURL(blob);
          html += '<a download="' + esc(res.filename) + '" href="' + url + '">Download CSV</a>' +
            "<pre>" + esc(String(res.content).slice(0, 4000)) + "</pre></div>";
        }
        $("export-result").innerHTML = html;
        notify("Exported " + res.row_count + " row(s) to " + res.filename + ".", false);
      } catch (err) { notify(err.message || String(err)); }
    });

    $("audit-refresh").addEventListener("click", () => safe(refreshAudit));
    $("audit-verify").addEventListener("click", async () => {
      try {
        const res = await api("/v1/audit/verify");
        $("audit-result").innerHTML = '<div class="box">Chain valid: <strong>' + (res.valid ? "yes" : "no") +
          "</strong> · entries: " + esc(res.count) + " · first broken seq: " +
          esc(res.first_broken_seq === null ? "none" : res.first_broken_seq) + "<br>" + esc(res.message) + "</div>";
        notify("Audit chain verified: " + (res.valid ? "intact" : "BROKEN") + ".", !res.valid ? true : false);
      } catch (err) { notify(err.message || String(err)); }
    });

    $("users-refresh").addEventListener("click", () => safe(refreshUsers));
    $("user-create-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const roles = [];
      if ($("new-role-customer").checked) roles.push("customer");
      if ($("new-role-contractor").checked) roles.push("contractor");
      if ($("new-role-admin").checked) roles.push("admin");
      try {
        const created = await api("/v1/admin/users", "POST", {
          email: $("new-user-email").value.trim(),
          full_name: $("new-user-name").value.trim(),
          password: $("new-user-password").value,
          roles: roles,
        });
        notify("User created: " + created.email + " (" + created.roles.join(", ") + ").", false);
        $("user-create-form").reset();
        await refreshUsers();
      } catch (err) { notify(err.message || String(err)); }
    });

    $("notify-refresh").addEventListener("click", () => safe(refreshNotifications));
    $("notify-send").addEventListener("click", async () => {
      const userId = $("notify-user").value;
      if (!userId) { notify("Pick a stored user by name first."); return; }
      try {
        const res = await api("/v1/admin/notifications", "POST", {
          to_user_id: userId, channel: "email",
          subject: $("notify-subject").value.trim(), message: $("notify-message").value.trim(),
        });
        $("notify-result").innerHTML = '<div class="box">Status: <strong>' + esc(res.status) +
          "</strong> · sent: " + (res.sent ? "yes" : "no") + " · attempts: " + esc(res.attempts) +
          " · message id: " + esc(res.message_id || "—") + " · error: " + esc(res.error || "—") + "</div>";
        notify("Email attempt recorded: " + res.status + ".", !res.sent);
        await refreshNotifications();
      } catch (err) { notify(err.message || String(err)); }
    });

    $("ask-btn").addEventListener("click", async () => {
      const question = $("question-input").value.trim();
      if (!question) { notify("Type a question first."); return; }
      try {
        const res = await api("/v1/answers", "POST", { question: question });
        let cit = "";
        if (Array.isArray(res.citations) && res.citations.length) {
          cit = "<h3>Sources cited</h3><ul>";
          res.citations.forEach((c) => {
            cit += "<li><strong>" + esc(c.type || c.kind) + "</strong> " + esc(c.id || c.record_id) +
              (c.detail ? " — " + esc(c.detail) : "") + "</li>";
          });
          cit += "</ul>";
        }
        $("answer-result").innerHTML = '<div class="box"><p>' + esc(res.answer) + "</p>" + cit +
          "<h3>Formula</h3><pre>" + esc(JSON.stringify(res.formula, null, 2)) + "</pre></div>";
        notify("Answered from Handy's own records.", false);
      } catch (err) { notify(err.message || String(err)); }
    });
  }

  async function init() {
    wire();
    const saved = localStorage.getItem(TOKEN_KEY);
    if (saved) {
      state.token = saved;
      try {
        await refreshMe();
        return;
      } catch (err) {
        signOut(false);
        return;
      }
    }
    showAuth();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
