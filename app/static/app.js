(function () {
  "use strict";

  const state = {
    token: sessionStorage.getItem("bmp_token") || null,
    user: JSON.parse(sessionStorage.getItem("bmp_user") || "null"),
    lang: localStorage.getItem("bmp_lang") || "en",
    owners: [], buildings: [], buildingDetails: {}, contractors: [], workOrders: [],
    parts: [], stores: [], invoices: [], reports: [], notifications: [], mappings: [],
    users: [], tenants: [], budgets: [], batches: [], stockPosition: null, currentCovers: null,
    currentContractorForCovers: null, currentWorkOrderDetail: null
  };

  class ApiErr extends Error {
    constructor(message, field, status, body) {
      super(message);
      this.field = field || null;
      this.status = status || 0;
      this.body = body || {};
    }
  }

  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const show = (v) => (v === null || v === undefined || v === "" ? "—" : String(v));
  const fmtMoney = (v, cur) => (v === null || v === undefined || v === "" ? "—" : `${Number(v).toFixed(2)} ${cur || ""}`.trim());
  const nowIdem = (prefix) => `${prefix || "act"}-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;

  const translations = {
    en: {},
    ar: {
      "Overview": "نظرة عامة", "Owners": "المالكون", "Buildings & assets": "المباني والأصول",
      "Contractors & covers": "المقاولون والتغطيات", "Work orders": "أوامر العمل", "Stock": "المخزون",
      "Imports & budgets": "الاستيراد والميزانيات", "Invoices": "الفواتير", "Reports": "التقارير",
      "Alerts": "التنبيهات", "Ask records": "اسأل السجلات", "Audit": "التدقيق", "People": "الأشخاص",
      "Account": "الحساب", "Sign out": "تسجيل الخروج", "Sign in": "تسجيل الدخول"
    }
  };

  function t(text) {
    return (translations[state.lang] && translations[state.lang][text]) || text;
  }

  function applyLanguage() {
    const rtl = state.lang === "ar";
    document.documentElement.lang = rtl ? "ar" : "en";
    document.documentElement.dir = rtl ? "rtl" : "ltr";
    $$("#tabs button").forEach((btn) => {
      const label = btn.dataset.label || btn.textContent;
      btn.dataset.label = label;
      btn.textContent = t(label);
    });
    const signout = $("#btn-signout");
    if (signout) signout.textContent = t("Sign out");
  }

  async function api(method, path, data, opts) {
    opts = opts || {};
    const headers = {};
    if (state.token) headers["Authorization"] = "Bearer " + state.token;
    let body;
    if (opts.form) {
      body = data;
    } else if (data !== undefined && data !== null) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(data);
    }
    let res;
    try {
      res = await fetch(path, { method, headers, body });
    } catch (err) {
      throw new ApiErr("the network could not reach the product", null, 0, {});
    }
    let json = {};
    try { json = await res.json(); } catch (e) { json = {}; }
    if (res.status === 401 && !opts.allow401) {
      clearSession();
      throw new ApiErr(json.message || json.detail || "sign in first", json.field, res.status, json);
    }
    if (!res.ok) {
      throw new ApiErr(json.message || json.detail || ("HTTP " + res.status), json.field || null, res.status, json);
    }
    return json;
  }

  function setFormMessage(form, message, ok) {
    const target = $("[data-error]", form) || $(".form-error", form);
    if (!target) return;
    target.textContent = message || "";
    target.classList.toggle("form-ok", !!ok);
    target.classList.toggle("form-error", !ok);
  }

  function clearSession() {
    state.token = null;
    state.user = null;
    state.owners = []; state.buildings = []; state.buildingDetails = {}; state.contractors = [];
    state.workOrders = []; state.parts = []; state.stores = []; state.invoices = []; state.reports = [];
    state.notifications = []; state.mappings = []; state.users = []; state.tenants = [];
    state.budgets = []; state.batches = []; state.stockPosition = null; state.currentCovers = null;
    state.currentContractorForCovers = null; state.currentWorkOrderDetail = null;
    sessionStorage.removeItem("bmp_token");
    sessionStorage.removeItem("bmp_user");
    ["owners-list","buildings-list","assets-list","contractors-list","covers-list","work-orders-list",
     "work-order-detail","invoice-detail","parts-list","stores-list","stock-position","invoices-list","reports-list",
     "notifications-list","audit-list","audit-verify-result","users-list","tenants-list","qa-answer","budget-position-result",
     "budget-vs-actual-result","running-out-list","mappings-list","cost-import-result","budget-import-result",
     "overview-summary","worker-run-result","covers-contractor-select"
    ].forEach((id) => { const el = document.getElementById(id); if (el) el.textContent = ""; });
    // Drop every picker populated from the last person's data (static field lists keep their options).
    const dynamicSelectors = ["[data-pick]", "[data-entity-pick]", "#batch-select", "#mapping-select",
      "#mapping-select-budget", "#covers-contractor-select", "#asset-select", "#audit-resource-select",
      "#bva-building-select", "#withdraw-cover-select", "#correct-cover-select", "#invoice-detail-select",
      "#work-order-detail-select"].join(",");
    $$(dynamicSelectors).forEach((sel) => {
      sel.textContent = "";
      sel.appendChild(el("option", { value: "", text: "" }));
    });
    state.buildingDetails = {};
    const who = $("#who-card"); if (who) who.textContent = "";
    $("#app-area").classList.add("hidden");
    $("#auth-area").classList.remove("hidden");
    $("#btn-signout").classList.add("hidden");
  }

  function persistSession() {
    if (state.token) sessionStorage.setItem("bmp_token", state.token);
    if (state.user) sessionStorage.setItem("bmp_user", JSON.stringify(state.user));
  }

  function el(tag, attrs, children) {
    const node = document.createElement(tag);
    if (attrs) {
      Object.entries(attrs).forEach(([k, v]) => {
        if (v === null || v === undefined) return;
        if (k === "text") node.textContent = String(v);
        else if (k === "className") node.className = v;
        else if (k === "dataset") Object.assign(node.dataset, v);
        else node.setAttribute(k, v);
      });
    }
    (children || []).forEach((child) => {
      if (child === null || child === undefined) return;
      node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
    });
    return node;
  }

  function renderTable(container, headers, rows, emptyText) {
    if (!container) return;
    container.textContent = "";
    const table = el("table");
    const thead = el("thead", null, [el("tr", null, headers.map((h) => el("th", { text: h })))]);
    const tbody = el("tbody");
    if (!rows || !rows.length) {
      tbody.appendChild(el("tr", null, [el("td", { colspan: String(headers.length), className: "muted", text: emptyText || "No records held." })]));
    } else {
      rows.forEach((row) => {
        const tr = el("tr");
        row.forEach((cell) => {
          if (cell instanceof Node) tr.appendChild(el("td", null, [cell]));
          else tr.appendChild(el("td", { text: show(cell) }));
        });
        tbody.appendChild(tr);
      });
    }
    table.appendChild(thead);
    table.appendChild(tbody);
    container.appendChild(table);
  }

  function badge(text, cls) {
    return el("span", { className: "badge " + (cls || ""), text: text });
  }

  function flagBadges(obj) {
    const wrap = el("div", { className: "file-flags" });
    if (obj.duplicate_sha256) wrap.appendChild(badge("duplicate SHA-256", "warn"));
    if (obj.out_of_date) wrap.appendChild(badge("out of date", "danger"));
    if (obj.used_before) wrap.appendChild(badge("used before", "warn"));
    return wrap;
  }

  function fillSelect(select, items, valueKey, labelFn, includeBlank, blankLabel) {
    if (!select) return;
    const previous = select.value;
    select.textContent = "";
    if (select.id && select.id.endsWith("-select") && select.id === "bva-building-select") {
      select.appendChild(el("option", { value: "", text: "All buildings" }));
    } else if (includeBlank) {
      select.appendChild(el("option", { value: "", text: blankLabel || "Select from the list" }));
    }
    items.forEach((item) => {
      select.appendChild(el("option", { value: item[valueKey], text: labelFn(item) }));
    });
    if (previous && Array.from(select.options).some((o) => o.value === previous)) select.value = previous;
  }

  function updateSelects() {
    const techs = state.users.filter((u) => u.role === "technician" && !u.blocked);
    $$('[data-pick="owners"]').forEach((s) => fillSelect(s, state.owners, "id", (o) => o.name, true));
    $$('[data-pick="buildings"]').forEach((s) => fillSelect(s, state.buildings, "id", (b) => `${b.code} — ${b.name}`, true));
    $$('[data-pick="contractors"]').forEach((s) => fillSelect(s, state.contractors, "id", (c) => c.name, true));
    $$('[data-pick="technicians"]').forEach((s) => fillSelect(s, techs, "id", (u) => `${u.name} (${u.email})`, true));
    $$('[data-pick="workOrders"]').forEach((s) => fillSelect(s, state.workOrders, "id", (w) => `${w.work_order_no} — ${w.title} (${w.status})`, true));
    $$('[data-pick="parts"]').forEach((s) => fillSelect(s, state.parts, "id", (p) => `${p.code} — ${p.name}`, true));
    $$('[data-pick="stores"]').forEach((s) => fillSelect(s, state.stores, "id", (s2) => `${s2.code} — ${s2.name}`, true));
    $$('[data-pick="invoices"]').forEach((s) => fillSelect(s, state.invoices, "id", (i) => `${i.invoice_no} — ${i.status} — ${fmtMoney(i.total, i.currency)}`, true));
    $$('[data-pick="budgets"]').forEach((s) => fillSelect(s, state.budgets, "id", (b) => `${b.source || b.filename || "budget"} — version ${b.version} — ${b.status}`, true));
    $$('[data-pick="users"]').forEach((s) => fillSelect(s, state.users, "id", (u) => `${u.name} — ${u.role} (${u.email})`, true));
    const bva = document.getElementById("bva-building-select");
    if (bva) {
      const prev = bva.value;
      bva.textContent = "";
      bva.appendChild(el("option", { value: "", text: "All buildings" }));
      state.buildings.forEach((b) => bva.appendChild(el("option", { value: b.code, text: `${b.code} — ${b.name}` })));
      if (prev && Array.from(bva.options).some((o) => o.value === prev)) bva.value = prev;
    }
    const mappingSelects = [document.getElementById("mapping-select"), document.getElementById("mapping-select-budget")];
    mappingSelects.forEach((sel) => {
      if (!sel) return;
      const prev = sel.value;
      sel.textContent = "";
      sel.appendChild(el("option", { value: "", text: "No saved mapping — use the columns below" }));
      state.mappings.forEach((m) => sel.appendChild(el("option", { value: m.mapping_id, text: `${m.name} (${m.source})` })));
      if (prev && Array.from(sel.options).some((o) => o.value === prev)) sel.value = prev;
    });
    const batchSel = document.getElementById("batch-select");
    if (batchSel) {
      const prev = batchSel.value;
      batchSel.textContent = "";
      batchSel.appendChild(el("option", { value: "", text: state.batches.length ? "Select an imported batch" : "No imported batch yet" }));
      state.batches.forEach((b) => batchSel.appendChild(el("option", { value: b.id, text: `${b.kind === "budget" ? "Budget" : "Cost"} import: ${b.filename || "workbook"} — ${b.accepted_rows} accepted${b.created_at ? " — " + b.created_at : ""}` })));
      if (prev && Array.from(batchSel.options).some((o) => o.value === prev)) batchSel.value = prev;
    }
    $$("[data-entity-pick]").forEach((sel) => {
      const kind = sel.dataset.entityPick;
      const prev = sel.value;
      sel.textContent = "";
      sel.appendChild(el("option", { value: "", text: "— or pick by name —" }));
      let items = [];
      if (kind === "buildings") items = state.buildings.map((b) => ({ id: b.id, label: `${b.code} — ${b.name}` }));
      else if (kind === "owners") items = state.owners.map((o) => ({ id: o.id, label: o.name }));
      else if (kind === "technicians") items = state.users.filter((u) => u.role === "technician").map((u) => ({ id: u.id, label: `${u.name} (${u.email})` }));
      else if (kind === "contractors") items = state.contractors.map((c) => ({ id: c.id, label: c.name }));
      items.forEach((it) => sel.appendChild(el("option", { value: it.id, text: it.label })));
      if (prev && Array.from(sel.options).some((o) => o.value === prev)) sel.value = prev;
    });
    const assetSel = document.getElementById("asset-select");
    if (assetSel) {
      const prev = assetSel.value;
      assetSel.textContent = "";
      const assets = [];
      Object.values(state.buildingDetails).forEach((d) => (d.assets || []).forEach((a) => assets.push({ id: a.id, label: `${a.name} (${a.kind}) at ${d.code}` })));
      if (!assets.length) assetSel.appendChild(el("option", { value: "", text: "No assets listed yet" }));
      assets.forEach((a) => assetSel.appendChild(el("option", { value: a.id, text: a.label })));
      if (prev && Array.from(assetSel.options).some((o) => o.value === prev)) assetSel.value = prev;
    }
    const auditSelect = document.getElementById("audit-resource-select");
    if (auditSelect) {
      const prev = auditSelect.value;
      auditSelect.textContent = "";
      auditSelect.appendChild(el("option", { value: "", text: "any" }));
      const items = [];
      state.workOrders.forEach((w) => items.push({ id: w.id, label: `Work order: ${w.work_order_no} — ${w.title}` }));
      state.buildings.forEach((b) => items.push({ id: b.id, label: `Building: ${b.code} — ${b.name}` }));
      state.owners.forEach((o) => items.push({ id: o.id, label: `Owner: ${o.name}` }));
      state.invoices.forEach((i) => items.push({ id: i.id, label: `Invoice: ${i.invoice_no}` }));
      state.contractors.forEach((c) => items.push({ id: c.id, label: `Contractor: ${c.name}` }));
      items.forEach((it) => auditSelect.appendChild(el("option", { value: it.id, text: it.label })));
      if (prev && Array.from(auditSelect.options).some((o) => o.value === prev)) auditSelect.value = prev;
    }
  }

  function renderOwners() {
    const rows = state.owners.map((o) => [o.name, o.contact_email, o.phone, o.trn, o.billing_address, o.active === false ? "closed" : "active"]);
    renderTable(document.getElementById("owners-list"), ["Name", "Contact e-mail", "Phone", "TRN", "Billing address", "State"], rows, "No owner companies visible.");
  }

  function renderBuildings() {
    const names = {};
    state.owners.forEach((o) => { names[o.id] = o.name; });
    const rows = state.buildings.map((b) => [`${b.code}`, b.name, names[b.owner_id] || b.owner_name, b.address, b.units, b.floors, b.active === false ? "closed" : "active"]);
    renderTable(document.getElementById("buildings-list"), ["Code", "Name", "Owner", "Address", "Units", "Floors", "State"], rows, "No buildings visible.");
    const assetRows = [];
    Object.values(state.buildingDetails).forEach((detail) => {
      (detail.assets || []).forEach((a) => assetRows.push([a.name, a.kind, a.serial, a.installed_on, detail.code + " — " + detail.name]));
    });
    renderTable(document.getElementById("assets-list"), ["Asset", "Kind", "Serial", "Installed on", "Building"], assetRows, "No assets held at these buildings.");
  }

  function renderContractors() {
    const rows = state.contractors.map((c) => [c.name, c.contact_email, c.phone, c.trade_licence_no, c.active === false ? "closed" : "active"]);
    renderTable(document.getElementById("contractors-list"), ["Name", "Contact e-mail", "Phone", "Trade licence", "State"], rows, "No contractors visible.");
  }

  function renderWorkOrders() {
    const bNames = {};
    state.buildings.forEach((b) => { bNames[b.id] = `${b.code} — ${b.name}`; });
    const uNames = {};
    state.users.forEach((u) => { uNames[u.id] = u.name; });
    const cNames = {};
    state.contractors.forEach((c) => { cNames[c.id] = c.name; });
    const rows = state.workOrders.map((w) => [
      w.work_order_no, w.title, bNames[w.building_id] || "—", w.status, w.priority,
      w.reported_on, uNames[w.assigned_user_id] || cNames[w.assigned_contractor_id] || "—"
    ]);
    renderTable(document.getElementById("work-orders-list"), ["Number", "Title", "Building", "Status", "Priority", "Reported", "Assigned to"], rows, "No work orders visible.");
  }

  function renderPartsStores() {
    renderTable(document.getElementById("parts-list"), ["Code", "Name", "Unit", "State"],
      state.parts.map((p) => [p.code, p.name, p.unit, p.active === false ? "closed" : "active"]), "No spare parts held.");
    renderTable(document.getElementById("stores-list"), ["Code", "Name", "State"],
      state.stores.map((s) => [s.code, s.name, s.active === false ? "closed" : "active"]), "No stores held.");
  }

  function renderStockPosition() {
    const pos = state.stockPosition;
    const target = document.getElementById("stock-position");
    if (!target || !pos) return;
    target.textContent = "";
    const blocks = [
      ["All stock rows", pos.rows], ["Low stock (at or below reorder point or safety stock)", pos.low_stock],
      ["Below zero", pos.below_zero], ["Count differences beyond threshold", pos.count_differences],
      ["No movement", pos.no_movement]
    ];
    blocks.forEach(([title, rows]) => {
      const card = el("div", { className: "card" }, [el("h3", { text: title })]);
      const table = el("div", { className: "table-wrap" });
      const mapped = (rows || []).map((r) => [
        r.part_code, r.part_name, r.store_name, r.on_hand, r.reorder_point, r.safety_stock,
        r.current_count, r.count_difference, r.last_movement_at, r.usable ? "usable" : "unusable"
      ]);
      renderTable(table, ["Part code", "Part", "Store", "On hand", "Reorder", "Safety", "Counted", "Difference", "Last movement", "Row"], mapped, "None.");
      card.appendChild(table);
      target.appendChild(card);
    });
  }

  function renderInvoices() {
    const rows = state.invoices.map((i) => {
      const pdf = i.latest_pdf_file_id ? el("button", { type: "button", className: "secondary", text: "Open latest PDF" }) : el("span", { text: "—" });
      if (i.latest_pdf_file_id) pdf.addEventListener("click", () => openFile(i.latest_pdf_file_id, document.getElementById("invoice-file-holder")));
      return [i.invoice_no, i.status, i.period_start, i.period_end, fmtMoney(i.subtotal, i.currency), fmtMoney(i.vat, i.currency), fmtMoney(i.total, i.currency), i.document_version, pdf];
    });
    const holder = document.getElementById("invoices-list");
    renderTable(holder, ["Invoice", "Status", "From", "To", "Subtotal", "VAT (held apart)", "Total", "Doc version", "Document"], rows, "No invoices visible.");
    if (!document.getElementById("invoice-file-holder") && holder) {
      holder.appendChild(el("div", { id: "invoice-file-holder", className: "stack" }));
    }
  }

  function renderReports() {
    const rows = state.reports.map((r) => {
      const wrap = el("div", { className: "row" });
      if (r.pdf_file_id) {
        const b = el("button", { type: "button", className: "secondary", text: "Open PDF" });
        b.addEventListener("click", () => openFile(r.pdf_file_id, document.getElementById("report-file-holder")));
        wrap.appendChild(b);
      }
      if (r.xlsx_file_id) {
        const b = el("button", { type: "button", className: "secondary", text: "Open Excel" });
        b.addEventListener("click", () => openFile(r.xlsx_file_id, document.getElementById("report-file-holder")));
        wrap.appendChild(b);
      }
      if (!wrap.children.length) wrap.appendChild(el("span", { text: "—" }));
      return [r.owner_id, r.period, r.status, r.email_status, wrap];
    });
    const holder = document.getElementById("reports-list");
    renderTable(holder, ["Owner", "Period", "Status", "E-mail", "Files"], rows, "No reports visible.");
    if (!document.getElementById("report-file-holder") && holder) {
      holder.appendChild(el("div", { id: "report-file-holder", className: "stack" }));
    }
  }

  function renderNotifications() {
    const rows = state.notifications.map((n) => [n.kind, n.subject, n.recipient_email, n.status, n.sent ? "sent" : "not sent", n.error || "—", n.created_at]);
    renderTable(document.getElementById("notifications-list"), ["Kind", "Subject", "Recipient (held)", "Status", "Sent", "Why / error", "Created"], rows, "No notices visible.");
  }

  function renderMappings() {
    renderTable(document.getElementById("mappings-list"), ["Name", "Source", "Columns"],
      state.mappings.map((m) => [m.name, m.source, JSON.stringify(m.columns)]), "No import mappings saved.");
  }

  function renderUsers() {
    const owners = {}; state.owners.forEach((o) => { owners[o.id] = o.name; });
    const contractors = {}; state.contractors.forEach((c) => { contractors[c.id] = c.name; });
    renderTable(document.getElementById("users-list"), ["Name", "E-mail", "Role", "Bound to", "State"],
      state.users.map((u) => [u.name, u.email, u.role, u.owner_id ? (owners[u.owner_id] || u.owner_id) : (u.contractor_id ? (contractors[u.contractor_id] || u.contractor_id) : "—"), u.blocked ? "closed" : "active"]),
      "No people visible.");
  }

  function renderTenants() {
    const holder = document.getElementById("tenants-list");
    if (!holder) return;
    renderTable(holder, ["Tenant", "Created at"], state.tenants.map((t) => [t.name, t.created_at]), "No tenants visible.");
  }

  function renderOverview() {
    const target = document.getElementById("overview-summary");
    if (!target) return;
    target.textContent = "";
    const cards = [
      ["Owners", state.owners.length], ["Buildings", state.buildings.length],
      ["Contractors", state.contractors.length], ["Work orders", state.workOrders.length],
      ["Invoices", state.invoices.length], ["Reports", state.reports.length],
      ["Notices", state.notifications.length],
      ["Low stock rows", state.stockPosition ? state.stockPosition.low_stock.length : null]
    ];
    cards.forEach(([label, count]) => {
      target.appendChild(el("div", { className: "card" }, [el("div", { className: "muted", text: label }), el("h2", { text: show(count) })]));
    });
  }

  async function refreshAll() {
    if (!state.token || !state.user) return;
    const role = state.user.role;
    const tasks = [
      api("GET", "/owners").then((d) => { state.owners = d.owners || []; }).catch(() => {}),
      api("GET", "/buildings").then((d) => { state.buildings = d.buildings || []; }).catch(() => {}),
      api("GET", "/contractors").then((d) => { state.contractors = d.contractors || []; }).catch(() => {}),
      api("GET", "/work-orders").then((d) => { state.workOrders = d.work_orders || []; }).catch(() => {}),
      api("GET", "/parts").then((d) => { state.parts = d.parts || []; }).catch(() => {}),
      api("GET", "/stores").then((d) => { state.stores = d.stores || []; }).catch(() => {}),
      api("GET", "/invoices").then((d) => { state.invoices = d.invoices || []; }).catch(() => {}),
      api("GET", "/reports").then((d) => { state.reports = d.reports || []; }).catch(() => {}),
      api("GET", "/notifications").then((d) => { state.notifications = d.notifications || []; }).catch(() => {}),
      api("GET", "/imports/mappings").then((d) => { state.mappings = d.mappings || []; }).catch(() => {}),
      api("GET", "/users").then((d) => { state.users = d.users || []; }).catch(() => {}),
      api("GET", "/tenants").then((d) => { state.tenants = d.tenants || []; }).catch(() => {}),
      api("GET", "/budgets").then((d) => { state.budgets = d.budgets || []; }).catch(() => {}),
      api("GET", "/imports/batches").then((d) => { state.batches = d.batches || []; }).catch(() => {}),
      api("GET", "/stock/position").then((d) => { state.stockPosition = d; }).catch(() => {})
    ];
    await Promise.all(tasks);
    const details = {};
    await Promise.all(state.buildings.slice(0, 80).map(async (b) => {
      try { details[b.id] = await api("GET", "/buildings/" + b.id); } catch (e) { /* out of scope */ }
    }));
    state.buildingDetails = details;
    renderOwners(); renderBuildings(); renderContractors(); renderWorkOrders(); renderPartsStores();
    renderStockPosition(); renderInvoices(); renderReports(); renderNotifications();
    renderMappings(); renderUsers(); renderTenants(); renderOverview(); updateSelects();
  }

  function applyRoleVisibility() {
    if (!state.user) return;
    const role = state.user.role;
    $$("[data-roles]").forEach((node) => {
      const allowed = (node.dataset.roles || "").split(",").map((s) => s.trim());
      node.classList.toggle("hidden", !allowed.includes(role));
    });
    const panelRoles = {
      office_manager: ["overview","owners","buildings","contractors","work-orders","stock","imports","invoices","reports","alerts","qa","audit","users","account"],
      reporting_manager: ["overview","owners","buildings","contractors","work-orders","stock","imports","invoices","reports","alerts","qa","audit","users","account"],
      owner: ["overview","owners","buildings","work-orders","invoices","reports","alerts","audit","account"],
      contractor: ["overview","contractors","work-orders","stock","imports","alerts","account"],
      technician: ["overview","work-orders","account"]
    };
    const allowedTabs = panelRoles[role] || ["overview","account"];
    $$("#tabs button").forEach((btn) => {
      const ok = allowedTabs.includes(btn.dataset.tab);
      btn.classList.toggle("hidden", !ok);
    });
    $$("[data-panel]").forEach((panel) => {
      if (!allowedTabs.includes(panel.dataset.panel)) panel.classList.remove("active");
    });
    const firstAllowed = allowedTabs[0];
    activateTab(firstAllowed);
  }

  function activateTab(name) {
    $$("#tabs button").forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === name));
    $$("[data-panel]").forEach((panel) => panel.classList.toggle("active", panel.dataset.panel === name));
  }

  function enterApp() {
    $("#auth-area").classList.add("hidden");
    $("#app-area").classList.remove("hidden");
    $("#btn-signout").classList.remove("hidden");
    const who = $("#who-card");
    who.textContent = "";
    who.appendChild(el("div", { className: "row" }, [
      el("strong", { text: state.user.name || state.user.email }),
      badge(state.user.role),
      el("span", { className: "muted", text: `tenant ${state.user.tenant_id}` })
    ]));
    applyRoleVisibility();
    refreshAll();
  }

  async function openFile(fileId, holder) {
    if (!holder) holder = document.getElementById("work-order-detail");
    if (!holder) return;
    try {
      const data = await api("GET", "/files/" + fileId);
      const bin = atob(data.content_base64);
      const bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      const blob = new Blob([bytes], { type: data.content_type || "application/octet-stream" });
      const url = URL.createObjectURL(blob);
      const link = el("a", { href: url, target: "_blank", rel: "noopener", download: data.filename, text: "Open original file as uploaded" });
      const card = el("div", { className: "record" }, [
        el("strong", { text: data.filename }),
        el("div", { className: "muted", text: `Size ${data.size} bytes · SHA-256 ${data.sha256}` }),
        flagBadges(data),
        el("div", { className: "row" }, [link])
      ]);
      const existing = holder.querySelector(`[data-file-id="${fileId}"]`);
      if (existing) existing.remove();
      card.dataset.fileId = fileId;
      holder.appendChild(card);
    } catch (err) {
      holder.appendChild(el("div", { className: "form-error", text: err.message }));
    }
  }

  function renderCovers(data) {
    const openTarget = document.getElementById("covers-list");
    if (!openTarget) return;
    const oldFileHolder = document.getElementById("cover-file-holder");
    openTarget.textContent = "";
    openTarget.appendChild(el("h3", { text: "Required covers and their state on the users' day" }));
    const reqTable = el("div", { className: "table-wrap" });
    renderTable(reqTable, ["Required cover", "Minimum sum", "Currency", "Insured name", "State", "Cover used", "Why"],
      (data.required_covers || []).map((r) => [r.kind, r.min_sum, r.currency, r.insured_name, r.status, r.cover_id || "—", r.message]), "No required covers set for this contractor.");
    openTarget.appendChild(reqTable);
    openTarget.appendChild(el("h3", { text: "Registered covers (original scans and decision flags)" }));
    const covers = data.covers || [];
    const table = el("div", { className: "table-wrap" });
    const rows = covers.map((c) => {
      const openBtn = c.file_id ? el("button", { type: "button", className: "secondary", text: "Open original scan" }) : el("span", { text: "—" });
      if (c.file_id) openBtn.addEventListener("click", () => openFile(c.file_id, openTarget));
      const flags = el("div", { className: "file-flags" }, [
        c.duplicate_sha256 ? badge("duplicate SHA-256", "warn") : null,
        c.out_of_date ? badge("out of date", "danger") : null,
        c.used_before ? badge("used before", "warn") : null
      ].filter(Boolean));
      return [c.id, c.kind, c.issuer, c.number, c.insured, fmtMoney(c.sum, c.currency), c.valid_from, c.valid_to, c.status, flags, openBtn];
    });
    renderTable(table, ["Cover", "Kind", "Issuer", "Number", "Insured", "Sum", "From", "To", "State now", "Flags", "Scan"], rows, "No covers registered for this contractor.");
    openTarget.appendChild(table);
    const holder = el("div", { id: "cover-file-holder", className: "stack" });
    openTarget.appendChild(holder);
    // Populate cover pickers for withdraw/correct forms.
    const selects = [document.getElementById("withdraw-cover-select"), document.getElementById("correct-cover-select")];
    selects.forEach((sel) => {
      if (!sel) return;
      sel.textContent = "";
      covers.forEach((c) => sel.appendChild(el("option", { value: c.id, text: `${c.kind} ${c.number} — ${c.status}` })));
    });
  }

  async function loadCovers(contractorId) {
    if (!contractorId) return;
    try {
      const data = await api("GET", `/contractors/${contractorId}/covers`);
      state.currentCovers = data;
      state.currentContractorForCovers = contractorId;
      renderCovers(data);
    } catch (err) {
      const target = document.getElementById("covers-list");
      if (target) target.textContent = err.message;
    }
  }

  function jsonFromForm(form) {
    const fd = new FormData(form);
    const obj = {};
    fd.forEach((value, key) => { obj[key] = value; });
    return obj;
  }

  function formDataWithIdem(form, needsIdem) {
    const fd = new FormData(form);
    if (needsIdem && !fd.get("idempotency_key")) fd.append("idempotency_key", nowIdem("ui"));
    // Let the server ignore empty optional fields where the schema allows, but omit empty file inputs.
    Array.from(fd.entries()).forEach(([k, v]) => {
      if (v instanceof File && (!v.name || v.size === 0)) fd.delete(k);
    });
    return fd;
  }

  const IDEM_ACTIONS = new Set([
    "create-owner","create-building","create-asset","create-contractor","create-cover","create-required-cover",
    "create-work-order","create-part","create-store","set-stock-level","issue-stock","return-stock","adjust-stock",
    "create-mapping","import-costs","import-budgets","create-commitment","create-invoice","create-report",
    "send-notification","create-admin-user","create-owner-user","create-contractor-user"
  ]);

  function isMultipartForm(form) {
    return (form.enctype || "").toLowerCase() === "multipart/form-data" || !!form.querySelector('input[type="file"]');
  }

  async function includeIdem(prefix) { return nowIdem(prefix || "ui"); }

  const handlers = {
    async "create-owner"(form) {
      const data = jsonFromForm(form); data.idempotency_key = await includeIdem("owner");
      await api("POST", "/owners", data); form.reset(); await refreshAll();
    },
    async "update-owner"(form) {
      const data = jsonFromForm(form); const id = data.owner_id; delete data.owner_id;
      await api("PATCH", "/owners/" + id, data); await refreshAll();
    },
    async "close-owner"(form) {
      const id = form.elements.owner_id.value;
      await api("DELETE", "/owners/" + id); await refreshAll();
    },
    async "correct-owner"(form) {
      const data = jsonFromForm(form); const id = data.owner_id; delete data.owner_id;
      await api("POST", `/owners/${id}/corrections`, data); await refreshAll();
    },
    async "create-building"(form) {
      const data = jsonFromForm(form); data.idempotency_key = await includeIdem("bldg");
      await api("POST", "/buildings", data); form.reset(); await refreshAll();
    },
    async "update-building"(form) {
      const data = jsonFromForm(form); const id = data.building_id; delete data.building_id;
      await api("PATCH", "/buildings/" + id, data); await refreshAll();
    },
    async "close-building"(form) {
      const id = form.elements.building_id.value;
      await api("DELETE", "/buildings/" + id); await refreshAll();
    },
    async "correct-building"(form) {
      const data = jsonFromForm(form); const id = data.building_id; delete data.building_id;
      await api("POST", `/buildings/${id}/corrections`, data); await refreshAll();
    },
    async "create-asset"(form) {
      const data = jsonFromForm(form); data.idempotency_key = await includeIdem("asset");
      await api("POST", "/assets", data); form.reset(); await refreshAll();
    },
    async "create-contractor"(form) {
      const data = jsonFromForm(form); data.idempotency_key = await includeIdem("contractor");
      await api("POST", "/contractors", data); form.reset(); await refreshAll();
    },
    async "create-cover"(form) {
      const fd = formDataWithIdem(form, true);
      const contractorId = fd.get("contractor_id"); fd.delete("contractor_id");
      await api("POST", `/contractors/${contractorId}/covers`, fd, { form: true });
      form.reset(); await refreshAll(); await loadCovers(contractorId);
    },
    async "create-required-cover"(form) {
      const data = jsonFromForm(form); const contractorId = data.contractor_id; delete data.contractor_id;
      data.idempotency_key = await includeIdem("reqcover");
      await api("POST", `/contractors/${contractorId}/required-covers`, data); form.reset(); await loadCovers(contractorId);
    },
    async "withdraw-cover"(form) {
      const data = jsonFromForm(form); const cid = data.contractor_id, cover = data.cover_id;
      delete data.contractor_id; delete data.cover_id;
      await api("POST", `/contractors/${cid}/covers/${cover}/withdraw`, data);
      await refreshAll(); await loadCovers(cid);
    },
    async "correct-cover"(form) {
      const fd = formDataWithIdem(form, false);
      const cid = fd.get("contractor_id"), cover = fd.get("cover_id");
      fd.delete("contractor_id"); fd.delete("cover_id");
      if (fd.get("field_name") === "file" && (!fd.get("new_value") || !String(fd.get("new_value")).trim())) {
        const f = fd.get("file"); if (f && f.name) fd.set("new_value", f.name);
      }
      await api("POST", `/contractors/${cid}/covers/${cover}/corrections`, fd, { form: true });
      form.reset(); await refreshAll(); await loadCovers(cid);
    },
    async "running-out"(form) {
      const data = jsonFromForm(form);
      const res = await api("GET", `/contractors/running-out?within_days=${encodeURIComponent(data.within_days)}`);
      renderTable(document.getElementById("running-out-list"), ["Contractor", "Kind", "Number", "Valid to", "Days left", "State"],
        (res.covers || []).map((c) => [c.contractor_name, c.kind, c.number, c.valid_to, c.days_left, c.status]), "No covers running out in that window.");
    },
    async "create-work-order"(form) {
      const data = jsonFromForm(form); data.idempotency_key = await includeIdem("wo");
      await api("POST", "/work-orders", data); form.reset(); await refreshAll();
    },
    async "assign-tech"(form) {
      const data = jsonFromForm(form); const id = data.work_order_id; delete data.work_order_id;
      await api("POST", `/work-orders/${id}/assign-technician`, data); await refreshAll();
    },
    async "assign-contractor"(form) {
      const data = jsonFromForm(form); const id = data.work_order_id; delete data.work_order_id;
      await api("POST", `/work-orders/${id}/assign-contractor`, data); await refreshAll();
    },
    async "upload-photo"(form) {
      const fd = formDataWithIdem(form, false);
      const id = fd.get("work_order_id"); fd.delete("work_order_id");
      await api("POST", `/work-orders/${id}/photos`, fd, { form: true }); form.reset(); await refreshAll();
    },
    async "complete-work-order"(form) {
      const fd = formDataWithIdem(form, false);
      const id = fd.get("work_order_id"); fd.delete("work_order_id");
      await api("POST", `/work-orders/${id}/complete`, fd, { form: true }); form.reset(); await refreshAll();
    },
    async "transition-work-order"(form) {
      const data = jsonFromForm(form); const id = data.work_order_id; delete data.work_order_id;
      await api("POST", `/work-orders/${id}/transition`, data); await refreshAll();
    },
    async "correct-work-order"(form) {
      const data = jsonFromForm(form); const id = data.work_order_id; delete data.work_order_id;
      await api("POST", `/work-orders/${id}/corrections`, data); await refreshAll();
    },
    async "create-part"(form) {
      const data = jsonFromForm(form); data.idempotency_key = await includeIdem("part");
      await api("POST", "/parts", data); form.reset(); await refreshAll();
    },
    async "create-store"(form) {
      const data = jsonFromForm(form); data.idempotency_key = await includeIdem("store");
      await api("POST", "/stores", data); form.reset(); await refreshAll();
    },
    async "set-stock-level"(form) {
      const data = jsonFromForm(form); data.idempotency_key = await includeIdem("slevel");
      await api("POST", "/stock/levels", data); await refreshAll();
    },
    async "issue-stock"(form) {
      const data = jsonFromForm(form); data.idempotency_key = await includeIdem("issue");
      await api("POST", "/stock/issues", data); await refreshAll();
    },
    async "return-stock"(form) {
      const data = jsonFromForm(form); data.idempotency_key = await includeIdem("return");
      await api("POST", "/stock/returns", data); await refreshAll();
    },
    async "adjust-stock"(form) {
      const data = jsonFromForm(form); data.idempotency_key = await includeIdem("adjust");
      await api("POST", "/stock/adjustments", data); await refreshAll();
    },
    async "update-contractor"(form) {
      const data = jsonFromForm(form); const id = data.contractor_id; delete data.contractor_id;
      await api("PATCH", "/contractors/" + id, data); await refreshAll();
    },
    async "close-contractor"(form) {
      const id = form.elements.contractor_id.value;
      await api("DELETE", "/contractors/" + id); await refreshAll();
    },
    async "update-asset"(form) {
      const data = jsonFromForm(form); const id = data.asset_id; delete data.asset_id;
      await api("PATCH", "/assets/" + id, data); await refreshAll();
    },
    async "close-asset"(form) {
      const id = form.elements.asset_id.value;
      await api("DELETE", "/assets/" + id); await refreshAll();
    },
    async "update-part"(form) {
      const data = jsonFromForm(form); const id = data.part_id; delete data.part_id;
      await api("PATCH", "/parts/" + id, data); await refreshAll();
    },
    async "close-part"(form) {
      const id = form.elements.part_id.value;
      await api("DELETE", "/parts/" + id); await refreshAll();
    },
    async "update-store"(form) {
      const data = jsonFromForm(form); const id = data.store_id; delete data.store_id;
      await api("PATCH", "/stores/" + id, data); await refreshAll();
    },
    async "close-store"(form) {
      const id = form.elements.store_id.value;
      await api("DELETE", "/stores/" + id); await refreshAll();
    },
    async "create-tenant"(form) {
      const data = jsonFromForm(form); data.idempotency_key = await includeIdem("tenant");
      await api("POST", "/tenants", data); form.reset(); await refreshAll();
    },
    async "create-mapping"(form) {
      const data = jsonFromForm(form); data.idempotency_key = await includeIdem("map");
      await api("POST", "/imports/mappings", data); form.reset(); await refreshAll();
    },
    async "import-costs"(form) {
      const fd = formDataWithIdem(form, true);
      if (fd.get("mapping_id") === "") fd.delete("mapping_id");
      const res = await api("POST", "/imports/costs", fd, { form: true });
      renderImportResult("cost-import-result", res);
      await refreshAll();
    },
    async "import-budgets"(form) {
      const fd = formDataWithIdem(form, true);
      if (fd.get("mapping_id") === "") fd.delete("mapping_id");
      const res = await api("POST", "/imports/budgets", fd, { form: true });
      renderImportResult("budget-import-result", res);
      await refreshAll();
    },
    async "correct-import"(form) {
      const data = jsonFromForm(form);
      await api("POST", "/imports/corrections", data); await refreshAll();
    },
    async "lock-budget"(form) {
      const data = jsonFromForm(form); const id = data.budget_id; delete data.budget_id;
      await api("POST", `/budgets/${id}/lock`, { note: data.note }); await refreshAll();
    },
    async "new-budget-version"(form) {
      const data = jsonFromForm(form); const id = data.budget_id;
      await api("POST", `/budgets/${id}/new-version`, { note: data.note });
      await refreshAll();
    },
    async "create-commitment"(form) {
      const data = jsonFromForm(form); data.idempotency_key = await includeIdem("commit");
      await api("POST", "/budgets/commitments", data); form.reset(); await refreshAll();
    },
    async "budget-position"(form) {
      const data = jsonFromForm(form);
      const res = await api("GET", `/budgets/${encodeURIComponent(data.budget_id)}/position?period=${encodeURIComponent(data.period)}`);
      renderBudgetPosition(res);
    },
    async "budget-vs-actual"(form) {
      const data = jsonFromForm(form);
      const params = new URLSearchParams(); params.set("period", data.period);
      if (data.building_code) params.set("building_code", data.building_code);
      const res = await api("GET", "/budget-vs-actual?" + params.toString());
      renderBudgetVsActual(res);
    },
    async "budget-alert-check"(form) {
      const data = jsonFromForm(form);
      await api("POST", "/budget-alerts/check", data); await refreshAll();
    },
    async "create-invoice"(form) {
      const data = jsonFromForm(form); data.idempotency_key = await includeIdem("inv");
      await api("POST", "/invoices", data); form.reset(); await refreshAll();
    },
    async "issue-invoice"(form) {
      const data = jsonFromForm(form);
      await api("POST", `/invoices/${data.invoice_id}/issue`); await refreshAll();
    },
    async "cancel-invoice"(form) {
      const data = jsonFromForm(form); const id = data.invoice_id;
      await api("POST", `/invoices/${id}/cancel`, { reason: data.reason }); await refreshAll();
    },
    async "correct-invoice"(form) {
      const data = jsonFromForm(form); const id = data.invoice_id; delete data.invoice_id;
      await api("POST", `/invoices/${id}/corrections`, data); await refreshAll();
    },
    async "create-report"(form) {
      const data = jsonFromForm(form); data.idempotency_key = await includeIdem("report");
      await api("POST", "/reports", data); await refreshAll();
    },
    async "send-notification"(form) {
      const data = jsonFromForm(form); data.idempotency_key = await includeIdem("notif");
      await api("POST", "/notifications", data); form.reset(); await refreshAll();
    },
    async "run-alerts"(form) {
      const data = jsonFromForm(form);
      await api("POST", "/alerts/run", data); await refreshAll();
    },
    async "ask-qa"(form) {
      const data = jsonFromForm(form);
      const res = await api("POST", "/qa/ask", data);
      const box = document.getElementById("qa-answer");
      box.textContent = "";
      box.classList.remove("hidden");
      box.appendChild(el("h3", { text: "Answer" }));
      box.appendChild(el("p", { text: res.answer }));
      box.appendChild(el("div", { className: "muted", text: `Model: ${res.model} · searched by: ${(res.searched_by || []).join(", ")}` }));
      const list = el("div", { className: "stack" });
      (res.sources || []).forEach((s) => {
        list.appendChild(el("div", { className: "record" }, [el("strong", { text: `${s.resource_type}: ${s.label}` }), el("div", { className: "muted", text: `id ${s.resource_id}${s.period ? " · period " + s.period : ""}` })]));
      });
      if (!(res.sources || []).length) list.appendChild(el("div", { className: "muted", text: "No source in the records (not in the records)." }));
      box.appendChild(list);
    },
    async "read-audit"(form) {
      const data = jsonFromForm(form);
      const params = new URLSearchParams();
      Object.entries(data).forEach(([k, v]) => { if (v !== "" && v !== null && v !== undefined) params.set(k, v); });
      const res = await api("GET", "/audit?" + params.toString());
      const target = document.getElementById("audit-list");
      target.textContent = "";
      target.appendChild(el("div", { className: "row" }, [
        badge(res.verified ? "chain verified" : "chain violations", res.verified ? "ok" : "danger"),
        el("span", { className: "muted", text: `${res.count} event(s)` })
      ]));
      (res.events || []).forEach((ev) => {
        const details = ev.details ? JSON.stringify(ev.details) : "—";
        target.appendChild(el("div", { className: "record" }, [
          el("strong", { text: `${ev.action} · ${ev.resource_type || "—"} ${ev.resource_id || ""}` }),
          el("div", { className: "muted", text: `by ${ev.principal_id} at ${ev.happened_at} (users' time zone)` }),
          el("div", { className: "muted", text: `entry #${ev.number} · hash ${ev.hash}` }),
          el("pre", { text: details })
        ]));
      });
    },
    async "change-password"(form) {
      const data = jsonFromForm(form);
      await api("POST", "/auth/change-password", data); form.reset();
    },
    async "create-admin-user"(form) {
      const data = jsonFromForm(form); data.idempotency_key = await includeIdem("user");
      await api("POST", "/admin/users", data); form.reset(); await refreshAll();
    },
    async "create-owner-user"(form) {
      const data = jsonFromForm(form); const id = data.owner_id; delete data.owner_id;
      data.idempotency_key = await includeIdem("ouser");
      await api("POST", `/owners/${id}/users`, data); form.reset(); await refreshAll();
    },
    async "create-contractor-user"(form) {
      const data = jsonFromForm(form); const id = data.contractor_id; delete data.contractor_id;
      data.idempotency_key = await includeIdem("cuser");
      await api("POST", `/contractors/${id}/users`, data); form.reset(); await refreshAll();
    },
    async "close-user"(form) {
      const data = jsonFromForm(form);
      await api("POST", `/users/${data.user_id}/close`); await refreshAll();
    }
  };

  function renderImportResult(targetId, res) {
    const target = document.getElementById(targetId);
    if (!target) return;
    target.textContent = "";
    target.appendChild(el("div", { className: "record" }, [
      el("strong", { text: res.message || "Imported" }),
      el("div", { text: `Accepted rows: ${show(res.accepted_rows)} · duplicate file: ${res.duplicate_file ? "yes" : "no"}` })
    ]));
    if (res.refused_rows && res.refused_rows.length) {
      const wrap = el("div", { className: "table-wrap" });
      renderTable(wrap, ["Row", "Reason"], res.refused_rows.map((r) => [r.row_number, r.reason || (r.reasons || []).join("; ")]), "No refused rows.");
      target.appendChild(wrap);
    }
    if (res.rows_left_out && res.rows_left_out.length) {
      const wrap = el("div", { className: "table-wrap" });
      renderTable(wrap, ["Row left out", "Reason"], res.rows_left_out.map((r) => [r.row_number, r.reason]), "No rows left out.");
      target.appendChild(wrap);
    }
  }

  function renderBudgetPosition(res) {
    const target = document.getElementById("budget-position-result");
    target.textContent = "";
    const summary = el("div", { className: "card" }, [
      el("strong", { text: `Budget ${res.budget_id} · period ${res.period}` }),
      el("div", { className: "grid" }, [
        el("div", {}, [el("div", { className: "muted", text: "Budget" }), el("strong", { text: fmtMoney(res.budget_total) })]),
        el("div", {}, [el("div", { className: "muted", text: "Committed" }), el("strong", { text: fmtMoney(res.committed_total) })]),
        el("div", {}, [el("div", { className: "muted", text: "Actual" }), el("strong", { text: fmtMoney(res.actual_total) })]),
        el("div", {}, [el("div", { className: "muted", text: "Remaining" }), el("strong", { text: fmtMoney(res.remaining_total) })])
      ])
    ]);
    target.appendChild(summary);
    const table = el("div", { className: "table-wrap" });
    renderTable(table, ["Building", "Cost code", "Currency", "Budget", "Committed", "Actual", "Remaining"],
      (res.lines || []).map((l) => [l.building_code, l.cost_code, l.currency, fmtMoney(l.budget), fmtMoney(l.committed), fmtMoney(l.actual), fmtMoney(l.remaining)]), "No budget lines for this period.");
    target.appendChild(table);
    target.appendChild(el("h3", { text: "Unallocated spend" }));
    const unalloc = el("div", { className: "table-wrap" });
    renderTable(unalloc, ["Source", "Building", "Cost code", "Currency", "Amount"],
      (res.unallocated || []).map((u) => [u.source, u.building_code, u.cost_code, u.currency, fmtMoney(u.amount)]), "None.");
    target.appendChild(unalloc);
  }

  function renderBudgetVsActual(res) {
    const target = document.getElementById("budget-vs-actual-result");
    target.textContent = "";
    target.appendChild(el("div", { className: "card" }, [
      el("strong", { text: `Period ${res.period} · building ${res.building_code || "all"}` }),
      el("div", { className: "grid" }, [
        el("div", {}, [el("div", { className: "muted", text: "Budget" }), el("strong", { text: fmtMoney(res.budget_total) })]),
        el("div", {}, [el("div", { className: "muted", text: "Committed" }), el("strong", { text: fmtMoney(res.committed_total) })]),
        el("div", {}, [el("div", { className: "muted", text: "Actual" }), el("strong", { text: fmtMoney(res.actual_total) })]),
        el("div", {}, [el("div", { className: "muted", text: "Variance" }), el("strong", { text: fmtMoney(res.variance) })]),
        el("div", {}, [el("div", { className: "muted", text: "Over budget" }), el("strong", { text: res.over_budget ? "YES" : "NO" })])
      ])
    ]));
    const table = el("div", { className: "table-wrap" });
    renderTable(table, ["Building", "Cost code", "Currency", "Budget", "Committed", "Actual", "Variance", "Variance %", "Over budget"],
      (res.lines || []).map((l) => [l.building_code, l.cost_code, l.currency, fmtMoney(l.budget_total), fmtMoney(l.committed_total), fmtMoney(l.actual_total), fmtMoney(l.variance), show(l.variance_percent) + "%", l.over_budget ? "YES" : "NO"]), "No budget lines.");
    target.appendChild(table);
    const unalloc = el("div", { className: "table-wrap" });
    renderTable(unalloc, ["Source", "Building", "Cost code", "Currency", "Amount"],
      (res.unallocated || []).map((u) => [u.source, u.building_code, u.cost_code, u.currency, fmtMoney(u.amount)]), "No unallocated spend.");
    target.appendChild(unalloc);
  }

  function renderInvoiceDetail(detail) {
    const target = document.getElementById("invoice-detail");
    if (!target) return;
    target.textContent = "";
    const oNames = {}; state.owners.forEach((o) => { oNames[o.id] = o.name; });
    const bNames = {}; state.buildings.forEach((b) => { bNames[b.id] = `${b.code} — ${b.name}`; });
    target.appendChild(el("h3", { text: `Invoice ${detail.invoice_no} (${detail.status})` }));
    target.appendChild(el("div", { className: "grid" }, [
      el("div", {}, [el("div", { className: "muted", text: "Owner" }), el("strong", { text: oNames[detail.owner_id] || show(detail.owner_id) })]),
      el("div", {}, [el("div", { className: "muted", text: "Building" }), el("strong", { text: bNames[detail.building_id] || show(detail.building_id) })]),
      el("div", {}, [el("div", { className: "muted", text: "Subtotal" }), el("strong", { text: fmtMoney(detail.subtotal, detail.currency) })]),
      el("div", {}, [el("div", { className: "muted", text: "VAT (held apart)" }), el("strong", { text: fmtMoney(detail.vat, detail.currency) })]),
      el("div", {}, [el("div", { className: "muted", text: "Total" }), el("strong", { text: fmtMoney(detail.total, detail.currency) })]),
      el("div", {}, [el("div", { className: "muted", text: "Document version" }), el("strong", { text: show(detail.document_version) })])
    ]));
    const table = el("div", { className: "table-wrap" });
    renderTable(table, ["Description", "Amount"],
      (detail.lines || []).map((l) => [l.line_description, fmtMoney(l.line_amount, detail.currency)]), "No lines on this invoice.");
    target.appendChild(table);
    const fileWrap = el("div", { className: "row" });
    if (detail.latest_pdf_file_id) {
      const b = el("button", { type: "button", className: "secondary", text: "Open latest PDF" });
      b.addEventListener("click", () => openFile(detail.latest_pdf_file_id, target));
      fileWrap.appendChild(b);
    }
    if (detail.latest_xlsx_file_id) {
      const b = el("button", { type: "button", className: "secondary", text: "Open latest Excel" });
      b.addEventListener("click", () => openFile(detail.latest_xlsx_file_id, target));
      fileWrap.appendChild(b);
    }
    if (!fileWrap.children.length) fileWrap.appendChild(el("span", { className: "muted", text: "No document written yet." }));
    target.appendChild(fileWrap);
    target.appendChild(el("p", { className: "muted", text: detail.message || "Recorded only: no money moves." }));
  }

  function renderWorkOrderDetail(detail) {
    const target = document.getElementById("work-order-detail");
    target.textContent = "";
    target.appendChild(el("h3", { text: `${detail.work_order_no} — ${detail.title}` }));
    const uNames = {}; state.users.forEach((u) => { uNames[u.id] = u.name; });
    const cNames = {}; state.contractors.forEach((c) => { cNames[c.id] = c.name; });
    target.appendChild(el("div", { className: "grid" }, [
      el("div", {}, [el("div", { className: "muted", text: "Status" }), el("strong", { text: detail.status })]),
      el("div", {}, [el("div", { className: "muted", text: "Priority" }), el("strong", { text: detail.priority })]),
      el("div", {}, [el("div", { className: "muted", text: "Reported" }), el("strong", { text: detail.reported_on })]),
      el("div", {}, [el("div", { className: "muted", text: "Assigned to" }), el("strong", { text: cNames[detail.assigned_contractor_id] || uNames[detail.assigned_user_id] || "—" })]),
      el("div", {}, [el("div", { className: "muted", text: "Completion note" }), el("strong", { text: show(detail.completion_note) })])
    ]));
    target.appendChild(el("p", { text: detail.description }));
    target.appendChild(el("h3", { text: "Files attached (original kept; flags shown for decision)" }));
    const fileWrap = el("div", { className: "stack" });
    (detail.files || []).forEach((f) => {
      const btn = el("button", { type: "button", className: "secondary", text: "Open original file" });
      btn.addEventListener("click", () => openFile(f.file_id, fileWrap));
      const flags = el("div", { className: "file-flags" }, [
        f.duplicate_sha256 ? badge("duplicate SHA-256", "warn") : null,
        f.out_of_date ? badge("out of date", "danger") : null,
        f.used_before ? badge("used before", "warn") : null
      ].filter(Boolean));
      fileWrap.appendChild(el("div", { className: "record" }, [
        el("strong", { text: `${f.kind}: ${f.filename}` }),
        el("div", { className: "muted", text: `Uploaded by ${show(f.uploaded_by_name || f.uploaded_by)} at ${f.uploaded_at} · size ${f.size}` }),
        flags, btn
      ]));
    });
    if (!(detail.files || []).length) fileWrap.appendChild(el("div", { className: "muted", text: "No files attached." }));
    target.appendChild(fileWrap);
    target.appendChild(el("h3", { text: "History" }));
    const histWrap = el("div", { className: "table-wrap" });
    renderTable(histWrap, ["When", "Action", "From", "To", "Note / reason", "By"],
      (detail.history || []).map((h) => [h.created_at, h.action, h.from_status, h.to_status, h.reason || h.note, h.actor_id]), "No history.");
    target.appendChild(histWrap);
    state.currentWorkOrderDetail = detail;
    filterWorkOrderControls(detail);
  }

  function filterWorkOrderControls(wo) {
    const transitionForm = document.getElementById("transition-form");
    if (!transitionForm) return;
    const allowed = {
      open: ["cancel"],
      assigned: ["start","hold","refuse","cancel","dispute","no_answer"],
      in_progress: ["hold","refuse","cancel","dispute","no_answer"],
      on_hold: ["resume","refuse","cancel","dispute","no_answer"],
      completed: ["verify","close","cancel","dispute"],
      verified: ["close","cancel","dispute"],
      disputed: ["resolve_done","resolve_cancel"],
      closed: [],
      cancelled: []
    };
    const role = state.user.role;
    const officeEvents = new Set(["verify","close","cancel","resolve_done","resolve_cancel","no_answer"]);
    const available = (allowed[wo.status] || []).filter((ev) => role === "office_manager" || (!officeEvents.has(ev) && (wo.assigned_user_id === state.user.id || (state.user.contractor_id && wo.assigned_contractor_id === state.user.contractor_id))));
    const sel = transitionForm.elements.event;
    Array.from(sel.options).forEach((opt) => {
      const ok = available.includes(opt.value);
      opt.hidden = !ok; opt.disabled = !ok;
    });
    const first = available[0];
    if (first) sel.value = first;
    ["assign-tech-form", "assign-contractor-form"].forEach((id) => {
      const form = document.getElementById(id);
      if (!form) return;
      const openOnly = wo.status === "open";
      form.classList.toggle("hidden", !openOnly || (role !== "office_manager"));
    });
  }

  function detailTargetFor(action) {
    const id = action === "close-owner" ? "owner_id" : action === "close-building" ? "building_id" : null;
    return id;
  }

  // Generic submit wiring.
  document.addEventListener("submit", async (event) => {
    const form = event.target.closest("form");
    if (!form) return;
    event.preventDefault();
    const action = form.dataset.action;
    if (!action) return;
    const handler = handlers[action];
    if (!handler) return;
    setFormMessage(form, "Working…", true);
    $$("button", form).forEach((b) => { b.disabled = true; });
    try {
      await handler(form);
      setFormMessage(form, "Saved.", true);
      if (action === "change-password") setFormMessage(form, "Password changed; other sign-ins ended.", true);
      if (action === "send-notification") setFormMessage(form, "Notice stored first; the worker delivers it to the held recipient.", true);
    } catch (err) {
      setFormMessage(form, (err.message || "that did not work") + (err.field ? ` [${err.field}]` : ""), false);
    } finally {
      $$("button", form).forEach((b) => { b.disabled = false; });
    }
  });

  // Buttons inside forms that close records.
  document.addEventListener("click", async (event) => {
    const closeOwner = event.target.closest("[data-close-owner]");
    if (closeOwner) {
      const form = closeOwner.closest("form");
      try { await handlers["close-owner"](form); setFormMessage(form, "Owner closed.", true); }
      catch (err) { setFormMessage(form, err.message + (err.field ? ` [${err.field}]` : ""), false); }
      return;
    }
    const simpleClosers = [
      ["[data-close-contractor]", "close-contractor", "Contractor closed."],
      ["[data-close-asset]", "close-asset", "Asset closed."],
      ["[data-close-part]", "close-part", "Part closed."],
      ["[data-close-store]", "close-store", "Store closed."]
    ];
    for (const [sel, action, okMsg] of simpleClosers) {
      const btn = event.target.closest(sel);
      if (!btn) continue;
      const f = btn.closest("form");
      try { await handlers[action](f); setFormMessage(f, okMsg, true); }
      catch (err) { setFormMessage(f, err.message + (err.field ? ` [${err.field}]` : ""), false); }
      return;
    }
    const closeBuilding = event.target.closest("[data-close-building]");
    if (closeBuilding) {
      const form = closeBuilding.closest("form");
      try { await handlers["close-building"](form); setFormMessage(form, "Building closed.", true); }
      catch (err) { setFormMessage(form, err.message + (err.field ? ` [${err.field}]` : ""), false); }
    }
  });

  // Auth forms.
  $("#login-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    setFormMessage(form, "Signing in…", true);
    try {
      const data = jsonFromForm(form);
      const res = await api("POST", "/auth/login", data, { allow401: true });
      state.token = res.access_token;
      state.user = { id: res.user_id, role: res.role, tenant_id: res.tenant_id, email: data.email };
      persistSession();
      form.reset(); setFormMessage(form, "", true);
      enterApp();
    } catch (err) {
      setFormMessage(form, err.message, false);
    }
  });

  $("#forgot-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    try {
      const res = await api("POST", "/auth/forgot-password", jsonFromForm(form), { allow401: true });
      setFormMessage(form, res.message || "If the account exists, a link was sent.", true);
      form.reset();
    } catch (err) { setFormMessage(form, err.message, false); }
  });

  $("#reset-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    const params = new URLSearchParams(window.location.search);
    const token = params.get("reset_token") || new URLSearchParams(window.location.hash.replace(/^#/, "")).get("reset_token");
    try {
      const data = jsonFromForm(form); data.token = token;
      const res = await api("POST", "/auth/reset-password", data, { allow401: true });
      setFormMessage(form, res.message || "Password reset; every session was ended. Sign in with the new password.", true);
      history.replaceState(null, "", window.location.pathname);
      $("#reset-form").classList.add("hidden");
    } catch (err) { setFormMessage(form, err.message + (err.field ? ` [${err.field}]` : ""), false); }
  });

  $("#bootstrap-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    try {
      const data = jsonFromForm(form); data.idempotency_key = nowIdem("bootstrap");
      const res = await api("POST", "/users", data, { allow401: true });
      setFormMessage(form, `Created ${res.email}. Sign in now.`, true);
      form.reset();
    } catch (err) { setFormMessage(form, err.message + (err.field ? ` [${err.field}]` : ""), false); }
  });

  function signOut() {
    if (state.token) api("POST", "/auth/logout").catch(() => {});
    clearSession();
    $("#login-form").reset();
  }
  $("#btn-signout").addEventListener("click", signOut);
  $("#signout-btn-2").addEventListener("click", signOut);

  // Tabs and language.
  $$("#tabs button").forEach((btn) => btn.addEventListener("click", () => activateTab(btn.dataset.tab)));
  $("#btn-en").addEventListener("click", () => { state.lang = "en"; localStorage.setItem("bmp_lang", "en"); applyLanguage(); });
  $("#btn-ar").addEventListener("click", () => { state.lang = "ar"; localStorage.setItem("bmp_lang", "ar"); applyLanguage(); });

  // Loaders and action buttons.
  $("#load-work-order-btn").addEventListener("click", async () => {
    const id = $("#work-order-detail-select").value;
    if (!id) return;
    try {
      const detail = await api("GET", "/work-orders/" + id);
      renderWorkOrderDetail(detail);
    } catch (err) {
      document.getElementById("work-order-detail").textContent = err.message;
    }
  });
  const invoiceBtn = $("#load-invoice-btn");
  if (invoiceBtn) invoiceBtn.addEventListener("click", async () => {
    const id = $("#invoice-detail-select").value;
    if (!id) return;
    try {
      const detail = await api("GET", "/invoices/" + encodeURIComponent(id));
      renderInvoiceDetail(detail);
    } catch (err) {
      const target = document.getElementById("invoice-detail");
      if (target) target.textContent = err.message;
    }
  });
  document.addEventListener("change", (event) => {
    const pick = event.target.closest("[data-entity-pick]");
    if (!pick) return;
    const form = pick.closest("form");
    if (!form) return;
    const valueInput = form.querySelector('input[name="new_value"]');
    if (valueInput && pick.value) valueInput.value = pick.value;
  });
  const coversBtn = $("#load-covers-btn");
  if (coversBtn) coversBtn.addEventListener("click", () => loadCovers($("#covers-contractor-select").value));
  const stockBtn = $("#load-stock-position-btn");
  if (stockBtn) stockBtn.addEventListener("click", async () => {
    try { state.stockPosition = await api("GET", "/stock/position"); renderStockPosition(); renderOverview(); }
    catch (err) { document.getElementById("stock-position").textContent = err.message; }
  });
  const workerBtn = $("#worker-run-btn");
  if (workerBtn) workerBtn.addEventListener("click", async () => {
    try {
      const res = await api("POST", "/worker/run");
      document.getElementById("worker-run-result").textContent = `Alerts raised: ${res.alerts_raised}; notices sent: ${res.notifications_sent}`;
      await refreshAll();
    } catch (err) { document.getElementById("worker-run-result").textContent = err.message; }
  });
  const verifyBtn = $("#audit-verify-btn");
  if (verifyBtn) verifyBtn.addEventListener("click", async () => {
    try {
      const res = await api("GET", "/audit/verify");
      document.getElementById("audit-verify-result").textContent = res.verified ? `Chain verified over ${res.records_walked} entries.` : `Violations: ${JSON.stringify(res.violations)}`;
    } catch (err) { document.getElementById("audit-verify-result").textContent = err.message; }
  });

  // On load: restore a session token if present, otherwise show sign-in and a reset form if the link has a token.
  (function boot() {
    applyLanguage();
    const params = new URLSearchParams(window.location.search);
    if (params.get("reset_token")) {
      $("#reset-form").classList.remove("hidden");
    }
    if (state.token && state.user) {
      enterApp();
    } else {
      clearSession();
    }
  })();
})();
