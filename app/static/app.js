/* CON101 single-page application: every action a site team person may take is driven from here. */
(function () {
  "use strict";

  const API = "/api";
  const LS_TOKEN = "con101_token";
  const LS_ME = "con101_me";

  const state = {
    token: localStorage.getItem(LS_TOKEN) || "",
    me: safeRead(localStorage.getItem(LS_ME)),
    view: "dashboard",
    pourId: null,
    teams: [],
    users: [],
    pourFilters: {},
    requestFilters: {},
    testFilters: {},
    ncrFilters: {},
    lastExport: null,
    answer: null,
    histories: {},
    resetToken: null,
    authMode: "signin",
    optionsCache: {},
  };

  function safeRead(text) {
    try { return text ? JSON.parse(text) : null; } catch (e) { return null; }
  }
  function esc(value) {
    if (value === null || value === undefined) return "";
    return String(value)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  function show(value) {
    if (value === null || value === undefined || value === "") return "—";
    if (typeof value === "boolean") return value ? "yes" : "no";
    if (typeof value === "object") return esc(JSON.stringify(value));
    return esc(value);
  }
  function moneyOrNum(value, suffix) {
    if (value === null || value === undefined || value === "") return "—";
    return esc(value) + (suffix ? " " + suffix : "");
  }
  function el(id) { return document.getElementById(id); }
  function toast(text) {
    const t = el("toast");
    if (!t) return;
    t.textContent = text || "";
    t.classList.add("show");
    clearTimeout(t._h);
    t._h = setTimeout(() => t.classList.remove("show"), 3000);
  }
  function stampNowLocal() {
    const d = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) + "T" + pad(d.getHours()) + ":" + pad(d.getMinutes());
  }
  function authHeaders(extra) {
    const h = Object.assign({}, extra || {});
    if (state.token) h["Authorization"] = "Bearer " + state.token;
    return h;
  }
  async function api(method, path, body, opts) {
    opts = opts || {};
    const headers = authHeaders(opts.headers || {});
    let payload = undefined;
    if (body instanceof FormData) {
      payload = body;
    } else if (body !== undefined && body !== null) {
      headers["Content-Type"] = "application/json";
      payload = JSON.stringify(body);
    }
    const res = await fetch(API + path, { method, headers, body: payload });
    let data = null;
    const text = await res.text();
    try { data = text ? JSON.parse(text) : {}; } catch (e) { data = { detail: text }; }
    if (!res.ok) {
      let detail = data && data.detail !== undefined ? data.detail : ("request failed (" + res.status + ")");
      if (typeof detail !== "string") detail = JSON.stringify(detail);
      if (res.status === 401 && state.token) {
        clearSession(false);
      }
      const err = new Error(detail);
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  function clearSession(reload) {
    state.token = "";
    state.me = null;
    state.view = "dashboard";
    state.pourId = null;
    state.teams = [];
    state.users = [];
    state.lastExport = null;
    state.answer = null;
    state.histories = {};
    state.pourFilters = {};
    state.requestFilters = {};
    state.testFilters = {};
    state.ncrFilters = {};
    state.optionsCache = {};
    localStorage.removeItem(LS_TOKEN);
    localStorage.removeItem(LS_ME);
    localStorage.removeItem("con101_email_pref");
    if (reload !== false) renderAuth();
  }

  function setMe(me) {
    state.me = me;
    localStorage.setItem(LS_ME, JSON.stringify(me || {}));
  }
  function setToken(token) {
    state.token = token || "";
    if (token) localStorage.setItem(LS_TOKEN, token); else localStorage.removeItem(LS_TOKEN);
  }

  function formMsg(form, text, ok) {
    if (!form) return;
    let msg = form.querySelector(".form-msg");
    if (!msg) {
      msg = document.createElement("div");
      msg.className = "form-msg";
      form.appendChild(msg);
    }
    msg.textContent = text || "";
    msg.classList.toggle("ok", !!ok);
    msg.classList.toggle("err", ok === false);
  }
  function setText(selector, text) {
    const node = document.querySelector(selector);
    if (node) node.textContent = text || "";
  }

  // ---------------------------------------------------------------- auth screens

  function renderAuth() {
    el("main-nav").innerHTML = "";
    el("session-bar").innerHTML = "";
    const app = el("app");
    const params = new URLSearchParams(window.location.search);
    if (params.get("reset_token")) {
      state.resetToken = params.get("reset_token");
      state.authMode = "reset";
    }
    if (state.authMode === "forgot") {
      app.innerHTML = `
        <section class="card auth-card">
          <h2>Forgot password</h2>
          <p class="hint">Enter the e-mail address of your account. A one-time reset link will be sent to that held address.</p>
          <form id="forgot-form" class="form-grid">
            <label>Reset email <input id="forgot-email" type="email" name="email" required autocomplete="email"></label>
            <div class="form-actions">
              <button type="submit" class="primary">Send reset link</button>
              <button type="button" id="back-signin">Back to sign in</button>
            </div>
            <div class="form-msg"></div>
          </form>
        </section>`;
      el("back-signin").onclick = () => { state.authMode = "signin"; renderAuth(); };
      el("forgot-form").onsubmit = async (ev) => {
        ev.preventDefault();
        const form = ev.target;
        try {
          const data = await api("POST", "/auth/forgot-password", { email: el("forgot-email").value.trim() });
          formMsg(form, data.message || "If that address has an account, a reset link has been sent.", true);
        } catch (err) { formMsg(form, err.message, false); }
      };
      return;
    }
    if (state.authMode === "reset") {
      app.innerHTML = `
        <section class="card auth-card">
          <h2>Set a new password</h2>
          <p class="hint">This one-time reset link works once. Choose a password of 12 to 128 characters.</p>
          <form id="reset-form" class="form-grid">
            <label>Reset token <input id="reset-token" type="text" name="token" value="${esc(state.resetToken || "")}" required></label>
            <label>New password <input id="reset-password" type="password" name="new_password" required minlength="12" autocomplete="new-password"></label>
            <div class="form-actions">
              <button type="submit" class="primary">Set new password</button>
              <button type="button" id="back-signin2">Back to sign in</button>
            </div>
            <div class="form-msg"></div>
          </form>
        </section>`;
      el("back-signin2").onclick = () => {
        state.authMode = "signin";
        if (window.history && window.history.replaceState) window.history.replaceState({}, "", "/");
        renderAuth();
      };
      el("reset-form").onsubmit = async (ev) => {
        ev.preventDefault();
        const form = ev.target;
        try {
          await api("POST", "/auth/reset-password", {
            token: el("reset-token").value.trim(), new_password: el("reset-password").value,
          });
          formMsg(form, "Password changed. You can sign in now.", true);
          setTimeout(() => { state.authMode = "signin"; state.resetToken = null; if (window.history && window.history.replaceState) window.history.replaceState({}, "", "/"); renderAuth(); }, 700);
        } catch (err) { formMsg(form, err.message, false); }
      };
      return;
    }
    app.innerHTML = `
      <div class="auth-wrap">
        <section class="card auth-card">
          <h2>Sign in</h2>
          <form id="signin-form" class="form-grid">
            <label>Email <input id="signin-email" type="email" name="email" required autocomplete="username"></label>
            <label>Password <input id="signin-password" type="password" name="password" required autocomplete="current-password"></label>
            <div class="form-actions">
              <button type="submit" class="primary">Sign in</button>
              <button type="button" id="forgot-open">Forgot password</button>
            </div>
            <div class="form-msg"></div>
          </form>
        </section>
        <section class="card auth-card">
          <h2>First administrator</h2>
          <p class="hint">Only the person named by the deployment settings, with the one-time setup code held by the deployer, can create the first administrator.</p>
          <form id="first-admin-form" class="form-grid">
            <label>First administrator email <input id="fa-email" type="email" name="email" required autocomplete="off"></label>
            <label>First administrator name <input id="fa-name" type="text" name="name" required></label>
            <label>First administrator password <input id="fa-password" type="password" name="password" required minlength="12" autocomplete="new-password"></label>
            <label>Setup code <input id="fa-code" type="text" name="setup_code" required autocomplete="off"></label>
            <label>Site team name <input id="fa-team" type="text" name="site_team_name" required></label>
            <div class="form-actions"><button type="submit" class="primary">Create first administrator</button></div>
            <div class="form-msg"></div>
          </form>
        </section>
      </div>`;
    el("forgot-open").onclick = () => { state.authMode = "forgot"; renderAuth(); };
    el("signin-form").onsubmit = async (ev) => {
      ev.preventDefault();
      const form = ev.target;
      try {
        const data = await api("POST", "/auth/sign-in", {
          email: el("signin-email").value.trim(), password: el("signin-password").value,
        });
        setToken(data.access_token);
        setMe({
          user_id: data.user_id, name: data.name, email: data.email, role: data.role, site_team_id: data.site_team_id,
        });
        formMsg(form, "Signed in.", true);
        state.view = "dashboard";
        await renderApp();
      } catch (err) { formMsg(form, err.message, false); }
    };
    el("first-admin-form").onsubmit = async (ev) => {
      ev.preventDefault();
      const form = ev.target;
      try {
        const data = await api("POST", "/auth/first-admin", {
          email: el("fa-email").value.trim(), name: el("fa-name").value.trim(),
          password: el("fa-password").value, setup_code: el("fa-code").value.trim(),
          site_team_name: el("fa-team").value.trim(),
        });
        formMsg(form, "First administrator created for " + (data.email || "") + ". Sign in to continue.", true);
      } catch (err) { formMsg(form, err.message, false); }
    };
  }

  // ---------------------------------------------------------------- shell

  async function loadTeams() {
    try {
      const data = await api("GET", "/site-teams");
      state.teams = data.site_teams || [];
    } catch (e) { state.teams = []; }
  }
  async function loadUsers() {
    try {
      const data = await api("GET", "/users");
      state.users = data.users || [];
    } catch (e) { state.users = []; }
  }

  function renderChrome() {
    const me = state.me || {};
    const team = state.teams.find((t) => String(t.site_team_id) === String(me.site_team_id));
    el("session-bar").innerHTML = `
      <span class="who">${esc(me.name || me.email || "")} <span class="role-tag">${esc(me.role || "")}</span></span>
      <span class="team-label">${esc(team ? team.name : ("Site team " + (me.site_team_id || "")))}</span>
      <label class="inline-label">Site team
        <select id="team-select" aria-label="Site team">
          ${state.teams.map((t) => `<option value="${esc(t.site_team_id)}" ${String(t.site_team_id) === String(me.site_team_id) ? "selected" : ""}>${esc(t.name)}</option>`).join("")}
        </select>
      </label>
      <button type="button" id="switch-team-btn">Switch site team</button>
      <button type="button" id="change-pw-btn">Change password</button>
      <button type="button" id="signout-btn">Sign out</button>
    `;
    el("switch-team-btn").onclick = async () => {
      const val = el("team-select").value;
      try {
        const data = await api("POST", "/auth/switch-site-team", { site_team_id: Number(val) });
        setMe(Object.assign({}, state.me, { site_team_id: data.site_team_id, role: data.role }));
        await renderApp();
      } catch (err) { toast(err.message); }
    };
    el("change-pw-btn").onclick = () => { state.view = "account"; renderView(); };
    el("signout-btn").onclick = async () => {
      try { await api("POST", "/auth/sign-out", {}); } catch (e) { /* session may already be over */ }
      clearSession(true);
    };
    const views = [
      ["dashboard", "Dashboard"], ["pours", "Pours"], ["inspections", "Inspection requests"],
      ["cylinders", "Cylinder tests"], ["ncrs", "Non-conformances"], ["exports", "Exports"],
      ["assistant", "Question box"], ["notifications", "Notifications"], ["people", "People"],
    ];
    if ((me.role === "quality_engineer" || me.role === "administrator")) views.push(["audit", "Audit"]);
    el("main-nav").innerHTML = views.map(([key, label]) =>
      `<button type="button" class="nav-btn ${state.view === key || (key === "pours" && state.view === "pour") ? "active" : ""}" data-view="${key}">${esc(label)}</button>`
    ).join("");
    el("main-nav").querySelectorAll("[data-view]").forEach((btn) => {
      btn.onclick = () => { state.view = btn.dataset.view; state.pourId = null; renderView(); };
    });
  }

  async function renderApp() {
    if (!state.token) { renderAuth(); return; }
    await loadTeams();
    await loadUsers();
    renderChrome();
    await renderView();
  }

  async function renderView() {
    renderChrome();
    const app = el("app");
    app.innerHTML = `<p class="loading">Loading…</p>`;
    try {
      if (state.view === "dashboard") return await renderDashboard();
      if (state.view === "pours") return await renderPours();
      if (state.view === "pour") return await renderPourDetail();
      if (state.view === "inspections") return await renderInspections();
      if (state.view === "cylinders") return await renderCylinders();
      if (state.view === "ncrs") return await renderNcrs();
      if (state.view === "exports") return await renderExports();
      if (state.view === "assistant") return await renderAssistant();
      if (state.view === "notifications") return await renderNotifications();
      if (state.view === "people") return await renderPeople();
      if (state.view === "audit") return await renderAudit();
      if (state.view === "account") return await renderAccount();
    } catch (err) {
      app.innerHTML = `<section class="card"><p class="error-text">${esc(err.message)}</p></section>`;
    }
  }

  function openPour(id) { state.pourId = id; state.view = "pour"; renderView(); }

  // ---------------------------------------------------------------- dashboard

  async function renderDashboard() {
    const d = await api("GET", "/dashboard");
    const app = el("app");
    const section = (title, items, renderer) => `
      <section class="card">
        <h3>${esc(title)} <span class="count-pill">${items.length}</span></h3>
        ${items.length ? `<div class="list">${items.map(renderer).join("")}</div>` : `<p class="empty">Nothing waiting here.</p>`}
      </section>`;
    const pourCard = (p) => `
      <article class="row-card">
        <div><strong>${esc(p.reference)}</strong> · ${esc(p.area_element)} · planned ${show(p.planned_date)} · ${esc(p.mix_grade)} · ${esc(p.state_label || p.state)}${p.closed ? ' <span class="closed-tag">closed</span>' : ""}</div>
        <div class="muted">Volume placed: ${moneyOrNum(p.volume_placed_m3, "m3")} · Open NCRs: ${show(p.open_ncr_count)} · Awaited tests: ${show(p.awaited_test_count)}</div>
        <button type="button" class="open-pour" data-id="${esc(p.pour_id)}">Open pour</button>
      </article>`;
    const reqCard = (r) => `<article class="row-card"><div><strong>${esc(r.pour_reference || "")}</strong> · ${esc(r.area_element)} · needed ${show(r.needed_at)} · ${esc(r.state)}${r.overdue ? ' <span class="warn-tag">overdue</span>' : ""}</div><div class="muted">${esc(r.checks_description)}</div></article>`;
    const testCard = (t) => `<article class="row-card"><div><strong>${esc(t.pour_reference || "")}</strong> · ${esc(t.specimen_id)} · ${esc(t.break_age_days)} days · due ${show(t.due_date)} · ${esc(t.state)}${t.overdue ? ' <span class="warn-tag">overdue</span>' : ""}${t.failed ? ' <span class="warn-tag">failed</span>' : ""}</div></article>`;
    const ncrCard = (n) => `<article class="row-card"><div><strong>${esc(n.reference)}</strong> · ${esc(n.pour_reference || "")} · ${esc(n.state)} · ${esc(n.location)}</div><div class="muted">${esc(n.description)}</div></article>`;
    const removalCard = (p) => `<article class="row-card"><div><strong>${esc(p.pour_reference || "")}</strong> · part ${esc(p.part_name)} · ${esc(p.state)}</div>${p.clearance ? `<div class="muted">Cleared by ${esc(p.clearance.evidence_type)} on ${show(p.clearance.given_at)}</div>` : ""}<button type="button" class="open-pour" data-id="${esc(p.pour_id)}">Open pour</button></article>`;
    app.innerHTML = `
      <section class="card role-banner">
        <h2>${esc(d.role)} work</h2>
        <div class="counts">
          <span>Pours: ${show(d.counts.pours)}</span>
          <span>Requests: ${show(d.counts.requests)}</span>
          <span>Tests: ${show(d.counts.tests)}</span>
          <span>Open NCRs: ${show(d.counts.open_non_conformances)}</span>
          <span>Awaited breaks: ${show(d.counts.awaited_breaks)}</span>
          <span>Overdue requests: ${show(d.counts.overdue_requests)}</span>
        </div>
      </section>
      ${section("Pours", d.pours || [], pourCard)}
      ${section("Inspection requests", d.requests || [], reqCard)}
      ${section("Cylinder tests", d.tests || [], testCard)}
      ${section("Non-conformances", d.non_conformances || [], ncrCard)}
      ${section("Waiting for removal", d.waiting_removals || [], removalCard)}
    `;
    app.querySelectorAll(".open-pour").forEach((b) => b.onclick = () => openPour(Number(b.dataset.id)));
  }

  // ---------------------------------------------------------------- pours

  async function renderPours() {
    const app = el("app");
    const f = state.pourFilters;
    const qs = new URLSearchParams();
    Object.keys(f).forEach((k) => { if (f[k]) qs.set(k, f[k]); });
    const data = await api("GET", "/pours" + (qs.toString() ? "?" + qs.toString() : ""));
    const canPlan = ["site_engineer", "administrator"].includes((state.me || {}).role);
    app.innerHTML = `
      <div class="two-col">
        ${canPlan ? `
        <section class="card">
          <h2>Plan a pour</h2>
          <form id="plan-pour-form" class="form-grid">
            <label>Reference <input name="reference" required placeholder="P-014"></label>
            <label>Area or element <input name="area_element" required placeholder="Level 2 slab"></label>
            <label>Planned date <input name="planned_date" type="date" required></label>
            <label>Mix grade <input name="mix_grade" required placeholder="C32/40"></label>
            <label>Expected volume m3 <input name="expected_volume_m3" type="number" step="0.001" min="0"></label>
            <label>Temp min C <input name="temp_min_c" type="number" step="0.01"></label>
            <label>Temp max C <input name="temp_max_c" type="number" step="0.01"></label>
            <label>Temp exceed minutes <input name="temp_exceed_minutes" type="number" step="1" min="0"></label>
            <label>Curing period days <input name="curing_period_days" type="number" step="1" min="0"></label>
            <div class="form-actions"><button type="submit" class="primary">Plan pour</button></div>
            <div class="form-msg"></div>
          </form>
        </section>` : ""}
        <section class="card">
          <h2>Filter pours</h2>
          <form id="pour-filter-form" class="form-grid compact">
            <label>Filter area <input name="area" value="${esc(f.area || "")}"></label>
            <label>Filter from date <input name="from_date" type="date" value="${esc(f.from_date || "")}"></label>
            <label>Filter to date <input name="to_date" type="date" value="${esc(f.to_date || "")}"></label>
            <label>Filter state
              <select name="state">
                <option value="">any</option>
                ${["planned", "inspection_requested", "inspected", "placed", "signed_off", "called_off"].map((s) => `<option value="${s}" ${f.state === s ? "selected" : ""}>${s}</option>`).join("")}
              </select>
            </label>
            <label>Filter reference <input name="reference" value="${esc(f.reference || "")}"></label>
            <div class="form-actions"><button type="submit">Filter pours</button></div>
          </form>
        </section>
      </div>
      <section class="card">
        <h2>Pour register <span class="count-pill">${data.count}</span></h2>
        <div class="list">
          ${(data.pours || []).map((p) => `
            <article class="row-card">
              <div><strong>${esc(p.reference)}</strong> ${p.closed ? '<span class="closed-tag">closed</span>' : ""} · ${esc(p.area_element)} · ${esc(p.state_label || p.state)}</div>
              <div class="muted">Planned ${show(p.planned_date)} · ${esc(p.mix_grade)} · expected ${moneyOrNum(p.expected_volume_m3, "m3")} · placed ${moneyOrNum(p.volume_placed_m3, "m3")}</div>
              <div class="muted">Open NCRs: ${show(p.open_ncr_count)} · Awaited tests: ${show(p.awaited_test_count)}${p.signoff_lapsed ? ' · <span class="warn-tag">sign-off lapsed</span>' : ""}</div>
              <button type="button" class="open-pour" data-id="${esc(p.pour_id)}">Open pour</button>
            </article>`).join("") || `<p class="empty">No pours match these filters.</p>`}
        </div>
      </section>`;
    app.querySelectorAll(".open-pour").forEach((b) => b.onclick = () => openPour(Number(b.dataset.id)));
    const plan = el("plan-pour-form");
    if (plan) {
      plan.onsubmit = async (ev) => {
        ev.preventDefault();
        const fd = new FormData(plan);
        const body = {};
        ["reference", "area_element", "planned_date", "mix_grade"].forEach((k) => body[k] = (fd.get(k) || "").toString().trim());
        ["expected_volume_m3", "temp_min_c", "temp_max_c", "temp_exceed_minutes", "curing_period_days"].forEach((k) => {
          const v = (fd.get(k) || "").toString().trim();
          if (v !== "") body[k] = v;
        });
        try {
          const res = await api("POST", "/pours", body);
          formMsg(plan, "Pour " + res.reference + " planned.", true);
          plan.reset();
          state.view = "pour"; state.pourId = res.pour_id;
          renderView();
        } catch (err) { formMsg(plan, err.message, false); }
      };
    }
    el("pour-filter-form").onsubmit = (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      state.pourFilters = {};
      fd.forEach((v, k) => { if (v) state.pourFilters[k] = v.toString(); });
      renderView();
    };
  }

  // ---------------------------------------------------------------- pour detail

  async function renderPourDetail() {
    const p = await api("GET", "/pours/" + state.pourId);
    const me = state.me || {};
    const role = me.role || "";
    const isAdmin = role === "administrator";
    const closed = !!p.closed;
    const canCorrectClosed = isAdmin || role === "quality_engineer";
    const canEngineer = isAdmin || role === "site_engineer";
    const canSupervisor = isAdmin || role === "site_supervisor";
    const canQuality = isAdmin || role === "quality_engineer";
    const canClear = isAdmin || role === "site_engineer" || role === "quality_engineer";
    const app = el("app");
    const tests = p.cylinder_tests || [];
    const parts = p.formwork_parts || [];
    const readings = p.temperature_readings || [];
    app.innerHTML = `
      <div class="detail-head">
        <button type="button" id="back-pours">← Pours</button>
        <h2>${esc(p.reference)} ${p.closed ? '<span class="closed-tag">closed</span>' : ""} <span class="state-tag">${esc(p.state)}</span></h2>
      </div>
      <section class="card">
        <h3>Pour record</h3>
        <dl class="facts">
          <dt>Area or element</dt><dd>${show(p.area_element)}</dd>
          <dt>Planned date</dt><dd>${show(p.planned_date)}</dd>
          <dt>Mix grade</dt><dd>${show(p.mix_grade)}</dd>
          <dt>Expected volume m3</dt><dd>${moneyOrNum(p.expected_volume_m3)}</dd>
          <dt>Volume placed m3</dt><dd>${moneyOrNum(p.volume_placed_m3)}</dd>
          <dt>State</dt><dd>${show(p.state)}${p.closed ? " (closed)" : ""}</dd>
          <dt>Placement started</dt><dd>${show(p.placement_started_at)}</dd>
          <dt>Placement ended</dt><dd>${show(p.placement_ended_at)}</dd>
          <dt>Placement method</dt><dd>${show(p.placement_method)}</dd>
          <dt>Docket numbers</dt><dd>${show(p.docket_numbers)}</dd>
          <dt>Placement by</dt><dd>${show(p.placement_by)}</dd>
          <dt>Sign-off by</dt><dd>${show(p.signoff_by)}${p.signoff_lapsed ? ' <span class="warn-tag">sign-off lapsed</span>' : ""}</dd>
          <dt>Temperature limits</dt><dd>${p.temp_min_c === null && p.temp_max_c === null ? "none set (readings unjudged)" : `${show(p.temp_min_c)} to ${show(p.temp_max_c)} C`}</dd>
          <dt>Allowed excursion minutes</dt><dd>${show(p.temp_exceed_minutes)}</dd>
          <dt>Curing period days</dt><dd>${show(p.curing_period_days)}</dd>
          <dt>Called off</dt><dd>${p.called_off_reason ? esc(p.called_off_reason) + " by " + esc(p.called_off_by || "") : "—"}</dd>
          <dt>Open NCRs</dt><dd>${show(p.open_ncr_count)}</dd>
          <dt>Awaited tests</dt><dd>${show(p.awaited_test_count)}</dd>
        </dl>
        <div class="button-row">
          ${canSupervisor && p.state === "placed" ? `<button type="button" id="signoff-pour" class="primary">Sign off pour</button>` : ""}
          ${canEngineer && p.state === "planned" ? `<button type="button" id="remove-pour-btn">Remove pour</button>` : ""}
          <span id="pour-action-msg" class="form-msg"></span>
        </div>
      </section>

      ${canSupervisor && ["planned", "inspection_requested", "inspected"].includes(p.state) ? `
      <section class="card">
        <h3>Call off pour</h3>
        <form id="calloff-form" class="form-grid compact">
          <label>Call-off reason <input name="reason" required></label>
          <div class="form-actions"><button type="submit">Call off pour</button></div>
          <div class="form-msg"></div>
        </form>
      </section>` : ""}

      ${canEngineer && !closed && ["planned", "inspection_requested", "inspected"].includes(p.state) ? `
      <section class="card">
        <h3>Raise inspection request</h3>
        <form id="raise-request-form" class="form-grid">
          <label>Request area or element <input name="area_element" value="${esc(p.area_element || "")}" required></label>
          <label>Needed at <input name="needed_at" type="datetime-local" required></label>
          <label>Checks to be made <input name="checks_description" required placeholder="Reinforcement, cover and formwork"></label>
          <div class="form-actions"><button type="submit" class="primary">Raise inspection request</button></div>
          <div class="form-msg"></div>
        </form>
      </section>` : ""}

      ${canSupervisor && p.state === "inspected" ? `
      <section class="card">
        <h3>Record placement</h3>
        <form id="placement-form" class="form-grid">
          <label>Placement mix grade <input name="mix_grade" value="${esc(p.mix_grade || "")}" required></label>
          <label>Volume placed m3 <input name="volume_placed_m3" type="number" step="0.001" min="0" required></label>
          <label>Placement method <input name="placement_method" required placeholder="Pump"></label>
          <label>Docket numbers <input name="docket_numbers" required placeholder="D-1001, D-1002"></label>
          <label>Placement started at <input name="placement_started_at" type="datetime-local"></label>
          <label>Placement ended at <input name="placement_ended_at" type="datetime-local"></label>
          <div class="form-actions"><button type="submit" class="primary">Record placement</button></div>
          <div class="form-msg"></div>
        </form>
      </section>` : ""}

      ${canEngineer && p.state === "placed" ? `
      <section class="card">
        <h3>Record temperature reading</h3>
        <form id="reading-form" class="form-grid">
          <label>Taken at <input name="taken_at" type="datetime-local" required></label>
          <label>Position
            <select name="position" required>
              <option value="in the pour">in the pour</option>
              <option value="at the face">at the face</option>
              <option value="in the shaded air">in the shaded air</option>
            </select>
          </label>
          <label>Concrete temperature C <input name="concrete_temp_c" type="number" step="0.01" required></label>
          <label>Ambient temperature C <input name="ambient_temp_c" type="number" step="0.01" required></label>
          <div class="form-actions"><button type="submit" class="primary">Record temperature</button></div>
          <div class="form-msg"></div>
        </form>
      </section>` : ""}

      <section class="card">
        <h3>Inspection requests</h3>
        <div class="list">
          ${(p.inspection_requests || []).map((r) => `
            <article class="row-card">
              <div><strong>Request ${esc(r.request_id)}</strong> · ${esc(r.state)}${r.overdue ? ' <span class="warn-tag">overdue</span>' : ""}${r.closed ? ' <span class="closed-tag">closed</span>' : ""}</div>
              <div class="muted">${esc(r.area_element)} · needed ${show(r.needed_at)} · ${esc(r.checks_description)}</div>
              <div class="muted">Raised ${show(r.requested_at)}${r.answered_by ? " · answered " + show(r.answered_at) + " by " + esc(r.answered_by) : ""}${r.refusal_reason ? " · refusal: " + esc(r.refusal_reason) : ""}${r.solo_actor ? " · solo actor" : ""}</div>
            </article>`).join("") || `<p class="empty">No inspection requests yet.</p>`}
        </div>
      </section>

      <section class="card">
        <h3>Temperature readings</h3>
        <div class="list">
          ${readings.map((r) => `
            <article class="row-card">
              <div><strong>${show(r.concrete_temp_c)} C concrete</strong> · ambient ${show(r.ambient_temp_c)} C · ${esc(r.position)} · ${show(r.taken_at)}</div>
              <div class="muted">State ${esc(r.state)} · ${r.judged ? (r.flagged ? '<span class="warn-tag">outside limits</span>' : 'within limits') : 'unjudged — no limits set'}${r.beyond_allowance ? ' <span class="warn-tag">beyond allowance</span>' : ""}</div>
              ${(canEngineer || canQuality) ? `
              <form class="inline-form correction-form" data-kind="reading" data-id="${esc(r.reading_id)}">
                <label>Reading correction field
                  <select name="field"><option value="concrete_temp_c">concrete_temp_c</option><option value="ambient_temp_c">ambient_temp_c</option><option value="taken_at">taken_at</option><option value="position">position</option></select>
                </label>
                <label>Reading correction value <input name="new_value" required></label>
                <label>Reading correction reason <input name="reason" required></label>
                <button type="submit">Correct reading</button>
                <span class="form-msg"></span>
              </form>` : ""}
            </article>`).join("") || `<p class="empty">No temperature readings recorded.</p>`}
        </div>
      </section>

      ${(canEngineer || canQuality) && p.state === "placed" ? `
      <section class="card">
        <h3>Cast cylinder tests</h3>
        <form id="cast-form" class="form-grid">
          <label>Cast date <input name="cast_date" type="date" required></label>
          <label>Specimen count <input name="specimen_count" type="number" min="1" step="1" value="3" required></label>
          <label>Specimen ID <input name="specimen_id" required placeholder="CYL-P014-SET1"></label>
          <label>Break ages in days <input name="break_ages" required placeholder="7, 28"></label>
          <label>Specified strength MPa <input name="specified_strength_mpa" type="number" step="0.01" min="0.01" required></label>
          <label>Diameter mm <input name="diameter_mm" type="number" step="0.1" min="0.1" value="150" required></label>
          <div class="form-actions"><button type="submit" class="primary">Cast cylinders</button></div>
          <div class="form-msg"></div>
        </form>
      </section>` : ""}

      <section class="card">
        <h3>Cylinder tests</h3>
        <div class="list">
          ${tests.map((t) => `
            <article class="row-card">
              <div><strong>${esc(t.specimen_id)}</strong> · ${esc(t.break_age_days)} days · ${esc(t.state)}${t.overdue ? ' <span class="warn-tag">overdue break</span>' : ""}${t.failed ? ' <span class="warn-tag">failed</span>' : ""}${t.closed ? ' <span class="closed-tag">closed</span>' : ""}</div>
              <div class="muted">Cast ${show(t.cast_date)} · due ${show(t.due_date)} · specified ${show(t.specified_strength_mpa)} MPa · diameter ${show(t.diameter_mm)} mm${t.broken_on ? " · broken " + show(t.broken_on) : ""}${t.strength_mpa !== null && t.strength_mpa !== undefined ? " · " + show(t.strength_mpa) + " MPa (" + (t.passed ? "passed" : "failed") + ")" : ""}</div>
              ${t.state === "awaited" ? `
                <form class="inline-form break-form" data-id="${esc(t.test_id)}">
                  <label>Broken on <input name="broken_on" type="date" required></label>
                  <label>Break specimen ID <input name="specimen_id" value="${esc(t.specimen_id || "")}" required></label>
                  <label>Load kN <input name="load_kn" type="number" step="0.01" min="0.01" required></label>
                  <label>Crushed by <input name="crushed_by" required></label>
                  <button type="submit" class="primary">Save break result</button>
                  <span class="form-msg"></span>
                </form>` : ""}
              ${t.state === "awaited" && canQuality ? `
                <form class="inline-form writeoff-form" data-id="${esc(t.test_id)}">
                  <label>Write-off reason <input name="reason" required></label>
                  <button type="submit">Write off test</button>
                  <span class="form-msg"></span>
                </form>` : ""}
              ${(canEngineer || canQuality) ? `
                <form class="inline-form test-correction-form" data-id="${esc(t.test_id)}">
                  <label>Test correction field
                    <select name="field"><option value="load_kn">load_kn</option><option value="diameter_mm">diameter_mm</option><option value="specified_strength_mpa">specified_strength_mpa</option><option value="cast_date">cast_date</option><option value="broken_on">broken_on</option><option value="crushed_by">crushed_by</option><option value="specimen_id">specimen_id</option></select>
                  </label>
                  <label>Test correction value <input name="new_value" required></label>
                  <label>Test correction reason <input name="reason" required></label>
                  <button type="submit">Correct test</button>
                  <span class="form-msg"></span>
                </form>` : ""}
            </article>`).join("") || `<p class="empty">No cylinder tests cast.</p>`}
        </div>
      </section>

      <section class="card">
        <h3>Non-conformances</h3>
        <div class="list">
          ${(p.non_conformances || []).map((n) => `
            <article class="row-card">
              <div><strong>${esc(n.reference)}</strong> · ${esc(n.state)}${n.open ? ' <span class="warn-tag">open</span>' : ' <span class="closed-tag">closed</span>'}</div>
              <div class="muted">${esc(n.description)} · ${esc(n.location)} · found ${show(n.found_at)}</div>
            </article>`).join("") || `<p class="empty">No non-conformances against this pour.</p>`}
        </div>
        <form id="raise-ncr-form" class="form-grid">
          <h4>Raise non-conformance</h4>
          <label>Non-conformance description <input name="description" required></label>
          <label>Non-conformance location <input name="location" required></label>
          <label>Found at <input name="found_at" type="datetime-local" required></label>
          <label>Prior NCR reference <input name="prior_ncr_reference"></label>
          <div class="form-actions"><button type="submit" class="primary">Raise non-conformance</button></div>
          <div class="form-msg"></div>
        </form>
      </section>

      <section class="card">
        <h3>Formwork parts</h3>
        ${(role === "site_engineer" || role === "site_supervisor" || isAdmin) && !closed ? `
        <form id="add-part-form" class="form-grid compact">
          <label>Formwork part name <input name="part_name" required placeholder="soffit"></label>
          <div class="form-actions"><button type="submit">Add formwork part</button></div>
          <div class="form-msg"></div>
        </form>` : ""}
        <div class="list">
          ${parts.map((part) => `
            <article class="row-card">
              <div><strong>${esc(part.part_name)}</strong> · ${esc(part.state)}${part.removal_lapsed ? ' <span class="warn-tag">removal rests on lapsed clearance</span>' : ""}</div>
              ${part.clearance ? `<div class="muted">Clearance ${esc(part.clearance.evidence_type)} by ${esc(part.clearance.given_by)} on ${show(part.clearance.given_at)} (${esc(part.clearance.state)})</div>` : ""}
              ${part.removal ? `<div class="muted">Removed ${show(part.removal.removed_at)} · ${esc(part.removal.state)}${part.removal.lapsed ? " · lapsed" : ""}${part.removal.signed_off_by ? " · signed off by " + esc(part.removal.signed_off_by) : ""}</div>` : ""}
              ${canClear && part.state === "waiting_for_clearance" && p.state === "placed" ? `
                <form class="inline-form clearance-form" data-id="${esc(part.part_id)}">
                  <label>Clearance evidence type
                    <select name="evidence_type"><option value="cylinder_result">cylinder_result</option><option value="curing_period">curing_period</option></select>
                  </label>
                  <label>Clearance cylinder test
                    <select name="cylinder_test_id">
                      <option value="">(not used for curing period)</option>
                      ${tests.map((t) => `<option value="${esc(t.test_id)}">${esc(t.specimen_id)} ${esc(t.break_age_days)} days — ${esc(t.state)}</option>`).join("")}
                    </select>
                  </label>
                  <button type="submit">Give clearance</button>
                  <span class="form-msg"></span>
                </form>` : ""}
              ${canSupervisor && part.state === "cleared" && p.state === "placed" ? `
                <form class="inline-form removal-form" data-id="${esc(part.part_id)}">
                  <label>Removal clearance
                    <select name="clearance_id">
                      ${part.clearance ? `<option value="${esc(part.clearance.clearance_id)}">${esc(part.clearance.evidence_type)} clearance of ${esc(part.part_name)}</option>` : ""}
                    </select>
                  </label>
                  <label>Removed at <input name="removed_at" type="datetime-local" required></label>
                  <button type="submit" class="primary">Record removal</button>
                  <span class="form-msg"></span>
                </form>` : ""}
              ${part.removal && part.removal.state === "removed" && !part.removal.lapsed && (isAdmin || (part.clearance && part.clearance.given_by === me.user_id)) ? `<button type="button" class="signoff-removal" data-id="${esc(part.removal.removal_id)}">Sign off removal</button><span class="form-msg inline-msg" data-removal-msg="${esc(part.removal.removal_id)}"></span>` : ""}
              ${part.removal && (part.removal.state !== "signed_off" || canQuality) ? `
              <form class="inline-form removal-correction-form" data-id="${esc(part.removal.removal_id)}">
                <label>Removal correction field
                  <select name="field"><option value="part_name">part_name</option><option value="removed_at">removed_at</option></select>
                </label>
                <label>Removal correction value <input name="new_value" required></label>
                <label>Removal correction reason <input name="reason" required></label>
                <button type="submit">Correct removal</button>
                <span class="form-msg"></span>
              </form>` : ""}
            </article>`).join("") || `<p class="empty">No formwork parts registered.</p>`}
        </div>
      </section>

      <section class="card">
        <h3>Evidence on this pour</h3>
        <form id="evidence-form" class="form-grid compact" enctype="multipart/form-data">
          <label>Evidence file <input name="file" type="file" required></label>
          <label>Evidence caption <input name="caption"></label>
          <div class="form-actions"><button type="submit">Upload evidence</button></div>
          <div class="form-msg"></div>
        </form>
        <div id="pour-evidence-list" class="list"><p class="empty">Loading evidence…</p></div>
      </section>

      ${canCorrectClosed || !closed ? `
      <section class="card">
        <h3>Correct pour</h3>
        ${closed ? `<p class="muted">This pour is closed. ${canCorrectClosed ? "As a quality engineer or administrator you may correct a value with a reason." : "Only a quality engineer or administrator may correct a closed pour."}</p>` : ""}
        ${(!closed || canCorrectClosed) ? `
        <form id="pour-correction-form" class="form-grid">
          <label>Pour correction field
            <select name="field">${["reference", "area_element", "planned_date", "mix_grade", "expected_volume_m3", "temp_min_c", "temp_max_c", "temp_exceed_minutes", "curing_period_days", "volume_placed_m3", "placement_method", "docket_numbers", "placement_started_at", "placement_ended_at"].map((f) => `<option value="${f}">${f}</option>`).join("")}</select>
          </label>
          <label>Pour correction value <input name="new_value" required></label>
          <label>Pour correction reason <input name="reason" required></label>
          <div class="form-actions"><button type="submit">Correct pour</button></div>
          <div class="form-msg"></div>
        </form>` : ""}
      </section>` : ""}

      ${canQuality ? `<section class="card"><button type="button" id="pour-history-btn">Show pour history</button><div id="pour-history"></div></section>` : ""}
    `;

    el("back-pours").onclick = () => { state.view = "pours"; state.pourId = null; renderView(); };
    const signBtn = el("signoff-pour");
    if (signBtn) signBtn.onclick = async () => {
      try {
        const res = await api("POST", "/pours/" + p.pour_id + "/signoff", {});
        toast(res.solo_actor ? "Signed off by the solo supervisor." : "Pour signed off.");
        renderView();
      } catch (err) { setText("#pour-action-msg", err.message); }
    };
    const removePourBtn = el("remove-pour-btn");
    if (removePourBtn) removePourBtn.onclick = async () => {
      try { await api("DELETE", "/pours/" + p.pour_id); state.view = "pours"; state.pourId = null; renderView(); }
      catch (err) { setText("#pour-action-msg", err.message); }
    };
    const callForm = el("calloff-form");
    if (callForm) callForm.onsubmit = async (ev) => {
      ev.preventDefault();
      try {
        await api("POST", "/pours/" + p.pour_id + "/call-off", { reason: callForm.reason.value.trim() });
        renderView();
      } catch (err) { formMsg(callForm, err.message, false); }
    };
    const reqForm = el("raise-request-form");
    if (reqForm) reqForm.onsubmit = async (ev) => {
      ev.preventDefault();
      try {
        await api("POST", "/pours/" + p.pour_id + "/inspection-requests", {
          area_element: reqForm.area_element.value.trim(),
          needed_at: reqForm.needed_at.value,
          checks_description: reqForm.checks_description.value.trim(),
        });
        renderView();
      } catch (err) { formMsg(reqForm, err.message, false); }
    };
    const placeForm = el("placement-form");
    if (placeForm) placeForm.onsubmit = async (ev) => {
      ev.preventDefault();
      const body = {
        mix_grade: placeForm.mix_grade.value.trim(),
        volume_placed_m3: placeForm.volume_placed_m3.value,
        placement_method: placeForm.placement_method.value.trim(),
        docket_numbers: placeForm.docket_numbers.value.trim(),
      };
      if (placeForm.placement_started_at.value) body.placement_started_at = placeForm.placement_started_at.value;
      if (placeForm.placement_ended_at.value) body.placement_ended_at = placeForm.placement_ended_at.value;
      try { await api("POST", "/pours/" + p.pour_id + "/placement", body); renderView(); }
      catch (err) { formMsg(placeForm, err.message, false); }
    };
    const readForm = el("reading-form");
    if (readForm) readForm.onsubmit = async (ev) => {
      ev.preventDefault();
      try {
        const res = await api("POST", "/pours/" + p.pour_id + "/temperature-readings", {
          taken_at: readForm.taken_at.value, position: readForm.position.value,
          concrete_temp_c: readForm.concrete_temp_c.value, ambient_temp_c: readForm.ambient_temp_c.value,
        });
        toast(res.message || "Reading recorded.");
        renderView();
      } catch (err) { formMsg(readForm, err.message, false); }
    };
    const castForm = el("cast-form");
    if (castForm) castForm.onsubmit = async (ev) => {
      ev.preventDefault();
      const ages = castForm.break_ages.value.split(",").map((x) => x.trim()).filter(Boolean).map((x) => Number(x));
      try {
        await api("POST", "/pours/" + p.pour_id + "/cylinder-tests", {
          cast_date: castForm.cast_date.value, specimen_count: Number(castForm.specimen_count.value),
          specimen_id: castForm.specimen_id.value.trim(), break_ages: ages,
          specified_strength_mpa: castForm.specified_strength_mpa.value, diameter_mm: castForm.diameter_mm.value,
        });
        renderView();
      } catch (err) { formMsg(castForm, err.message, false); }
    };
    const ncrForm = el("raise-ncr-form");
    if (ncrForm) ncrForm.onsubmit = async (ev) => {
      ev.preventDefault();
      const body = {
        pour_id: p.pour_id, description: ncrForm.description.value.trim(),
        location: ncrForm.location.value.trim(), found_at: ncrForm.found_at.value,
      };
      if (ncrForm.prior_ncr_reference.value.trim()) body.prior_ncr_reference = ncrForm.prior_ncr_reference.value.trim();
      try { await api("POST", "/non-conformances", body); renderView(); }
      catch (err) { formMsg(ncrForm, err.message, false); }
    };
    const partForm = el("add-part-form");
    if (partForm) partForm.onsubmit = async (ev) => {
      ev.preventDefault();
      try { await api("POST", "/pours/" + p.pour_id + "/formwork-parts", { part_name: partForm.part_name.value.trim() }); renderView(); }
      catch (err) { formMsg(partForm, err.message, false); }
    };
    const corr = el("pour-correction-form");
    if (corr) corr.onsubmit = async (ev) => {
      ev.preventDefault();
      try {
        const res = await api("POST", "/pours/" + p.pour_id + "/corrections", {
          field: corr.field.value, new_value: corr.new_value.value, reason: corr.reason.value.trim(),
        });
        toast(res.signoff_lapsed ? "Corrected; sign-off is now lapsed." : "Pour corrected.");
        renderView();
      } catch (err) { formMsg(corr, err.message, false); }
    };
    const evForm = el("evidence-form");
    if (evForm) evForm.onsubmit = async (ev) => {
      ev.preventDefault();
      const fd = new FormData();
      const fileInput = evForm.querySelector('input[type="file"]');
      if (!fileInput.files.length) { formMsg(evForm, "file: choose a file", false); return; }
      fd.append("file", fileInput.files[0]);
      fd.append("caption", evForm.caption.value || "");
      try {
        const res = await api("POST", "/pours/" + p.pour_id + "/evidence", fd);
        formMsg(evForm, "Uploaded " + res.filename + " (" + res.content_type + ")", true);
        await loadPourEvidence(p.reference);
      } catch (err) { formMsg(evForm, err.message, false); }
    };
    await loadPourEvidence(p.reference);

    // reading corrections
    app.querySelectorAll(".correction-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        try {
          await api("POST", "/temperature-readings/" + form.dataset.id + "/corrections", {
            field: form.field.value, new_value: form.new_value.value, reason: form.reason.value.trim(),
          });
          renderView();
        } catch (err) { formMsg(form, err.message, false); }
      };
    });
    app.querySelectorAll(".break-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        try {
          const res = await api("POST", "/cylinder-tests/" + form.dataset.id + "/break-results", {
            broken_on: form.broken_on.value, specimen_id: form.specimen_id.value.trim(),
            load_kn: form.load_kn.value, crushed_by: form.crushed_by.value.trim(),
          });
          toast(res.passed ? "Break result entered: passed." : "Break result entered: failed and a non-conformance was raised.");
          renderView();
        } catch (err) { formMsg(form, err.message, false); }
      };
    });
    app.querySelectorAll(".writeoff-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        try {
          await api("POST", "/cylinder-tests/" + form.dataset.id + "/write-off", { reason: form.reason.value.trim() });
          renderView();
        } catch (err) { formMsg(form, err.message, false); }
      };
    });
    app.querySelectorAll(".test-correction-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        try {
          const res = await api("POST", "/cylinder-tests/" + form.dataset.id + "/corrections", {
            field: form.field.value, new_value: form.new_value.value, reason: form.reason.value.trim(),
          });
          toast(res.lapsed_clearance_ids && res.lapsed_clearance_ids.length ? "Corrected; a clearance lapsed." : "Test corrected.");
          renderView();
        } catch (err) { formMsg(form, err.message, false); }
      };
    });
    app.querySelectorAll(".clearance-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        const body = { evidence_type: form.evidence_type.value };
        if (form.cylinder_test_id.value) body.cylinder_test_id = Number(form.cylinder_test_id.value);
        try { await api("POST", "/formwork-parts/" + form.dataset.id + "/clearances", body); renderView(); }
        catch (err) { formMsg(form, err.message, false); }
      };
    });
    app.querySelectorAll(".removal-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        try {
          await api("POST", "/formwork-parts/" + form.dataset.id + "/removals", {
            clearance_id: Number(form.clearance_id.value), removed_at: form.removed_at.value,
          });
          renderView();
        } catch (err) { formMsg(form, err.message, false); }
      };
    });
    app.querySelectorAll(".signoff-removal").forEach((btn) => {
      btn.onclick = async () => {
        try { await api("POST", "/formwork-removals/" + btn.dataset.id + "/signoff", {}); renderView(); }
        catch (err) {
          const msg = app.querySelector('[data-removal-msg="' + btn.dataset.id + '"]');
          if (msg) { msg.textContent = err.message; msg.className = "form-msg inline-msg err"; }
          else toast(err.message);
        }
      };
    });
    app.querySelectorAll(".removal-correction-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        try {
          await api("POST", "/formwork-removals/" + form.dataset.id + "/corrections", {
            field: form.field.value, new_value: form.new_value.value, reason: form.reason.value.trim(),
          });
          renderView();
        } catch (err) { formMsg(form, err.message, false); }
      };
    });
    const histBtn = el("pour-history-btn");
    if (histBtn) histBtn.onclick = async () => {
      try {
        const data = await api("GET", "/pours/" + p.pour_id + "/history");
        el("pour-history").innerHTML = renderHistory(data.entries || []);
      } catch (err) { el("pour-history").innerHTML = `<p class="error-text">${esc(err.message)}</p>`; }
    };
  }

  async function loadPourEvidence(reference) {
    const box = el("pour-evidence-list");
    if (!box) return;
    try {
      const data = await api("GET", "/evidence?record_type=pour&record_reference=" + encodeURIComponent(reference));
      if (!data.files || !data.files.length) { box.innerHTML = `<p class="empty">No evidence files attached.</p>`; return; }
      box.innerHTML = data.files.map((f) => evidenceCard(f)).join("");
      attachEvidenceHandlers(box);
    } catch (err) { box.innerHTML = `<p class="error-text">${esc(err.message)}</p>`; }
  }

  function evidenceCard(f) {
    return `
      <article class="row-card evidence-card" data-file-id="${esc(f.file_id)}">
        <div><strong>${esc(f.filename)}</strong> · ${esc(f.content_type)} · ${esc(f.state)}${f.closed ? " · closed" : ""}</div>
        <div class="muted">Record ${esc(f.record_type)} ${esc(f.record_reference)} · sent by ${esc(f.uploaded_by)} at ${show(f.uploaded_at)} · sha256 ${esc((f.sha256 || "").slice(0, 16))}…</div>
        <div class="muted">${f.inline ? "shown inline (safe image)" : "download only (nosniff)"}${f.used_before ? ' <span class="warn-tag">used before</span>' : ""}${f.out_of_date ? ' <span class="warn-tag">out of date</span>' : ""}</div>
        <div class="button-row">
          <button type="button" class="view-file" data-id="${esc(f.file_id)}">View file</button>
          ${canWithdrawEvidence() && f.state === "active" ? `
            <form class="inline-form withdraw-form" data-id="${esc(f.file_id)}">
              <label>Withdraw reason <input name="reason" required></label>
              <button type="submit">Withdraw file</button>
              <span class="form-msg"></span>
            </form>` : ""}
        </div>
        <div class="file-preview" data-preview="${esc(f.file_id)}"></div>
      </article>`;
  }

  function canWithdrawEvidence() {
    const role = (state.me || {}).role || "";
    return role === "quality_engineer" || role === "administrator";
  }

  function attachEvidenceHandlers(root) {
    root.querySelectorAll(".view-file").forEach((btn) => {
      btn.onclick = async () => {
        const box = root.querySelector('[data-preview="' + btn.dataset.id + '"]');
        try {
          const data = await api("GET", "/evidence/" + btn.dataset.id + "/content");
          const odd = (data.odd || []).join(", ");
          let html = `<div class="muted">${esc(data.filename)} · ${esc(data.content_type)} · ${esc(data.disposition)} · sent by ${esc(data.uploaded_by)} at ${show(data.uploaded_at)} · record ${esc(data.record_type)} ${esc(data.record_reference)}${odd ? " · odd: " + esc(odd) : ""}</div>`;
          if (data.disposition === "inline" && (data.content_type || "").startsWith("image/")) {
            html += `<img class="evidence-img" alt="${esc(data.filename)}" src="data:${esc(data.content_type)};base64,${esc(data.content_base64)}">`;
          } else {
            html += `<a download="${esc(data.filename)}" href="data:application/octet-stream;base64,${esc(data.content_base64)}">Download ${esc(data.filename)}</a>`;
          }
          box.innerHTML = html;
        } catch (err) { box.innerHTML = `<p class="error-text">${esc(err.message)}</p>`; }
      };
    });
    root.querySelectorAll(".withdraw-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        try {
          await api("POST", "/evidence/" + form.dataset.id + "/withdraw", { reason: form.reason.value.trim() });
          renderView();
        } catch (err) { formMsg(form, err.message, false); }
      };
    });
  }

  function renderHistory(entries) {
    if (!entries || !entries.length) return `<p class="empty">No audit entries yet.</p>`;
    return `<div class="list">${entries.map((e) => `<article class="row-card"><div><strong>${esc(e.action)}</strong> · by ${esc(e.principal_id || "")} · ${show(e.happened_at)}</div><div class="muted">${esc(jSON(e.details))}</div></article>`).join("")}</div>`;
  }
  function jSON(v) { try { return JSON.stringify(v); } catch (e) { return String(v); } }

  // ---------------------------------------------------------------- inspections

  async function renderInspections() {
    const f = state.requestFilters;
    const qs = new URLSearchParams();
    Object.keys(f).forEach((k) => { if (f[k] !== undefined && f[k] !== "") qs.set(k, f[k]); });
    const data = await api("GET", "/inspection-requests" + (qs.toString() ? "?" + qs.toString() : ""));
    const me = state.me || {};
    const role = me.role || "";
    const isAdminRole = role === "administrator";
    const canAnswer = role === "inspector" || role === "administrator";
    const canDecidedCorrect = role === "quality_engineer" || role === "administrator";
    const app = el("app");
    app.innerHTML = `
      <section class="card">
        <h2>Filter inspection requests</h2>
        <form id="request-filter-form" class="form-grid compact">
          <label>Request filter state
            <select name="state"><option value="">any</option>${["requested", "approved", "refused", "withdrawn"].map((s) => `<option value="${s}" ${f.state === s ? "selected" : ""}>${s}</option>`).join("")}</select>
          </label>
          <label>Request filter overdue
            <select name="overdue"><option value="">any</option><option value="true" ${f.overdue === "true" ? "selected" : ""}>overdue</option><option value="false" ${f.overdue === "false" ? "selected" : ""}>not overdue</option></select>
          </label>
          <label>Request filter area <input name="area" value="${esc(f.area || "")}"></label>
          <label>Request filter from date <input name="from_date" type="date" value="${esc(f.from_date || "")}"></label>
          <label>Request filter to date <input name="to_date" type="date" value="${esc(f.to_date || "")}"></label>
          <label>Request filter reference <input name="reference" value="${esc(f.reference || "")}"></label>
          <div class="form-actions"><button type="submit">Filter requests</button></div>
        </form>
      </section>
      <section class="card">
        <h2>Inspection requests <span class="count-pill">${data.count}</span></h2>
        <div class="list">
          ${(data.requests || []).map((r) => `
            <article class="row-card">
              <div><strong>Request ${esc(r.request_id)}</strong> · pour <strong>${esc(r.pour_reference || "")}</strong> · ${esc(r.state)}${r.overdue ? ' <span class="warn-tag">overdue</span>' : ""}${r.closed ? ' <span class="closed-tag">closed</span>' : ""}</div>
              <div class="muted">${esc(r.area_element)} · needed ${show(r.needed_at)} · ${esc(r.checks_description)}</div>
              <div class="muted">Raised ${show(r.requested_at)} · ${r.answered_by ? "answered " + show(r.answered_at) : "not answered"}${r.refusal_reason ? " · refusal: " + esc(r.refusal_reason) : ""}${r.solo_actor ? " · solo actor" : ""}</div>
              ${r.state === "requested" && canAnswer ? `
                <form class="inline-form answer-form" data-id="${esc(r.request_id)}">
                  <label>Refusal reason <input name="refusal_reason"></label>
                  <button type="submit" name="decision" value="approved" class="primary">Approve</button>
                  <button type="submit" name="decision" value="refused">Refuse</button>
                  <span class="form-msg"></span>
                </form>` : ""}
              ${r.state === "requested" && (r.requested_by === me.user_id || isAdminRole) ? `
                <form class="inline-form withdraw-request-form" data-id="${esc(r.request_id)}">
                  <label>Withdrawal reason <input name="reason" required></label>
                  <button type="submit">Withdraw request</button>
                  <span class="form-msg"></span>
                </form>` : ""}
              ${r.state === "requested" || canDecidedCorrect ? `
                <form class="inline-form request-correction-form" data-id="${esc(r.request_id)}">
                  <label>Request correction field
                    <select name="field"><option value="area_element">area_element</option><option value="needed_at">needed_at</option><option value="checks_description">checks_description</option><option value="refusal_reason">refusal_reason</option></select>
                  </label>
                  <label>Request correction value <input name="new_value" required></label>
                  <label>Request correction reason <input name="reason" required></label>
                  <button type="submit">Correct request</button>
                  <span class="form-msg"></span>
                </form>` : ""}
              <form class="inline-form request-evidence-form" data-id="${esc(r.request_id)}" data-ref="${esc(r.pour_reference || "")}">
                <label>Request evidence file <input name="file" type="file" required></label>
                <label>Request evidence caption <input name="caption"></label>
                <button type="submit">Upload request evidence</button>
                <button type="button" class="show-evidence-btn" data-type="inspection_request" data-ref="${esc(r.pour_reference || "")}">Show request evidence</button>
                <span class="form-msg"></span>
              </form>
              <div class="list evidence-box" data-evidence-box="ir-${esc(r.request_id)}"></div>
              ${canDecidedCorrect ? `<button type="button" class="request-history" data-id="${esc(r.request_id)}">Show request history</button><div class="history-box" data-history="${esc(r.request_id)}"></div>` : ""}
            </article>`).join("") || `<p class="empty">No inspection requests match.</p>`}
        </div>
      </section>`;
    el("request-filter-form").onsubmit = (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      state.requestFilters = {};
      fd.forEach((v, k) => { if (v !== "") state.requestFilters[k] = v.toString(); });
      renderView();
    };
    app.querySelectorAll(".answer-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        const submitter = ev.submitter || form.querySelector("button[type=submit]");
        const decision = submitter && submitter.value ? submitter.value : "approved";
        const body = { decision };
        if (decision === "refused") body.refusal_reason = form.refusal_reason.value.trim();
        try { await api("POST", "/inspection-requests/" + form.dataset.id + "/answer", body); renderView(); }
        catch (err) { formMsg(form, err.message, false); }
      };
    });
    app.querySelectorAll(".withdraw-request-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        try { await api("POST", "/inspection-requests/" + form.dataset.id + "/withdraw", { reason: form.reason.value.trim() }); renderView(); }
        catch (err) { formMsg(form, err.message, false); }
      };
    });
    app.querySelectorAll(".request-correction-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        try {
          await api("POST", "/inspection-requests/" + form.dataset.id + "/corrections", {
            field: form.field.value, new_value: form.new_value.value, reason: form.reason.value.trim(),
          });
          renderView();
        } catch (err) { formMsg(form, err.message, false); }
      };
    });
    app.querySelectorAll(".request-evidence-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        const fd = new FormData();
        const fileInput = form.querySelector('input[type="file"]');
        if (!fileInput.files.length) { formMsg(form, "file: choose a file", false); return; }
        fd.append("file", fileInput.files[0]); fd.append("caption", form.caption.value || "");
        try { await api("POST", "/inspection-requests/" + form.dataset.id + "/evidence", fd); formMsg(form, "Uploaded.", true); }
        catch (err) { formMsg(form, err.message, false); }
      };
    });
    app.querySelectorAll(".show-evidence-btn").forEach((btn) => {
      btn.onclick = async () => {
        const card = btn.closest(".row-card");
        const box = card.querySelector(".evidence-box");
        try {
          const data = await api("GET", "/evidence?record_type=" + btn.dataset.type + "&record_reference=" + encodeURIComponent(btn.dataset.ref));
          box.innerHTML = (data.files || []).map((f) => evidenceCard(f)).join("") || '<p class="empty">No evidence files attached.</p>';
          attachEvidenceHandlers(box);
        } catch (err) { box.innerHTML = `<p class="error-text">${esc(err.message)}</p>`; }
      };
    });
    app.querySelectorAll(".request-history").forEach((btn) => {
      btn.onclick = async () => {
        try {
          const hist = await api("GET", "/inspection-requests/" + btn.dataset.id + "/history");
          app.querySelector('[data-history="' + btn.dataset.id + '"]').innerHTML = renderHistory(hist.entries || []);
        } catch (err) { toast(err.message); }
      };
    });
  }

  // ---------------------------------------------------------------- cylinders

  async function renderCylinders() {
    const f = state.testFilters;
    const qs = new URLSearchParams();
    Object.keys(f).forEach((k) => { if (f[k]) qs.set(k, f[k]); });
    const data = await api("GET", "/cylinder-tests" + (qs.toString() ? "?" + qs.toString() : ""));
    const role = (state.me || {}).role || "";
    const canQuality = role === "quality_engineer" || role === "administrator";
    const canCorr = role === "site_engineer" || role === "quality_engineer" || role === "administrator";
    const app = el("app");
    app.innerHTML = `
      <section class="card">
        <h2>Filter cylinder tests</h2>
        <form id="test-filter-form" class="form-grid compact">
          <label>Test filter state
            <select name="state"><option value="">any</option>${["cast", "awaited", "broken", "written_off"].map((s) => `<option value="${s}" ${f.state === s ? "selected" : ""}>${s}</option>`).join("")}</select>
          </label>
          <label>Test filter area <input name="area" value="${esc(f.area || "")}"></label>
          <label>Test filter from date <input name="from_date" type="date" value="${esc(f.from_date || "")}"></label>
          <label>Test filter to date <input name="to_date" type="date" value="${esc(f.to_date || "")}"></label>
          <label>Test filter reference <input name="reference" value="${esc(f.reference || "")}"></label>
          <div class="form-actions"><button type="submit">Filter tests</button></div>
        </form>
      </section>
      <section class="card">
        <h2>Cylinder tests <span class="count-pill">${data.count}</span></h2>
        <div class="list">
          ${(data.tests || []).map((t) => `
            <article class="row-card">
              <div><strong>${esc(t.pour_reference || "")}</strong> · ${esc(t.specimen_id)} · ${esc(t.break_age_days)} days · ${esc(t.state)}${t.overdue ? ' <span class="warn-tag">overdue</span>' : ""}${t.failed ? ' <span class="warn-tag">failed</span>' : ""}${t.closed ? ' <span class="closed-tag">closed</span>' : ""}</div>
              <div class="muted">Cast ${show(t.cast_date)} · due ${show(t.due_date)} · specified ${show(t.specified_strength_mpa)} MPa${t.broken_on ? " · broken " + show(t.broken_on) : ""}${t.strength_mpa !== null && t.strength_mpa !== undefined ? " · " + show(t.strength_mpa) + " MPa (" + (t.passed ? "passed" : "failed") + ")" : ""}</div>
              ${t.state === "awaited" ? `
                <form class="inline-form break-form" data-id="${esc(t.test_id)}">
                  <label>Broken on <input name="broken_on" type="date" required></label>
                  <label>Break specimen ID <input name="specimen_id" value="${esc(t.specimen_id || "")}" required></label>
                  <label>Load kN <input name="load_kn" type="number" step="0.01" min="0.01" required></label>
                  <label>Crushed by <input name="crushed_by" required></label>
                  <button type="submit" class="primary">Save break result</button>
                  <span class="form-msg"></span>
                </form>` : ""}
              ${t.state === "awaited" && canQuality ? `
                <form class="inline-form writeoff-form" data-id="${esc(t.test_id)}">
                  <label>Write-off reason <input name="reason" required></label>
                  <button type="submit">Write off test</button>
                  <span class="form-msg"></span>
                </form>` : ""}
              ${canCorr ? `
                <form class="inline-form test-correction-form" data-id="${esc(t.test_id)}">
                  <label>Test correction field
                    <select name="field"><option value="load_kn">load_kn</option><option value="diameter_mm">diameter_mm</option><option value="specified_strength_mpa">specified_strength_mpa</option><option value="cast_date">cast_date</option><option value="broken_on">broken_on</option><option value="crushed_by">crushed_by</option><option value="specimen_id">specimen_id</option></select>
                  </label>
                  <label>Test correction value <input name="new_value" required></label>
                  <label>Test correction reason <input name="reason" required></label>
                  <button type="submit">Correct test</button>
                  <span class="form-msg"></span>
                </form>` : ""}
              <form class="inline-form test-evidence-form" data-id="${esc(t.test_id)}">
                <label>Test evidence file <input name="file" type="file" required></label>
                <label>Test evidence caption <input name="caption"></label>
                <button type="submit">Upload test evidence</button>
                <button type="button" class="show-evidence-btn" data-type="cylinder_test" data-ref="${esc(t.pour_reference || "")}">Show test evidence</button>
                <span class="form-msg"></span>
              </form>
              <div class="list evidence-box"></div>
              ${canQuality ? `<button type="button" class="test-history" data-id="${esc(t.test_id)}">Show test history</button><div class="history-box" data-history="t${esc(t.test_id)}"></div>` : ""}
            </article>`).join("") || `<p class="empty">No cylinder tests match.</p>`}
        </div>
      </section>`;
    el("test-filter-form").onsubmit = (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      state.testFilters = {};
      fd.forEach((v, k) => { if (v) state.testFilters[k] = v.toString(); });
      renderView();
    };
    app.querySelectorAll(".break-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        try {
          const res = await api("POST", "/cylinder-tests/" + form.dataset.id + "/break-results", {
            broken_on: form.broken_on.value, specimen_id: form.specimen_id.value.trim(),
            load_kn: form.load_kn.value, crushed_by: form.crushed_by.value.trim(),
          });
          toast(res.passed ? "Break result entered: passed." : "Break result entered: failed; a non-conformance was raised.");
          renderView();
        } catch (err) { formMsg(form, err.message, false); }
      };
    });
    app.querySelectorAll(".writeoff-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        try { await api("POST", "/cylinder-tests/" + form.dataset.id + "/write-off", { reason: form.reason.value.trim() }); renderView(); }
        catch (err) { formMsg(form, err.message, false); }
      };
    });
    app.querySelectorAll(".test-correction-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        try {
          const res = await api("POST", "/cylinder-tests/" + form.dataset.id + "/corrections", {
            field: form.field.value, new_value: form.new_value.value, reason: form.reason.value.trim(),
          });
          toast(res.lapsed_clearance_ids && res.lapsed_clearance_ids.length ? "Corrected; a clearance lapsed." : "Test corrected.");
          renderView();
        } catch (err) { formMsg(form, err.message, false); }
      };
    });
    app.querySelectorAll(".test-evidence-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        const fd = new FormData();
        const fileInput = form.querySelector('input[type="file"]');
        if (!fileInput.files.length) { formMsg(form, "file: choose a file", false); return; }
        fd.append("file", fileInput.files[0]); fd.append("caption", form.caption.value || "");
        try { await api("POST", "/cylinder-tests/" + form.dataset.id + "/evidence", fd); formMsg(form, "Uploaded.", true); }
        catch (err) { formMsg(form, err.message, false); }
      };
    });
    app.querySelectorAll(".show-evidence-btn").forEach((btn) => {
      btn.onclick = async () => {
        const card = btn.closest(".row-card");
        const box = card.querySelector(".evidence-box");
        try {
          const data = await api("GET", "/evidence?record_type=" + btn.dataset.type + "&record_reference=" + encodeURIComponent(btn.dataset.ref));
          box.innerHTML = (data.files || []).map((f) => evidenceCard(f)).join("") || '<p class="empty">No evidence files attached.</p>';
          attachEvidenceHandlers(box);
        } catch (err) { box.innerHTML = `<p class="error-text">${esc(err.message)}</p>`; }
      };
    });
    app.querySelectorAll(".test-history").forEach((btn) => {
      btn.onclick = async () => {
        try {
          const hist = await api("GET", "/cylinder-tests/" + btn.dataset.id + "/history");
          app.querySelector('[data-history="t' + btn.dataset.id + '"]').innerHTML = renderHistory(hist.entries || []);
        } catch (err) { toast(err.message); }
      };
    });
  }

  // ---------------------------------------------------------------- non-conformances

  async function renderNcrs() {
    const f = state.ncrFilters;
    const qs = new URLSearchParams();
    Object.keys(f).forEach((k) => { if (f[k]) qs.set(k, f[k]); });
    const data = await api("GET", "/non-conformances" + (qs.toString() ? "?" + qs.toString() : ""));
    const me = state.me || {};
    const role = me.role || "";
    const canAction = role === "quality_engineer" || role === "administrator";
    const canAccept = canAction;
    const canClosedCorrect = canAction;
    const app = el("app");
    const ncrs = data.non_conformances || [];
    const evidenceByRef = {};
    for (const n of ncrs) {
      if (n.state === "action_agreed") {
        try {
          const ev = await api("GET", "/evidence?record_type=non_conformance&record_reference=" + encodeURIComponent(n.reference));
          evidenceByRef[n.reference] = ev.files || [];
        } catch (e) { evidenceByRef[n.reference] = []; }
      }
    }
    app.innerHTML = `
      <section class="card">
        <h2>Filter non-conformances</h2>
        <form id="ncr-filter-form" class="form-grid compact">
          <label>Non-conformance filter state
            <select name="state"><option value="">any</option>${["raised", "action_agreed", "closed", "accepted"].map((s) => `<option value="${s}" ${f.state === s ? "selected" : ""}>${s}</option>`).join("")}</select>
          </label>
          <label>Non-conformance filter area <input name="area" value="${esc(f.area || "")}"></label>
          <label>Non-conformance filter from date <input name="from_date" type="date" value="${esc(f.from_date || "")}"></label>
          <label>Non-conformance filter to date <input name="to_date" type="date" value="${esc(f.to_date || "")}"></label>
          <label>Non-conformance filter reference <input name="reference" value="${esc(f.reference || "")}"></label>
          <div class="form-actions"><button type="submit">Filter non-conformances</button></div>
        </form>
      </section>
      <section class="card">
        <h2>Non-conformances <span class="count-pill">${data.count}</span></h2>
        <div class="list">
          ${ncrs.map((n) => `
            <article class="row-card ncr-card" data-ncr-id="${esc(n.ncr_id)}" data-ncr-ref="${esc(n.reference)}">
              <div><strong>${esc(n.reference)}</strong> · pour ${esc(n.pour_reference || "")} · ${esc(n.state)}${n.open ? ' <span class="warn-tag">open</span>' : ' <span class="closed-tag">closed</span>'}</div>
              <div class="muted">${esc(n.description)} · ${esc(n.location)} · found ${show(n.found_at)}${n.prior_ncr_reference ? " · prior " + esc(n.prior_ncr_reference) : ""}</div>
              <div class="muted">${n.corrective_action ? "Action: " + esc(n.corrective_action) + " · " : ""}${n.action_taken ? "Taken: " + esc(n.action_taken) + " · " : ""}${n.closed_by ? "Closed by " + esc(n.closed_by) : ""}${n.accepted_by ? "Accepted by " + esc(n.accepted_by) + ": " + esc(n.acceptance_reason) : ""}</div>
              ${n.state === "raised" && canAction ? `
                <form class="inline-form action-form" data-id="${esc(n.ncr_id)}">
                  <label>Corrective action <input name="corrective_action" required></label>
                  <label>Assigned to
                    <select name="assigned_to_id" required>
                      ${state.users.map((u) => `<option value="${esc(u.user_id)}">${esc(u.name)} (${esc(u.role)})</option>`).join("")}
                    </select>
                  </label>
                  <button type="submit" class="primary">Agree action</button>
                  <span class="form-msg"></span>
                </form>` : ""}
              ${n.state === "action_agreed" ? `
                <form class="inline-form ncr-evidence-form" data-id="${esc(n.ncr_id)}">
                  <label>Close-out photo file <input name="file" type="file" required></label>
                  <label>Close-out photo caption <input name="caption"></label>
                  <button type="submit">Upload photo</button>
                  <span class="form-msg"></span>
                </form>
                <div class="ncr-evidence-list list" data-ncr-evidence="${esc(n.reference)}">${(evidenceByRef[n.reference] || []).map((f) => evidenceCard(f)).join("")}</div>
                <form class="inline-form close-ncr-form" data-id="${esc(n.ncr_id)}">
                  <label>Close-out photo
                    <select name="photo_evidence_id" class="photo-select" data-ref="${esc(n.reference)}" required>
                      <option value="">choose an active photo</option>
                      ${(evidenceByRef[n.reference] || []).filter((f) => f.state === "active" && (f.content_type || "").startsWith("image/")).map((f) => `<option value="${esc(f.file_id)}">${esc(f.filename)} (${esc(f.content_type)})</option>`).join("")}
                    </select>
                  </label>
                  <label>Action taken <input name="action_taken" required></label>
                  <label>Close note <input name="close_note" required></label>
                  <button type="submit" class="primary">Close non-conformance</button>
                  <span class="form-msg"></span>
                </form>
                ${canAccept ? `
                <form class="inline-form accept-form" data-id="${esc(n.ncr_id)}">
                  <label>Acceptance reason <input name="acceptance_reason" required></label>
                  <button type="submit">Accept non-conformance</button>
                  <span class="form-msg"></span>
                </form>` : ""}` : ""}
              ${(n.open || canClosedCorrect) ? `
                <form class="inline-form ncr-correction-form" data-id="${esc(n.ncr_id)}">
                  <label>Non-conformance correction field
                    <select name="field">${["description", "location", "found_at", "prior_ncr_reference", "corrective_action", "action_taken", "close_note", "acceptance_reason"].map((f) => `<option value="${f}">${f}</option>`).join("")}</select>
                  </label>
                  <label>Non-conformance correction value <input name="new_value" required></label>
                  <label>Non-conformance correction reason <input name="reason" required></label>
                  <button type="submit">Correct non-conformance</button>
                  <span class="form-msg"></span>
                </form>` : ""}
              ${canAction ? `<button type="button" class="ncr-history" data-id="${esc(n.ncr_id)}">Show NCR history</button><div class="history-box" data-history="n${esc(n.ncr_id)}"></div>` : ""}
            </article>`).join("") || `<p class="empty">No non-conformances match.</p>`}
        </div>
      </section>`;
    el("ncr-filter-form").onsubmit = (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      state.ncrFilters = {};
      fd.forEach((v, k) => { if (v) state.ncrFilters[k] = v.toString(); });
      renderView();
    };
    app.querySelectorAll(".action-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        try {
          await api("POST", "/non-conformances/" + form.dataset.id + "/action", {
            corrective_action: form.corrective_action.value.trim(), assigned_to_id: form.assigned_to_id.value,
          });
          renderView();
        } catch (err) { formMsg(form, err.message, false); }
      };
    });
    app.querySelectorAll(".ncr-evidence-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        const fd = new FormData();
        const fileInput = form.querySelector('input[type="file"]');
        if (!fileInput.files.length) { formMsg(form, "file: choose a photo file", false); return; }
        fd.append("file", fileInput.files[0]);
        fd.append("caption", form.caption.value || "");
        try { await api("POST", "/non-conformances/" + form.dataset.id + "/evidence", fd); renderView(); }
        catch (err) { formMsg(form, err.message, false); }
      };
    });
    // Attach file viewers and withdraw forms to the preloaded NCR evidence lists.
    app.querySelectorAll(".ncr-evidence-list").forEach((box) => attachEvidenceHandlers(box));
    app.querySelectorAll(".close-ncr-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        try {
          const res = await api("POST", "/non-conformances/" + form.dataset.id + "/close", {
            action_taken: form.action_taken.value.trim(), close_note: form.close_note.value.trim(),
            photo_evidence_id: Number(form.photo_evidence_id.value),
          });
          toast(res.solo_actor ? "Closed by the solo closer." : "Non-conformance closed.");
          renderView();
        } catch (err) { formMsg(form, err.message, false); }
      };
    });
    app.querySelectorAll(".accept-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        try { await api("POST", "/non-conformances/" + form.dataset.id + "/accept", { acceptance_reason: form.acceptance_reason.value.trim() }); renderView(); }
        catch (err) { formMsg(form, err.message, false); }
      };
    });
    app.querySelectorAll(".ncr-correction-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        try {
          await api("POST", "/non-conformances/" + form.dataset.id + "/corrections", {
            field: form.field.value, new_value: form.new_value.value, reason: form.reason.value.trim(),
          });
          renderView();
        } catch (err) { formMsg(form, err.message, false); }
      };
    });
    app.querySelectorAll(".ncr-history").forEach((btn) => {
      btn.onclick = async () => {
        try {
          const hist = await api("GET", "/non-conformances/" + btn.dataset.id + "/history");
          app.querySelector('[data-history="n' + btn.dataset.id + '"]').innerHTML = renderHistory(hist.entries || []);
        } catch (err) { toast(err.message); }
      };
    });
  }

  // ---------------------------------------------------------------- exports

  async function renderExports() {
    const app = el("app");
    app.innerHTML = `
      <section class="card">
        <h2>Create export</h2>
        <p class="hint">Exports cover only your own site team, in the site time zone; closed records are shown as closed and corrected figures are the ones exported.</p>
        <form id="export-form" class="form-grid">
          <label>Export dataset
            <select name="dataset"><option value="pours">pours</option><option value="inspection_requests">inspection_requests</option><option value="cylinder_tests">cylinder_tests</option><option value="non_conformances">non_conformances</option></select>
          </label>
          <label>Export format
            <select name="format"><option value="csv">csv</option><option value="pdf">pdf</option><option value="xlsx">xlsx</option></select>
          </label>
          <label>Export from date <input name="from_date" type="date" required></label>
          <label>Export to date <input name="to_date" type="date" required></label>
          <label>Export area <input name="area"></label>
          <label>Export state
            <select name="state">
              <option value="">any</option>
              ${["planned", "inspection_requested", "inspected", "placed", "signed_off", "called_off", "requested", "approved", "refused", "withdrawn", "cast", "awaited", "broken", "written_off", "raised", "action_agreed", "closed", "accepted"].map((s) => `<option value="${s}">${s}</option>`).join("")}
            </select>
          </label>
          <label>Export reference <input name="reference"></label>
          <div class="form-actions"><button type="submit" class="primary">Create export</button></div>
          <div class="form-msg"></div>
        </form>
        <div id="export-result"></div>
      </section>`;
    el("export-form").onsubmit = async (ev) => {
      ev.preventDefault();
      const form = ev.target;
      const fd = new FormData(form);
      const body = {};
      fd.forEach((v, k) => { if (v !== "") body[k] = v.toString(); });
      try {
        const res = await api("POST", "/exports", body);
        state.lastExport = res;
        el("export-result").innerHTML = `
          <article class="row-card">
            <div><strong>${esc(res.filename)}</strong> · ${esc(res.format)} · ${show(res.row_count)} rows · sha256 ${esc(res.sha256)}</div>
            <button type="button" id="download-export">Download export</button>
          </article>`;
        el("download-export").onclick = async () => {
          try {
            const got = await api("GET", "/exports/" + res.export_id);
            const bytes = Uint8Array.from(atob(got.content_base64), (c) => c.charCodeAt(0));
            const blob = new Blob([bytes], { type: got.content_type });
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url; a.download = got.filename; document.body.appendChild(a); a.click();
            setTimeout(() => { URL.revokeObjectURL(url); a.remove(); }, 500);
            toast("Downloaded " + got.filename);
          } catch (err) { toast(err.message); }
        };
        formMsg(form, "Export created: " + res.filename, true);
      } catch (err) { formMsg(form, err.message, false); }
    };
  }

  // ---------------------------------------------------------------- assistant

  async function renderAssistant() {
    const app = el("app");
    app.innerHTML = `
      <section class="card">
        <h2>Question box</h2>
        <p class="hint">Answers come only from your own site team's records, with the record each figure came from, or the product says it does not know. General concrete arithmetic is shown as the product's own calculation.</p>
        <form id="ask-form" class="form-grid">
          <label>Question <input name="question" required placeholder="Which non-conformances are open?"></label>
          <div class="form-actions"><button type="submit" class="primary">Ask</button></div>
          <div class="form-msg"></div>
        </form>
        <div id="ask-result"></div>
      </section>`;
    const renderAnswer = (d) => {
      let html = `<article class="row-card"><div class="answer-text">${esc(d.answer)}</div>`;
      if (d.calculation) html += `<div class="muted">Product calculation, not a record: ${esc(d.calculation.formula)} = ${esc(d.calculation.result)} ${esc(d.calculation.unit)}</div>`;
      if (d.citations && d.citations.length) {
        html += `<div class="muted">Citations: ${d.citations.map((c) => `<span class="cite">${esc(c.reference)} (${esc(c.record_type)} #${esc(c.record_id)})</span>`).join(" ")}</div>`;
      }
      if (d.suggestions && d.suggestions.length) {
        html += `<div class="button-row">${d.suggestions.map((s) => `<button type="button" class="suggestion">${esc(s)}</button>`).join("")}</div>`;
      }
      html += `</article>`;
      el("ask-result").innerHTML = html;
      el("ask-result").querySelectorAll(".suggestion").forEach((b) => {
        b.onclick = () => { el("ask-form").question.value = b.textContent; el("ask-form").requestSubmit(); };
      });
    };
    el("ask-form").onsubmit = async (ev) => {
      ev.preventDefault();
      const form = ev.target;
      try {
        const d = await api("POST", "/assistant/ask", { question: form.question.value.trim() });
        renderAnswer(d);
      } catch (err) { formMsg(form, err.message, false); }
    };
    if (state.answer) renderAnswer(state.answer);
  }

  // ---------------------------------------------------------------- notifications

  async function renderNotifications() {
    const me = state.me || {};
    const role = me.role || "";
    const mine = await api("GET", "/notifications");
    // The preference chosen in this browser is remembered; the held address starts with alerts on.
    let emailOn = localStorage.getItem("con101_email_pref") !== "false";
    let teamNotices = null;
    if (role === "administrator") {
      try { teamNotices = await api("GET", "/notices"); } catch (e) { teamNotices = null; }
    }
    const app = el("app");
    app.innerHTML = `
      <section class="card">
        <h2>Alert preferences</h2>
        <p class="hint">Alerts go only to your held account address (${esc(me.email || "")}). No free address is accepted.</p>
        <form id="prefs-form" class="form-grid compact">
          <label class="check-label"><input name="email_enabled" type="checkbox" ${emailOn ? "checked" : ""}> Email alerts enabled</label>
          <div class="form-actions"><button type="submit">Save alert preferences</button></div>
          <div class="form-msg"></div>
        </form>
      </section>
      <section class="card">
        <h2>My notices <span class="count-pill">${mine.count}</span></h2>
        <div class="list">
          ${(mine.notices || []).map((n) => `
            <article class="row-card">
              <div><strong>${esc(n.subject || n.kind)}</strong> <span class="state-tag">${esc(n.state)}</span>${n.read ? ' <span class="closed-tag">read</span>' : ""}</div>
              <div class="muted">${esc(n.message)}</div>
              <div class="muted">${esc(n.kind)} · raised ${show(n.raised_at)}</div>
            </article>`).join("") || `<p class="empty">No notices yet.</p>`}
        </div>
      </section>
      ${role === "administrator" ? `
      <section class="card">
        <h2>Send a notice to the site team</h2>
        <form id="notice-form" class="form-grid">
          <label>Notice subject <input name="subject" required></label>
          <label>Notice message <input name="message" required></label>
          <div class="form-actions"><button type="submit" class="primary">Send notice</button></div>
          <div class="form-msg"></div>
        </form>
      </section>
      <section class="card">
        <h2>Team notices <span class="count-pill">${teamNotices ? teamNotices.count : 0}</span></h2>
        <div class="button-row"><button type="button" id="dispatch-btn">Retry open notices</button><span id="dispatch-msg" class="muted"></span></div>
        <div class="list">
          ${teamNotices ? (teamNotices.notices || []).map((n) => `
            <article class="row-card">
              <div><strong>${esc(n.subject || n.kind)}</strong> <span class="state-tag">${esc(n.state)}</span>${n.sent ? ' <span class="closed-tag">sent</span>' : ""}</div>
              <div class="muted">To ${esc(n.recipient_name || "")} &lt;${esc(n.recipient_email)}&gt; · ${esc(n.kind)} · raised ${show(n.created_at)}${n.sent_at ? " · sent " + show(n.sent_at) : ""}${n.error ? " · " + esc(n.error) : ""}</div>
            </article>`).join("") : `<p class="empty">Team notices are shown to administrators.</p>`}
        </div>
      </section>` : ""}`;
    el("prefs-form").onsubmit = async (ev) => {
      ev.preventDefault();
      const form = ev.target;
      try {
        const want = !!form.email_enabled.checked;
        const res = await api("PUT", "/notifications/preferences", { email_enabled: want });
        localStorage.setItem("con101_email_pref", want ? "true" : "false");
        formMsg(form, "Saved: e-mail alerts " + (want ? "on" : "off") + " for " + (res.addresses.email || (state.me || {}).email || ""), true);
      } catch (err) { formMsg(form, err.message, false); }
    };
    const noticeForm = el("notice-form");
    if (noticeForm) noticeForm.onsubmit = async (ev) => {
      ev.preventDefault();
      const form = ev.target;
      try {
        const res = await api("POST", "/notices", { subject: form.subject.value.trim(), message: form.message.value.trim() });
        formMsg(form, "Notice stored and queued for " + res.recipients + " people.", true);
        setTimeout(renderView, 800);
      } catch (err) { formMsg(form, err.message, false); }
    };
    const dispatchBtn = el("dispatch-btn");
    if (dispatchBtn) dispatchBtn.onclick = async () => {
      try {
        const res = await api("POST", "/notifications/dispatch", {});
        el("dispatch-msg").textContent = "sent " + res.sent + ", failed " + res.failed + ", unsure " + res.unsure;
        await renderView();
      } catch (err) { el("dispatch-msg").textContent = err.message; }
    };
  }

  // ---------------------------------------------------------------- people & site teams

  async function renderPeople() {
    const role = (state.me || {}).role || "";
    const isAdmin = role === "administrator";
    const me = state.me || {};
    await loadUsers();
    await loadTeams();
    const app = el("app");
    app.innerHTML = `
      <section class="card">
        <h2>Site teams</h2>
        <div class="list">
          ${state.teams.map((t) => `<article class="row-card"><div><strong>${esc(t.name)}</strong> · your role ${esc(t.role)}${String(t.site_team_id) === String(me.site_team_id) ? ' <span class="closed-tag">active</span>' : ""}</div></article>`).join("") || `<p class="empty">No site teams.</p>`}
        </div>
        ${isAdmin ? `
        <form id="new-team-form" class="form-grid">
          <h4>Open a new site team (installation administrator)</h4>
          <label>Site team name <input name="name" required></label>
          <label>Site team admin name <input name="admin_name" required></label>
          <label>Site team admin email <input name="admin_email" type="email" required></label>
          <label>Site team admin password <input name="admin_password" type="password" minlength="12" required></label>
          <div class="form-actions"><button type="submit">Open site team</button></div>
          <div class="form-msg"></div>
        </form>` : ""}
      </section>
      <section class="card">
        <h2>People of this site team <span class="count-pill">${state.users.length}</span></h2>
        ${isAdmin ? `
        <form id="create-user-form" class="form-grid">
          <h4>Create person</h4>
          <label>Person name <input name="name" required></label>
          <label>Person email <input name="email" type="email" required></label>
          <label>Person password <input name="password" type="password" minlength="12" required></label>
          <label>Person role
            <select name="role">
              ${["site_engineer", "site_supervisor", "inspector", "quality_engineer", "administrator"].map((r) => `<option value="${r}">${r}</option>`).join("")}
            </select>
          </label>
          <div class="form-actions"><button type="submit" class="primary">Create person</button></div>
          <div class="form-msg"></div>
        </form>` : ""}
        <div class="list">
          ${state.users.map((u) => `
            <article class="row-card">
              <div><strong>${esc(u.name)}</strong> · ${esc(u.email)} · <span class="role-tag">${esc(u.role)}</span></div>
              ${isAdmin ? `
                <form class="inline-form role-form" data-id="${esc(u.user_id)}">
                  <label>New role
                    <select name="role">${["site_engineer", "site_supervisor", "inspector", "quality_engineer", "administrator"].map((r) => `<option value="${r}" ${r === u.role ? "selected" : ""}>${r}</option>`).join("")}</select>
                  </label>
                  <button type="submit">Change role</button>
                  <span class="form-msg"></span>
                </form>
                <form class="inline-form close-user-form" data-id="${esc(u.user_id)}">
                  <label>Close reason <input name="reason" required></label>
                  <button type="submit">Close account</button>
                  <span class="form-msg"></span>
                </form>` : ""}
            </article>`).join("") || `<p class="empty">No people listed.</p>`}
        </div>
      </section>`;
    const newTeamForm = el("new-team-form");
    if (newTeamForm) newTeamForm.onsubmit = async (ev) => {
      ev.preventDefault();
      const form = ev.target;
      try {
        const res = await api("POST", "/site-teams", {
          name: form.name.value.trim(), admin_name: form.admin_name.value.trim(),
          admin_email: form.admin_email.value.trim(), admin_password: form.admin_password.value,
        });
        formMsg(form, "Site team " + res.name + " opened. Switch to it from the Site team list.", true);
        await loadTeams(); renderChrome();
      } catch (err) { formMsg(form, err.message, false); }
    };
    const createUser = el("create-user-form");
    if (createUser) createUser.onsubmit = async (ev) => {
      ev.preventDefault();
      const form = ev.target;
      try {
        await api("POST", "/users", {
          name: form.name.value.trim(), email: form.email.value.trim(),
          password: form.password.value, role: form.role.value,
        });
        await loadUsers();
        await renderView();
      } catch (err) { formMsg(form, err.message, false); }
    };
    app.querySelectorAll(".role-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        try { await api("PATCH", "/users/" + form.dataset.id + "/role", { role: form.role.value }); await loadUsers(); renderView(); }
        catch (err) { formMsg(form, err.message, false); }
      };
    });
    app.querySelectorAll(".close-user-form").forEach((form) => {
      form.onsubmit = async (ev) => {
        ev.preventDefault();
        try { await api("POST", "/users/" + form.dataset.id + "/close", { reason: form.reason.value.trim() }); await loadUsers(); renderView(); }
        catch (err) { formMsg(form, err.message, false); }
      };
    });
  }

  // ---------------------------------------------------------------- audit & account

  async function renderAudit() {
    const app = el("app");
    app.innerHTML = `
      <section class="card">
        <h2>Audit trail</h2>
        <p class="hint">Every record change is chained for your site team. Verify the chain on demand; any violation is named. Record histories are on each pour, inspection request, cylinder test and non-conformance page.</p>
        <button type="button" id="verify-chain" class="primary">Verify audit chain</button>
        <div id="verify-result"></div>
      </section>`;
    el("verify-chain").onclick = async () => {
      try {
        const r = await api("POST", "/audit/verify", {});
        el("verify-result").innerHTML = `<article class="row-card"><div>${r.verified ? "Chain verified." : "Chain violation found."} Walked ${show(r.records_walked)} records.</div>${(r.violations || []).length ? `<div class="muted">${esc(JSON.stringify(r.violations))}</div>` : ""}</article>`;
      } catch (err) { el("verify-result").innerHTML = `<p class="error-text">${esc(err.message)}</p>`; }
    };
  }

  async function renderAccount() {
    const app = el("app");
    app.innerHTML = `
      <section class="card">
        <h2>Change password</h2>
        <p class="hint">Use 12 to 128 characters. Changing your password ends your other signed-in sessions.</p>
        <form id="change-pw-form" class="form-grid">
          <label>Present password <input name="old_password" type="password" required autocomplete="current-password"></label>
          <label>New password <input name="new_password" type="password" required minlength="12" autocomplete="new-password"></label>
          <div class="form-actions"><button type="submit" class="primary">Change password</button></div>
          <div class="form-msg"></div>
        </form>
      </section>`;
    el("change-pw-form").onsubmit = async (ev) => {
      ev.preventDefault();
      const form = ev.target;
      try {
        const res = await api("POST", "/auth/change-password", {
          old_password: form.old_password.value, new_password: form.new_password.value,
        });
        formMsg(form, "Password changed; " + res.sessions_ended + " other sessions ended.", true);
        form.reset();
      } catch (err) { formMsg(form, err.message, false); }
    };
  }

  // ---------------------------------------------------------------- boot

  async function boot() {
    if (state.token) {
      try {
        // Validate the saved sign-in and refresh the person's active team list.
        const d = await api("GET", "/dashboard");
        if (state.me) setMe(Object.assign({}, state.me, { role: state.me.role || d.role }));
        await renderApp();
        return;
      } catch (e) {
        clearSession(false);
      }
    }
    renderAuth();
  }

  boot();
})();
