/* CON101 browser logic: sign-in, role-aware controls, records, corrections, notifications and chat. */
(function () {
  "use strict";

  const state = {
    accessToken: localStorage.getItem("con101_access") || null,
    refreshToken: localStorage.getItem("con101_refresh") || null,
    me: null,
    allPours: [],
    pours: [],
    inspections: [],
    readings: [],
    removals: [],
    cylinderSets: [],
    ncrs: [],
    myWork: null,
    notices: [],
    users: [],
    breakAges: [],
    preferences: {},
  };

  const ROLE_OWNER = "owner";
  const ROLE_ENGINEER = "site_engineer";
  const ROLE_INSPECTOR = "inspector";
  const ROLE_QM = "quality_manager";
  const NCR_ROLES = [ROLE_OWNER, ROLE_ENGINEER, ROLE_INSPECTOR, ROLE_QM];
  const ENGINEER_ROLES = [ROLE_OWNER, ROLE_ENGINEER];
  const INSPECTION_DECIDERS = [ROLE_OWNER, ROLE_INSPECTOR, ROLE_QM];
  const REMOVAL_DECIDERS = [ROLE_OWNER, ROLE_QM];
  const NCR_DECIDERS = [ROLE_OWNER, ROLE_INSPECTOR, ROLE_QM];
  const PLACED_STAGES = ["placed", "curing", "formwork_removed"];
  const PRE_PLACEMENT_STAGES = ["planned", "inspection_requested", "inspection_passed"];
  const LOCKED_STAGES = ["closed", "called_off"];

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function esc(value) {
    return String(value === null || value === undefined ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function role() {
    return state.me ? state.me.role : null;
  }

  function hasRole(roles) {
    return !!role() && roles.includes(role());
  }

  function fmtDate(value) {
    return value ? String(value) : "";
  }

  function fmtDateTime(value) {
    if (!value) return "";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return String(value);
    return date.toLocaleString();
  }

  function badge(text) {
    return `<span class="badge ${esc(text)}">${esc(text)}</span>`;
  }

  function toast(message) {
    const el = $("#toast");
    if (!el) return;
    el.textContent = message;
    el.hidden = false;
    window.clearTimeout(toast._timer);
    toast._timer = window.setTimeout(() => { el.hidden = true; }, 3000);
  }

  function showErrorFor(formId, message) {
    const el = document.querySelector(`[data-error-for="${formId}"]`);
    if (el) el.textContent = message || "";
  }

  function showStatusFor(formId, message) {
    const el = document.querySelector(`[data-status-for="${formId}"]`);
    if (el) el.textContent = message || "";
  }

  function localError(anchor, message) {
    if (!anchor) return;
    const box = anchor.closest("form") || anchor.closest(".record-actions") || anchor.closest(".record") || anchor;
    let el = box.querySelector(".action-error");
    if (!el) {
      el = document.createElement("div");
      el.className = "error action-error";
      box.appendChild(el);
    }
    el.textContent = message || "";
  }

  function localStatus(anchor, message) {
    if (!anchor) return;
    const box = anchor.closest("form") || anchor.closest(".record") || anchor;
    let el = box.querySelector(".action-status");
    if (!el) {
      el = document.createElement("div");
      el.className = "status action-status";
      box.appendChild(el);
    }
    el.textContent = message || "";
  }

  function saveTokens(access, refresh) {
    state.accessToken = access || null;
    state.refreshToken = refresh || null;
    if (access) localStorage.setItem("con101_access", access); else localStorage.removeItem("con101_access");
    if (refresh) localStorage.setItem("con101_refresh", refresh); else localStorage.removeItem("con101_refresh");
  }

  function saveMe(me) {
    if (me) {
      try { localStorage.setItem("con101_me", JSON.stringify(me)); } catch (_e) { /* storage unavailable */ }
    } else {
      localStorage.removeItem("con101_me");
    }
  }

  function storedMe() {
    try {
      const raw = localStorage.getItem("con101_me");
      const parsed = raw ? JSON.parse(raw) : null;
      return parsed && parsed.user_id && parsed.role ? parsed : null;
    } catch (_e) {
      return null;
    }
  }

  function clearSession() {
    saveTokens(null, null);
    saveMe(null);
    state.me = null;
    state.allPours = [];
    state.pours = [];
    state.inspections = [];
    state.readings = [];
    state.removals = [];
    state.cylinderSets = [];
    state.ncrs = [];
    state.myWork = null;
    state.notices = [];
    state.users = [];
    state.breakAges = [];
    state.preferences = {};
    for (let i = sessionStorage.length - 1; i >= 0; i -= 1) {
      const key = sessionStorage.key(i);
      if (key && key.startsWith("con101_")) sessionStorage.removeItem(key);
    }
    ["#mywork-lists", "#pours-list", "#inspections-list", "#readings-list", "#removals-list",
      "#cylinder-sets-list", "#ncrs-list", "#notices-list", "#users-list", "#ask-answer",
      "#break-ages-chips"].forEach((id) => {
      const el = $(id);
      if (el) el.innerHTML = "";
    });
    for (const form of $$("form")) {
      if (typeof form.reset === "function") form.reset();
    }
    ["#filter-pour-reference", "#filter-pour-element", "#filter-pour-state", "#filter-pour-from", "#filter-pour-to",
      "#filter-inspection-pour", "#filter-inspection-element", "#filter-inspection-status",
      "#filter-inspection-from", "#filter-inspection-to"].forEach((id) => {
      const el = $(id);
      if (el) el.value = "";
    });
    const who = $("#who");
    if (who) who.textContent = "";
    const signOut = $("#sign-out-btn");
    if (signOut) signOut.hidden = true;
    const appView = $("#app-view");
    if (appView) appView.hidden = true;
    const authView = $("#auth-view");
    if (authView) authView.hidden = false;
  }

  async function refreshSession() {
    if (!state.refreshToken) throw new Error("Sign in is required");
    const resp = await fetch("/api/auth/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: state.refreshToken }),
    });
    if (!resp.ok) {
      clearSession();
      throw new Error("Your session has ended. Sign in again.");
    }
    const data = await resp.json();
    saveTokens(data.access_token, data.refresh_token);
    return data;
  }

  async function api(path, options = {}) {
    const opts = { method: options.method || "GET", headers: { ...(options.headers || {}) } };
    if (options.auth !== false && state.accessToken) {
      opts.headers.Authorization = "Bearer " + state.accessToken;
    }
    if (options.body !== undefined && options.body !== null) {
      if (options.body instanceof FormData) {
        opts.body = options.body;
      } else {
        opts.headers["Content-Type"] = "application/json";
        opts.body = JSON.stringify(options.body);
      }
    }
    let resp = await fetch(path, opts);
    if (resp.status === 401 && options.auth !== false && !options._retried && state.refreshToken) {
      await refreshSession();
      return api(path, { ...options, _retried: true });
    }
    if (!resp.ok) {
      let data = null;
      try { data = await resp.json(); } catch (_e) { data = null; }
      const message = (data && (data.error || data.detail)) || `Request failed (${resp.status})`;
      const err = new Error(typeof message === "string" ? message : JSON.stringify(message));
      err.status = resp.status;
      err.data = data;
      throw err;
    }
    if (options.raw) return resp;
    const contentType = resp.headers.get("content-type") || "";
    if (contentType.includes("application/json")) return resp.json();
    return resp.text();
  }

  function localDateTimeToIso(value) {
    if (!value) return "";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return value;
    return date.toISOString();
  }

  function filterStorageKey() {
    return state.me ? `con101_filters_${state.me.customer_id}_${state.me.user_id}` : "con101_filters";
  }

  function saveFilters() {
    if (!state.me) return;
    const value = {
      pourReference: $("#filter-pour-reference")?.value || "",
      pourElement: $("#filter-pour-element")?.value || "",
      pourState: $("#filter-pour-state")?.value || "",
      pourFrom: $("#filter-pour-from")?.value || "",
      pourTo: $("#filter-pour-to")?.value || "",
      inspectionPour: $("#filter-inspection-pour")?.value || "",
      inspectionElement: $("#filter-inspection-element")?.value || "",
      inspectionStatus: $("#filter-inspection-status")?.value || "",
      inspectionFrom: $("#filter-inspection-from")?.value || "",
      inspectionTo: $("#filter-inspection-to")?.value || "",
    };
    sessionStorage.setItem(filterStorageKey(), JSON.stringify(value));
  }

  function restoreFilters() {
    if (!state.me) return;
    let value = {};
    try { value = JSON.parse(sessionStorage.getItem(filterStorageKey()) || "{}"); } catch (_e) { value = {}; }
    const set = (id, v) => { const el = $(id); if (el && v !== undefined) el.value = v; };
    set("#filter-pour-reference", value.pourReference);
    set("#filter-pour-element", value.pourElement);
    set("#filter-pour-state", value.pourState);
    set("#filter-pour-from", value.pourFrom);
    set("#filter-pour-to", value.pourTo);
    set("#filter-inspection-element", value.inspectionElement);
    set("#filter-inspection-status", value.inspectionStatus);
    set("#filter-inspection-from", value.inspectionFrom);
    set("#filter-inspection-to", value.inspectionTo);
    if (value.inspectionPour !== undefined) {
      const el = $("#filter-inspection-pour");
      if (el) el.dataset.savedValue = value.inspectionPour;
    }
  }

  function clearFilters() {
    ["#filter-pour-reference", "#filter-pour-element", "#filter-pour-state", "#filter-pour-from", "#filter-pour-to",
      "#filter-inspection-pour", "#filter-inspection-element", "#filter-inspection-status",
      "#filter-inspection-from", "#filter-inspection-to"].forEach((id) => {
      const el = $(id);
      if (el) el.value = "";
    });
    saveFilters();
  }

  function pourById(id) {
    return state.allPours.find((p) => p.pour_id === id) || null;
  }

  function pourStage(pourId) {
    const pour = pourById(pourId);
    return pour ? pour.stage : null;
  }

  function populatePourSelects() {
    const selects = $$(".pour-select");
    for (const select of selects) {
      const id = select.id;
      let selected = select.value || select.dataset.savedValue || "";
      const isAny = id === "filter-inspection-pour";
      select.innerHTML = "";
      if (isAny) {
        const anyOpt = document.createElement("option");
        anyOpt.value = "";
        anyOpt.textContent = "Any pour";
        select.appendChild(anyOpt);
      } else {
        const emptyOpt = document.createElement("option");
        emptyOpt.value = "";
        emptyOpt.textContent = "Choose a pour";
        select.appendChild(emptyOpt);
      }
      for (const pour of state.allPours) {
        const opt = document.createElement("option");
        opt.value = pour.pour_id;
        opt.textContent = `${pour.reference} — ${pour.element}`;
        select.appendChild(opt);
      }
      if (selected && state.allPours.some((p) => p.pour_id === selected)) {
        select.value = selected;
      } else if (!isAny && state.allPours.length > 0) {
        // Keep dependent lists useful by defaulting only the read/list selectors.
        if (["readings-pour", "removals-pour", "cylinder-sets-pour", "ncrs-pour"].includes(id)) {
          select.value = state.allPours[0].pour_id;
        } else {
          select.value = "";
        }
      }
      if (id === "filter-inspection-pour" && select.dataset.savedValue) {
        select.value = select.dataset.savedValue;
        delete select.dataset.savedValue;
      }
    }
  }

  function buildHistoryList(history) {
    if (!Array.isArray(history) || history.length === 0) return "<p class=\"hint\">No history recorded.</p>";
    return `<ul class="history-list">${history.map((item) => (
      `<li>${esc(fmtDateTime(item.changed_at))} — ${esc(item.action_type || "")}: ${esc(item.field || "")} `
      + `${esc(item.old_value || "")} → ${esc(item.new_value || "")}`
      + (item.reason ? ` — ${esc(item.reason)}` : "")
      + (item.changed_by ? ` (by ${esc(item.changed_by)})` : "")
      + "</li>"
    )).join("")}</ul>`;
  }

  function historyDetails(kind, id, history) {
    return `<details><summary>History</summary><div data-history="${esc(kind)}-${esc(id)}">${buildHistoryList(history)}</div></details>`;
  }

  function renderMyWork() {
    const root = $("#mywork-lists");
    if (!root) return;
    const work = state.myWork;
    if (!work) { root.innerHTML = "<p class=\"hint\">No work loaded.</p>"; return; }
    const blocks = [];
    const groups = [
      ["pours", "Pours", (p) => `${esc(p.reference)} — ${esc(p.element)} ${badge(p.stage)}`],
      ["inspections", "Inspection requests", (i) => `${esc(i.element)} / ${esc(i.stage)} ${badge(i.status)}`],
      ["removals", "Removal requests", (r) => `${esc(r.element)} ${badge(r.status)}`],
      ["cylinder_sets", "Cylinder sets", (s) => `${esc(fmtDate(s.cast_date))} ${badge(s.status)} (${s.remaining_cylinders ?? ""} remaining)`],
      ["non_conformances", "Non-conformances", (n) => `${esc(n.kind)} ${badge(n.status)} — ${esc(n.requirement)}`],
    ];
    for (const [key, title, line] of groups) {
      const rows = work[key] || [];
      blocks.push(
        `<div class="group-box"><h3>${esc(title)} (${rows.length})</h3>`
        + (rows.length ? `<ul class="history-list">${rows.map((row) => `<li>${line(row)}</li>`).join("")}</ul>` : "<p class=\"hint\">Nothing in this list.</p>")
        + "</div>"
      );
    }
    root.innerHTML = blocks.join("");
  }

  function renderPours() {
    const root = $("#pours-list");
    if (!root) return;
    if (!state.pours.length) {
      root.innerHTML = "<p class=\"hint\">No pours match the current filter.</p>";
      return;
    }
    root.innerHTML = state.pours.map((pour) => {
      const id = esc(pour.pour_id);
      const stage = pour.stage;
      const actions = [];
      if (hasRole(ENGINEER_ROLES)) {
        if (stage === "inspection_passed") {
          actions.push(
            `<form class="action-box" data-action="placement" data-id="${id}">`
            + `<div class="field"><label for="pour-placed-at-${id}">Placed at</label><input id="pour-placed-at-${id}" name="placed_at" type="datetime-local" required></div>`
            + `<div class="field actions"><button type="submit">Save placement</button></div></form>`
          );
        }
        if (stage === "placed") {
          actions.push(`<button type="button" data-action="start-curing" data-id="${id}">Start curing</button>`);
        }
        if (PRE_PLACEMENT_STAGES.includes(stage)) {
          actions.push(
            `<form class="action-box" data-action="call-off" data-id="${id}">`
            + `<div class="field"><label for="pour-call-off-reason-${id}">Call-off reason</label><input id="pour-call-off-reason-${id}" name="reason" type="text" required></div>`
            + `<div class="field actions"><button type="submit" class="danger">Call off pour</button></div></form>`
          );
        }
        if (stage === "formwork_removed") {
          actions.push(`<button type="button" data-action="close-pour" data-id="${id}">Close pour</button>`);
        }
        if (!LOCKED_STAGES.includes(stage)) {
          actions.push(`<button type="button" class="danger" data-action="delete-pour" data-id="${id}">Delete pour</button>`);
        }
      }
      const locked = LOCKED_STAGES.includes(stage);
      if (!locked || hasRole([ROLE_OWNER, ROLE_QM])) {
        if (locked && !hasRole([ROLE_OWNER, ROLE_QM])) {
          // hidden for forbidden role on locked record
        } else if (hasRole([ROLE_OWNER, ROLE_QM, ROLE_ENGINEER])) {
          actions.push(
            `<details class="action-box"><summary>Correct pour</summary>`
            + `<form data-action="correct-pour" data-id="${id}" class="stack">`
            + `<label for="pour-corr-field-${id}">Pour correction field</label><select id="pour-corr-field-${id}" name="field" required>`
            + `<option value="reference">reference</option><option value="element">element</option>`
            + `<option value="location">location</option><option value="mix">mix</option>`
            + `<option value="planned_date">planned_date</option><option value="placed_at">placed_at</option>`
            + `<option value="called_off_reason">called_off_reason</option></select>`
            + `<label for="pour-corr-new-${id}">Pour correction new value</label><input id="pour-corr-new-${id}" name="new_value" type="text" required>`
            + `<label for="pour-corr-reason-${id}">Pour correction reason</label><input id="pour-corr-reason-${id}" name="reason" type="text" required>`
            + `<button type="submit">Save pour correction</button></form></details>`
          );
        }
      }
      actions.push(
        `<details><summary>Pour history</summary><button type="button" data-action="load-history" data-kind="pour" data-id="${id}">Load pour history</button>`
        + `<div data-history="pour-${id}"></div></details>`
      );
      return (
        `<div class="record" data-pour-id="${id}">`
        + `<h3>${esc(pour.reference)} — ${esc(pour.element)} ${badge(stage)}</h3>`
        + `<div class="meta">Location: ${esc(pour.location)} · Mix: ${esc(pour.mix)} · Planned: ${esc(fmtDate(pour.planned_date))}</div>`
        + (pour.called_off_reason ? `<div class="meta">Called off reason: ${esc(pour.called_off_reason)}</div>` : "")
        + (pour.placed_at ? `<div class="meta">Placed at: ${esc(fmtDateTime(pour.placed_at))}</div>` : "")
        + (pour.closed_at ? `<div class="meta">Closed at: ${esc(fmtDateTime(pour.closed_at))}</div>` : "")
        + `<div class="record-actions">${actions.join("")}</div></div>`
      );
    }).join("");
  }

  function renderInspections() {
    const root = $("#inspections-list");
    if (!root) return;
    if (!state.inspections.length) { root.innerHTML = "<p class=\"hint\">No inspection requests match the current filter.</p>"; return; }
    root.innerHTML = state.inspections.map((insp) => {
      const id = esc(insp.inspection_id);
      const pour = pourById(insp.pour_id);
      const pourRef = pour ? pour.reference : insp.pour_id;
      const pstage = pour ? pour.stage : "";
      const locked = LOCKED_STAGES.includes(pstage) || insp.status === "not_required";
      const actions = [];
      if (insp.status === "open" && hasRole(INSPECTION_DECIDERS)) {
        actions.push(
          `<form class="action-box" data-action="decide-inspection" data-id="${id}">`
          + `<div class="field"><label for="insp-decision-${id}">Inspection decision</label><select id="insp-decision-${id}" name="decision" required>`
          + `<option value="passed">passed</option><option value="refused">refused</option></select></div>`
          + `<div class="field"><label for="insp-reason-${id}">Decision reason</label><input id="insp-reason-${id}" name="reason" type="text" required></div>`
          + `<div class="field actions"><button type="submit">Decide inspection</button></div></form>`
        );
      }
      if (insp.status === "passed" && insp.approval_valid && hasRole(INSPECTION_DECIDERS)) {
        actions.push(
          `<form class="action-box" data-action="take-back-inspection" data-id="${id}">`
          + `<div class="field"><label for="insp-takeback-${id}">Take-back reason</label><input id="insp-takeback-${id}" name="reason" type="text" required></div>`
          + `<div class="field actions"><button type="submit" class="danger">Take back inspection</button></div></form>`
        );
      }
      if ((!locked && hasRole([ROLE_OWNER, ROLE_QM, ROLE_ENGINEER])) || (locked && hasRole([ROLE_OWNER, ROLE_QM]))) {
        actions.push(
          `<details class="action-box"><summary>Correct inspection</summary>`
          + `<form data-action="correct-inspection" data-id="${id}" class="stack">`
          + `<label for="insp-corr-field-${id}">Inspection correction field</label><select id="insp-corr-field-${id}" name="field" required>`
          + `<option value="element">element</option><option value="stage">stage</option></select>`
          + `<label for="insp-corr-new-${id}">Inspection correction new value</label><input id="insp-corr-new-${id}" name="new_value" type="text" required>`
          + `<label for="insp-corr-reason-${id}">Inspection correction reason</label><input id="insp-corr-reason-${id}" name="reason" type="text" required>`
          + `<button type="submit">Save inspection correction</button></form></details>`
        );
      }
      if (hasRole(NCR_ROLES) && !locked) {
        actions.push(
          `<details class="action-box"><summary>Raise NCR from inspection</summary>`
          + `<form data-action="raise-ncr-from-inspection" data-id="${id}" class="stack">`
          + `<label for="insp-ncr-req-${id}">NCR requirement</label><input id="insp-ncr-req-${id}" name="requirement" type="text" required>`
          + `<label for="insp-ncr-kind-${id}">NCR kind</label><select id="insp-ncr-kind-${id}" name="kind" required>`
          + `<option value="inspection">inspection</option><option value="strength">strength</option>`
          + `<option value="workmanship">workmanship</option><option value="other">other</option></select>`
          + `<button type="submit">Raise NCR from inspection</button></form></details>`
        );
      }
      actions.push(
        `<details><summary>Inspection history</summary><button type="button" data-action="load-history" data-kind="inspection" data-id="${id}">Load inspection history</button>`
        + `<div data-history="inspection-${id}"></div></details>`
      );
      return (
        `<div class="record" data-inspection-id="${id}">`
        + `<h3>Inspection on pour ${esc(pourRef)} — ${esc(insp.element)} / ${esc(insp.stage)} ${badge(insp.status)}</h3>`
        + `<div class="meta">Raised by ${esc(insp.raised_by)} at ${esc(fmtDateTime(insp.raised_at))}`
        + (insp.decided_by ? ` · Decided by ${esc(insp.decided_by)} at ${esc(fmtDateTime(insp.decided_at))}` : "")
        + (insp.decision_reason ? ` · Reason: ${esc(insp.decision_reason)}` : "")
        + ` · Approval valid: ${insp.approval_valid ? "yes" : "no"}</div>`
        + `<div class="record-actions">${actions.join("")}</div></div>`
      );
    }).join("");
  }

  function renderReadings() {
    const root = $("#readings-list");
    if (!root) return;
    if (!state.readings.length) { root.innerHTML = "<p class=\"hint\">No temperature readings for this pour.</p>"; return; }
    root.innerHTML = state.readings.map((reading) => {
      const id = esc(reading.reading_id);
      const pour = pourById(reading.pour_id);
      const pstage = pour ? pour.stage : "";
      const locked = pstage === "closed";
      const canCorrect = (!locked && hasRole([ROLE_OWNER, ROLE_QM, ROLE_ENGINEER])) || (locked && hasRole([ROLE_OWNER, ROLE_QM]));
      const actions = [];
      if (canCorrect && pstage !== "called_off") {
        actions.push(
          `<details class="action-box"><summary>Correct reading</summary>`
          + `<form data-action="correct-reading" data-id="${id}" class="stack">`
          + `<label for="reading-corr-field-${id}">Reading correction field</label><select id="reading-corr-field-${id}" name="field" required>`
          + `<option value="taken_at">taken_at</option><option value="point">point</option>`
          + `<option value="concrete_temp_c">concrete_temp_c</option><option value="ambient_temp_c">ambient_temp_c</option></select>`
          + `<label for="reading-corr-new-${id}">Reading correction new value</label><input id="reading-corr-new-${id}" name="new_value" type="text" required>`
          + `<label for="reading-corr-reason-${id}">Reading correction reason</label><input id="reading-corr-reason-${id}" name="reason" type="text" required>`
          + `<button type="submit">Save reading correction</button></form></details>`
        );
      }
      actions.push(historyDetails("reading", id, reading.history || []));
      return (
        `<div class="record" data-reading-id="${id}">`
        + `<h3>Reading at ${esc(reading.point)} on ${esc(fmtDateTime(reading.taken_at))}</h3>`
        + `<div class="meta">Concrete ${esc(reading.concrete_temp_c)} C · Ambient ${esc(reading.ambient_temp_c)} C · Recorded by ${esc(reading.recorded_by)}</div>`
        + `<div class="record-actions">${actions.join("")}</div></div>`
      );
    }).join("");
  }

  function renderRemovals() {
    const root = $("#removals-list");
    if (!root) return;
    if (!state.removals.length) { root.innerHTML = "<p class=\"hint\">No formwork removal requests for this pour.</p>"; return; }
    root.innerHTML = state.removals.map((removal) => {
      const id = esc(removal.removal_id);
      const pour = pourById(removal.pour_id);
      const pstage = pour ? pour.stage : "";
      const locked = pstage === "closed";
      const actions = [];
      if (removal.status === "pending" && hasRole(REMOVAL_DECIDERS)) {
        actions.push(
          `<form class="action-box" data-action="decide-removal" data-id="${id}" data-element="${esc(removal.element)}">`
          + `<div class="field"><label for="removal-decision-${id}">Removal decision</label><select id="removal-decision-${id}" name="decision" required>`
          + `<option value="approved">approved</option><option value="refused">refused</option></select></div>`
          + `<div class="field"><label for="removal-reason-${id}">Removal decision reason</label><input id="removal-reason-${id}" name="reason" type="text" required></div>`
          + `<div class="field actions"><button type="submit">Decide removal</button></div></form>`
        );
      }
      if (removal.status === "approved" && hasRole(REMOVAL_DECIDERS)) {
        actions.push(
          `<form class="action-box" data-action="take-back-removal" data-id="${id}">`
          + `<div class="field"><label for="removal-takeback-${id}">Removal take-back reason</label><input id="removal-takeback-${id}" name="reason" type="text" required></div>`
          + `<div class="field actions"><button type="submit" class="danger">Take back removal</button></div></form>`
        );
      }
      if (removal.status === "approved" && pstage === "curing" && hasRole(ENGINEER_ROLES)) {
        actions.push(
          `<form class="action-box" data-action="complete-removal" data-id="${id}">`
          + `<div class="field"><label for="removal-removed-at-${id}">Removed at</label><input id="removal-removed-at-${id}" name="removed_at" type="datetime-local" required></div>`
          + `<div class="field actions"><button type="submit">Complete removal</button></div></form>`
        );
      }
      const canCorrect = ((!locked && hasRole([ROLE_OWNER, ROLE_QM, ROLE_ENGINEER])) || (locked && hasRole([ROLE_OWNER, ROLE_QM]))) && pstage !== "called_off";
      if (canCorrect) {
        actions.push(
          `<details class="action-box"><summary>Correct removal request</summary>`
          + `<form data-action="correct-removal" data-id="${id}" class="stack">`
          + `<label for="removal-corr-new-${id}">Removal correction new value</label><input id="removal-corr-new-${id}" name="new_value" type="text" required>`
          + `<label for="removal-corr-reason-${id}">Removal correction reason</label><input id="removal-corr-reason-${id}" name="reason" type="text" required>`
          + `<button type="submit">Save removal correction</button></form></details>`
        );
      }
      actions.push(
        `<details><summary>Removal history</summary><button type="button" data-action="load-history" data-kind="removal" data-id="${id}">Load removal history</button>`
        + `<div data-history="removal-${id}"></div></details>`
      );
      return (
        `<div class="record" data-removal-id="${id}">`
        + `<h3>Removal for ${esc(removal.element)} ${badge(removal.status)}</h3>`
        + `<div class="meta">Reason: ${esc(removal.reason)}`
        + (removal.decision_reason ? ` · Decision reason: ${esc(removal.decision_reason)}` : "")
        + (removal.decided_by ? ` · Decided by ${esc(removal.decided_by)}` : "")
        + (removal.removed_at ? ` · Removed at ${esc(fmtDateTime(removal.removed_at))}` : "")
        + ` · Approval valid: ${removal.approval_valid ? "yes" : "no"}</div>`
        + `<div class="record-actions">${actions.join("")}</div></div>`
      );
    }).join("");
  }

  function renderCylinderSets() {
    const root = $("#cylinder-sets-list");
    if (!root) return;
    if (!state.cylinderSets.length) { root.innerHTML = "<p class=\"hint\">No cylinder sets for this pour.</p>"; return; }
    root.innerHTML = state.cylinderSets.map((set) => {
      const id = esc(set.cylinder_set_id);
      const pour = pourById(set.pour_id);
      const pstage = pour ? pour.stage : "";
      const locked = pstage === "closed";
      const canEditUnlocked = hasRole(ENGINEER_ROLES) && PLACED_STAGES.includes(pstage);
      const canCorrect = (locked && hasRole([ROLE_OWNER, ROLE_QM]))
        || (!locked && hasRole([ROLE_OWNER, ROLE_QM, ROLE_ENGINEER]) && PLACED_STAGES.includes(pstage));
      const pending = (set.cylinders || []).filter((c) => c.status === "pending");
      const actions = [];
      if (canEditUnlocked && pending.length) {
        const options = pending.map((c) => `<option value="${esc(c.cylinder_number)}">Cylinder ${esc(c.cylinder_number)} (due ${esc(fmtDate(c.due_date))})</option>`).join("");
        actions.push(
          `<div class="action-box"><h3>Record break</h3>`
          + `<form data-action="record-break" data-id="${id}" class="stack">`
          + `<label for="cyl-break-cylinder-${id}">Break cylinder</label><select id="cyl-break-cylinder-${id}" name="cylinder_number" required>${options}</select>`
          + `<label for="cyl-break-strength-${id}">Break strength MPa</label><input id="cyl-break-strength-${id}" name="strength_mpa" type="number" step="0.1" min="0" required>`
          + `<label for="cyl-break-date-${id}">Break date</label><input id="cyl-break-date-${id}" name="break_date" type="date" required>`
          + `<button type="submit">Save break</button></form></div>`
        );
        actions.push(
          `<details class="action-box"><summary>Mark not tested</summary>`
          + `<form data-action="mark-not-tested" data-id="${id}" class="stack">`
          + `<label for="cyl-not-tested-${id}">Not-tested cylinder</label><select id="cyl-not-tested-${id}" name="cylinder_number" required>${options}</select>`
          + `<label for="cyl-not-tested-reason-${id}">Not tested reason</label><input id="cyl-not-tested-reason-${id}" name="reason" type="text" required>`
          + `<button type="submit">Mark not tested</button></form></details>`
        );
      }
      if (canCorrect) {
        const cylinderOptions = `<option value="">Not needed unless correcting a not-tested reason</option>`
          + (set.cylinders || []).map((c) => (
            `<option value="${esc(c.cylinder_number)}">Cylinder ${esc(c.cylinder_number)} (${esc(c.status)})</option>`
          )).join("");
        actions.push(
          `<details class="action-box"><summary>Correct cylinder set</summary>`
          + `<form data-action="correct-set" data-id="${id}" class="stack">`
          + `<label for="cyl-set-corr-field-${id}">Cylinder set correction field</label><select id="cyl-set-corr-field-${id}" name="field" required>`
          + `<option value="cylinder_count">cylinder_count</option><option value="cast_date">cast_date</option>`
          + `<option value="required_strength_mpa">required_strength_mpa</option><option value="break_ages_days">break_ages_days</option>`
          + `<option value="not_tested_reason">not_tested_reason</option></select>`
          + `<label for="cyl-set-corr-new-${id}">Cylinder set correction new value</label><input id="cyl-set-corr-new-${id}" name="new_value" type="text" required>`
          + `<label for="cyl-set-corr-cylinder-${id}">Correction cylinder (only for not_tested_reason)</label><select id="cyl-set-corr-cylinder-${id}" name="cylinder_number">${cylinderOptions}</select>`
          + `<label for="cyl-set-corr-reason-${id}">Cylinder set correction reason</label><input id="cyl-set-corr-reason-${id}" name="reason" type="text" required>`
          + `<button type="submit">Save cylinder set correction</button></form></details>`
        );
      }
      const cylindersHtml = (set.cylinders || []).map((c) => (
        `<li>Cylinder ${esc(c.cylinder_number)}: ${badge(c.status)} due ${esc(fmtDate(c.due_date))}`
        + (c.days_until_due !== null && c.days_until_due !== undefined ? ` (${esc(c.days_until_due)} days)` : "")
        + (c.not_tested_reason ? ` — not tested: ${esc(c.not_tested_reason)}` : "")
        + "</li>"
      )).join("");
      const breaksHtml = (set.breaks || []).map((br) => {
        const bid = esc(br.break_id);
        const breakActions = [];
        if (hasRole(NCR_ROLES) && br.active && !locked) {
          breakActions.push(
            `<details class="action-box"><summary>Raise NCR from break</summary>`
            + `<form data-action="raise-ncr-from-break" data-id="${bid}" class="stack">`
            + `<label for="break-ncr-req-${bid}">Break NCR requirement</label><input id="break-ncr-req-${bid}" name="requirement" type="text" required>`
            + `<label for="break-ncr-kind-${bid}">Break NCR kind</label><select id="break-ncr-kind-${bid}" name="kind" required>`
            + `<option value="strength">strength</option><option value="inspection">inspection</option>`
            + `<option value="workmanship">workmanship</option><option value="other">other</option></select>`
            + `<button type="submit">Raise NCR from break</button></form></details>`
          );
        }
        if (br.active && canCorrect) {
          breakActions.push(
            `<details class="action-box"><summary>Correct break</summary>`
            + `<form data-action="correct-break" data-id="${bid}" class="stack">`
            + `<label for="break-corr-field-${bid}">Break correction field</label><select id="break-corr-field-${bid}" name="field" required>`
            + `<option value="strength_mpa">strength_mpa</option><option value="break_date">break_date</option></select>`
            + `<label for="break-corr-new-${bid}">Break correction new value</label><input id="break-corr-new-${bid}" name="new_value" type="text" required>`
            + `<label for="break-corr-reason-${bid}">Break correction reason</label><input id="break-corr-reason-${bid}" name="reason" type="text" required>`
            + `<button type="submit">Save break correction</button></form></details>`
          );
        }
        return (
          `<li>Cylinder ${esc(br.cylinder_number)} break on ${esc(fmtDate(br.break_date))}: ${esc(br.strength_mpa)} MPa`
          + (br.active ? " (current)" : ` (replaced by ${esc(br.replaced_by_break_id || "a later result")})`)
          + `<div class="record-actions">${breakActions.join("")}</div></li>`
        );
      }).join("");
      actions.push(historyDetails("cylinder_set", id, set.history || []));
      return (
        `<div class="record" data-set-id="${id}">`
        + `<h3>Cylinder set cast ${esc(fmtDate(set.cast_date))} ${badge(set.status)}</h3>`
        + `<div class="meta">${esc(set.cylinder_count)} cylinders · Required strength ${esc(set.required_strength_mpa)} MPa · Break ages: ${esc((set.break_ages_days || []).join(", "))} · Remaining: ${esc(set.remaining_cylinders)}</div>`
        + `<ul class="cylinder-list">${cylindersHtml}</ul>`
        + (breaksHtml ? `<h3>Break results</h3><ul class="break-list">${breaksHtml}</ul>` : "")
        + `<div class="record-actions">${actions.join("")}</div></div>`
      );
    }).join("");
  }

  function renderNcrs() {
    const root = $("#ncrs-list");
    if (!root) return;
    if (!state.ncrs.length) { root.innerHTML = "<p class=\"hint\">No non-conformances for this pour.</p>"; return; }
    root.innerHTML = state.ncrs.map((ncr) => {
      const id = esc(ncr.ncr_id);
      const pour = pourById(ncr.pour_id);
      const pstage = pour ? pour.stage : "";
      const locked = ["closed", "not_a_non_conformance"].includes(ncr.status) || LOCKED_STAGES.includes(pstage);
      const ended = ["closed", "not_a_non_conformance"].includes(ncr.status);
      const actions = [];
      if (!ncr.photo_hash) {
        if (!ended) {
          actions.push(
            `<form class="action-box" data-action="upload-photo" data-id="${id}" enctype="multipart/form-data">`
            + `<div class="field"><label for="ncr-photo-${id}">Upload photo</label><input id="ncr-photo-${id}" name="photo" type="file" required></div>`
            + `<div class="field actions"><button type="submit">Upload photo</button></div></form>`
          );
        }
      } else {
        actions.push(
          `<div class="row"><button type="button" class="secondary" data-action="view-photo" data-id="${id}">View photo</button>`
          + `<span class="meta">${esc(ncr.photo_filename || "")} · hash ${esc((ncr.photo_hash || "").slice(0, 16))}… · uploaded ${esc(fmtDateTime(ncr.photo_uploaded_at))} · owner ${esc(ncr.photo_owner || "")}</span></div>`
        );
        if (ncr.photo_hash_seen_before) {
          actions.push(
            `<div class="error">Warning: this same file hash is also attached to another non-conformance: ${esc((ncr.photo_hash_other_ncr_ids || []).join(", "))}</div>`
          );
        }
      }
      if (["open", "reapproval_required"].includes(ncr.status) && hasRole([ROLE_OWNER, ROLE_QM])) {
        actions.push(
          `<form class="action-box" data-action="close-out" data-id="${id}">`
          + `<div class="field"><label for="ncr-corrective-action-${id}">Corrective action</label><input id="ncr-corrective-action-${id}" name="corrective_action" type="text" required></div>`
          + `<div class="field actions"><button type="submit">Close out non-conformance</button></div></form>`
        );
      }
      if (ncr.status === "closed" && hasRole([ROLE_OWNER, ROLE_QM])) {
        actions.push(
          `<form class="action-box" data-action="take-back-closeout" data-id="${id}">`
          + `<div class="field"><label for="ncr-closeout-takeback-${id}">Close-out take-back reason</label><input id="ncr-closeout-takeback-${id}" name="reason" type="text" required></div>`
          + `<div class="field actions"><button type="submit" class="danger">Take back close-out</button></div></form>`
        );
      }
      if (!["closed", "not_a_non_conformance"].includes(ncr.status) && hasRole(NCR_DECIDERS)) {
        actions.push(
          `<details class="action-box"><summary>Decide not a non-conformance</summary>`
          + `<form data-action="not-a-ncr" data-id="${id}" class="stack">`
          + `<label for="ncr-not-a-ncr-reason-${id}">Not-a-non-conformance reason</label><input id="ncr-not-a-ncr-reason-${id}" name="reason" type="text" required>`
          + `<button type="submit" class="secondary">Not a non-conformance</button></form></details>`
        );
      }
      const canCorrect = (!locked && hasRole(NCR_ROLES)) || (locked && hasRole([ROLE_OWNER, ROLE_QM]));
      if (canCorrect) {
        actions.push(
          `<div class="action-box"><h3>Correct non-conformance</h3>`
          + `<form data-action="correct-ncr" data-id="${id}" class="stack">`
          + `<label for="ncr-corr-field-${id}">Non-conformance correction field</label><select id="ncr-corr-field-${id}" name="field" required>`
          + `<option value="requirement">requirement</option><option value="corrective_action">corrective_action</option>`
          + `<option value="kind">kind</option></select>`
          + `<label for="ncr-corr-new-${id}">Non-conformance correction new value</label><input id="ncr-corr-new-${id}" name="new_value" type="text" required>`
          + `<label for="ncr-corr-reason-${id}">Non-conformance correction reason</label><input id="ncr-corr-reason-${id}" name="reason" type="text" required>`
          + `<button type="submit">Save non-conformance correction</button></form></div>`
        );
      }
      actions.push(historyDetails("non_conformance", id, ncr.history || []));
      return (
        `<div class="record" data-ncr-id="${id}">`
        + `<h3>Non-conformance: ${esc(ncr.requirement)} ${badge(ncr.status)}</h3>`
        + `<div class="meta">Kind: ${esc(ncr.kind)} · Raised by ${esc(ncr.raised_by)} at ${esc(fmtDateTime(ncr.raised_at))}`
        + (ncr.source_inspection_id ? ` · From inspection ${esc(ncr.source_inspection_id)}` : "")
        + (ncr.source_break_id ? ` · From break ${esc(ncr.source_break_id)}` : "")
        + "</div>"
        + (ncr.corrective_action ? `<div class="meta">Corrective action: ${esc(ncr.corrective_action)}</div>` : "")
        + (ncr.decision_reason ? `<div class="meta">Decision reason: ${esc(ncr.decision_reason)}</div>` : "")
        + `<div class="record-actions">${actions.join("")}</div></div>`
      );
    }).join("");
  }

  function renderNotices() {
    const root = $("#notices-list");
    if (!root) return;
    if (!state.notices.length) { root.innerHTML = "<p class=\"hint\">No notices for you.</p>"; return; }
    root.innerHTML = state.notices.map((notice) => (
      `<div class="notice ${notice.read ? "" : "unread"}">`
      + `<h3>${esc(notice.subject || notice.kind)} ${badge(notice.state || "")}</h3>`
      + `<div class="meta">Kind: ${esc(notice.kind)} · Raised: ${esc(fmtDateTime(notice.raised_at))}`
      + (notice.sent_at ? ` · Sent: ${esc(fmtDateTime(notice.sent_at))}` : "")
      + (notice.failed_at ? ` · Failed: ${esc(fmtDateTime(notice.failed_at))}${notice.failed_reason ? ` (${esc(notice.failed_reason)})` : ""}` : "")
      + ` · Read: ${notice.read ? "yes" : "no"}</div>`
      + `<div>${esc(notice.message)}</div></div>`
    )).join("");
  }

  function renderUsers() {
    const root = $("#users-list");
    if (!root) return;
    if (!state.users.length) { root.innerHTML = "<p class=\"hint\">No users loaded.</p>"; return; }
    root.innerHTML = state.users.map((user) => {
      const id = esc(user.user_id);
      return (
        `<div class="record" data-user-id="${id}">`
        + `<h3>${esc(user.name)} — ${esc(user.email)} ${user.blocked ? badge("closed") : ""}</h3>`
        + `<div class="meta">Role: ${esc(user.role)} · User id: ${esc(user.user_id)}</div>`
        + `<div class="record-actions">`
        + `<form class="action-box" data-action="change-role" data-id="${id}">`
        + `<div class="field"><label for="user-role-${id}">Change role</label><select id="user-role-${id}" name="role" required>`
        + `<option value="owner"${user.role === "owner" ? " selected" : ""}>owner</option>`
        + `<option value="site_engineer"${user.role === "site_engineer" ? " selected" : ""}>site_engineer</option>`
        + `<option value="inspector"${user.role === "inspector" ? " selected" : ""}>inspector</option>`
        + `<option value="quality_manager"${user.role === "quality_manager" ? " selected" : ""}>quality_manager</option>`
        + `</select></div><div class="field actions"><button type="submit">Change role</button></div></form>`
        + (!user.blocked ? `<button type="button" class="danger" data-action="close-account" data-id="${id}">Close account</button>` : "")
        + `</div></div>`
      );
    }).join("");
  }

  function updateUserSelects() {
    const select = $("#notice-recipient");
    if (!select) return;
    const current = select.value;
    select.innerHTML = state.users.map((u) => (
      `<option value="${esc(u.user_id)}">${esc(u.name)} (${esc(u.email)}) — ${esc(u.role)}</option>`
    )).join("");
    if (current && state.users.some((u) => u.user_id === current)) select.value = current;
  }

  function renderPreferences() {
    for (const channel of ["smtp", "email", "webhook", "slack"]) {
      const box = $(`#pref-${channel}`);
      if (!box) continue;
      if (!(channel in state.preferences)) {
        state.preferences[channel] = channel === "smtp";
      }
      box.checked = !!state.preferences[channel];
    }
  }

  async function loadAllPours() {
    const data = await api("/api/pours?limit=1000&offset=0");
    state.allPours = data.pours || [];
    populatePourSelects();
  }

  async function loadPours() {
    const params = new URLSearchParams();
    const add = (name, id) => { const el = $(id); if (el && el.value) params.append(name, el.value); };
    add("reference", "#filter-pour-reference");
    add("element", "#filter-pour-element");
    add("state", "#filter-pour-state");
    add("date_from", "#filter-pour-from");
    add("date_to", "#filter-pour-to");
    params.append("limit", "200");
    params.append("offset", "0");
    const data = await api("/api/pours?" + params.toString());
    state.pours = data.pours || [];
    renderPours();
  }

  async function loadInspections() {
    const params = new URLSearchParams();
    const add = (name, id) => { const el = $(id); if (el && el.value) params.append(name, el.value); };
    add("pour_id", "#filter-inspection-pour");
    add("element", "#filter-inspection-element");
    add("status", "#filter-inspection-status");
    add("date_from", "#filter-inspection-from");
    add("date_to", "#filter-inspection-to");
    params.append("limit", "200");
    params.append("offset", "0");
    const data = await api("/api/inspections?" + params.toString());
    state.inspections = data.inspections || [];
    renderInspections();
  }

  async function loadReadings() {
    const pourId = $("#readings-pour")?.value;
    if (!pourId) { state.readings = []; renderReadings(); return; }
    const data = await api(`/api/pours/${encodeURIComponent(pourId)}/temperature-readings`);
    state.readings = data.readings || [];
    renderReadings();
  }

  async function loadRemovals() {
    const pourId = $("#removals-pour")?.value;
    if (!pourId) { state.removals = []; renderRemovals(); return; }
    const data = await api(`/api/pours/${encodeURIComponent(pourId)}/removal-requests`);
    state.removals = data.removals || [];
    renderRemovals();
  }

  async function loadCylinderSets() {
    const pourId = $("#cylinder-sets-pour")?.value;
    if (!pourId) { state.cylinderSets = []; renderCylinderSets(); return; }
    const data = await api(`/api/pours/${encodeURIComponent(pourId)}/cylinder-sets`);
    const sets = data.cylinder_sets || [];
    const detailed = [];
    for (const summary of sets) {
      try {
        const detail = await api(`/api/cylinder-sets/${encodeURIComponent(summary.cylinder_set_id)}`);
        detailed.push(detail);
      } catch (_e) {
        detailed.push(summary);
      }
    }
    state.cylinderSets = detailed;
    renderCylinderSets();
  }

  async function loadNcrs() {
    const pourId = $("#ncrs-pour")?.value;
    if (!pourId) { state.ncrs = []; renderNcrs(); return; }
    const data = await api(`/api/pours/${encodeURIComponent(pourId)}/non-conformances`);
    state.ncrs = data.non_conformances || [];
    renderNcrs();
  }

  async function loadMyWork() {
    state.myWork = await api("/api/my-work");
    renderMyWork();
  }

  async function loadNotices() {
    const data = await api("/api/notifications");
    state.notices = data.notices || [];
    renderNotices();
  }

  async function loadUsers() {
    if (role() !== ROLE_OWNER) { state.users = []; renderUsers(); return; }
    const data = await api("/api/users?limit=500&offset=0");
    state.users = data.users || [];
    renderUsers();
    updateUserSelects();
  }

  async function refreshAll() {
    await loadAllPours();
    await Promise.all([
      loadPours(),
      loadInspections(),
      loadMyWork(),
      loadNotices(),
      loadUsers(),
    ]);
    await Promise.all([loadReadings(), loadRemovals(), loadCylinderSets(), loadNcrs()]);
  }

  function applyRoleVisibility() {
    if (!state.me) return;
    for (const el of $$("[data-roles]")) {
      const allowed = el.dataset.roles.split(/\s+/).includes(state.me.role);
      el.hidden = !allowed;
    }
  }

  function showSignedIn(me) {
    state.me = me;
    const authView = $("#auth-view");
    const appView = $("#app-view");
    if (authView) authView.hidden = true;
    if (appView) appView.hidden = false;
    const who = $("#who");
    if (who) who.textContent = `${me.name || me.email} (${me.email}) — ${me.role}`;
    const signOut = $("#sign-out-btn");
    if (signOut) signOut.hidden = false;
    applyRoleVisibility();
  }

  async function enterApp(me) {
    showSignedIn(me);
    saveMe(me);
    restoreFilters();
    renderPreferences();
    try {
      await refreshAll();
    } catch (err) {
      if (err && err.status === 401) {
        clearSession();
        throw err;
      }
      toast(err.message || "Could not load the register");
    }
  }

  async function maybeResumeSession() {
    if (!state.accessToken && !state.refreshToken) return;
    const cached = storedMe();
    if (cached) showSignedIn(cached);
    try {
      const me = await api("/api/auth/me");
      await enterApp(me);
    } catch (_err) {
      clearSession();
    }
  }

  async function loadHistory(kind, id, anchor) {
    try {
      let url = "";
      if (kind === "pour") url = `/api/pours/${encodeURIComponent(id)}`;
      else if (kind === "inspection") url = `/api/inspections/${encodeURIComponent(id)}`;
      else if (kind === "removal") url = `/api/removal-requests/${encodeURIComponent(id)}`;
      const data = await api(url);
      const target = document.querySelector(`[data-history="${kind}-${id}"]`);
      if (target) target.innerHTML = buildHistoryList(data.history || []);
      else localStatus(anchor, "History loaded.");
    } catch (err) {
      localError(anchor, err.message);
    }
  }

  async function openPhoto(ncrId, anchor) {
    try {
      const resp = await api(`/api/non-conformances/${encodeURIComponent(ncrId)}/photo`, { raw: true });
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const win = window.open(url, "_blank", "noopener");
      if (!win) {
        localStatus(anchor, `Photo opened at ${url}`);
      } else {
        localStatus(anchor, "Photo opened in a new tab.");
      }
      window.setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (err) {
      localError(anchor, err.message);
    }
  }

  function formObject(form) {
    const out = {};
    for (const el of Array.from(form.elements)) {
      if (!el.name) continue;
      if (el.type === "file") continue;
      if (el.type === "checkbox") { out[el.name] = el.checked; continue; }
      out[el.name] = el.value;
    }
    return out;
  }

  async function handleDynamicForm(form) {
    const action = form.dataset.action;
    const id = form.dataset.id || "";
    const values = formObject(form);
    const enc = encodeURIComponent(id);
    try {
      let result = null;
      if (action === "placement") {
        result = await api(`/api/pours/${enc}/placement`, { method: "POST", body: { placed_at: localDateTimeToIso(values.placed_at) } });
      } else if (action === "call-off") {
        result = await api(`/api/pours/${enc}/call-off`, { method: "POST", body: { reason: values.reason } });
      } else if (action === "correct-pour") {
        let newValue = values.new_value;
        result = await api(`/api/pours/${enc}/corrections`, { method: "POST", body: { field: values.field, new_value: newValue, reason: values.reason } });
      } else if (action === "decide-inspection") {
        result = await api(`/api/inspections/${enc}/decision`, { method: "POST", body: { decision: values.decision, reason: values.reason } });
      } else if (action === "take-back-inspection") {
        result = await api(`/api/inspections/${enc}/take-back`, { method: "POST", body: { reason: values.reason } });
      } else if (action === "correct-inspection") {
        result = await api(`/api/inspections/${enc}/corrections`, { method: "POST", body: { field: values.field, new_value: values.new_value, reason: values.reason } });
      } else if (action === "raise-ncr-from-inspection") {
        result = await api(`/api/inspections/${enc}/non-conformances`, { method: "POST", body: { requirement: values.requirement, kind: values.kind } });
      } else if (action === "correct-reading") {
        let newValue = values.new_value;
        if (values.field === "taken_at") newValue = localDateTimeToIso(newValue);
        result = await api(`/api/temperature-readings/${enc}/corrections`, { method: "POST", body: { field: values.field, new_value: newValue, reason: values.reason } });
      } else if (action === "decide-removal") {
        result = await api(`/api/removal-requests/${enc}/decision`, { method: "POST", body: { decision: values.decision, reason: values.reason, element: form.dataset.element } });
      } else if (action === "take-back-removal") {
        result = await api(`/api/removal-requests/${enc}/take-back`, { method: "POST", body: { reason: values.reason } });
      } else if (action === "complete-removal") {
        result = await api(`/api/removal-requests/${enc}/complete`, { method: "POST", body: { removed_at: localDateTimeToIso(values.removed_at) } });
      } else if (action === "correct-removal") {
        result = await api(`/api/removal-requests/${enc}/corrections`, { method: "POST", body: { field: "reason", new_value: values.new_value, reason: values.reason } });
      } else if (action === "record-break") {
        result = await api(`/api/cylinder-sets/${enc}/breaks`, { method: "POST", body: { cylinder_number: Number(values.cylinder_number), strength_mpa: Number(values.strength_mpa), break_date: values.break_date } });
      } else if (action === "mark-not-tested") {
        result = await api(`/api/cylinder-sets/${enc}/not-tested`, { method: "POST", body: { cylinder_number: Number(values.cylinder_number), reason: values.reason } });
      } else if (action === "correct-set") {
        const body = { field: values.field, new_value: values.new_value, reason: values.reason };
        if (values.cylinder_number) body.cylinder_number = Number(values.cylinder_number);
        result = await api(`/api/cylinder-sets/${enc}/corrections`, { method: "POST", body });
      } else if (action === "correct-break") {
        result = await api(`/api/cylinder-breaks/${enc}/corrections`, { method: "POST", body: { field: values.field, new_value: values.new_value, reason: values.reason } });
      } else if (action === "raise-ncr-from-break") {
        result = await api(`/api/cylinder-breaks/${enc}/non-conformances`, { method: "POST", body: { requirement: values.requirement, kind: values.kind } });
      } else if (action === "upload-photo") {
        const fileInput = form.querySelector('input[name="photo"]');
        if (!fileInput || !fileInput.files || !fileInput.files[0]) throw new Error("Choose a file to upload");
        const fd = new FormData();
        fd.append("photo", fileInput.files[0]);
        result = await api(`/api/non-conformances/${enc}/photo`, { method: "POST", body: fd });
      } else if (action === "close-out") {
        result = await api(`/api/non-conformances/${enc}/close-out`, { method: "POST", body: { corrective_action: values.corrective_action } });
      } else if (action === "take-back-closeout") {
        result = await api(`/api/non-conformances/${enc}/close-out/take-back`, { method: "POST", body: { reason: values.reason } });
      } else if (action === "not-a-ncr") {
        result = await api(`/api/non-conformances/${enc}/not-a-non-conformance`, { method: "POST", body: { reason: values.reason } });
      } else if (action === "correct-ncr") {
        result = await api(`/api/non-conformances/${enc}/corrections`, { method: "POST", body: { field: values.field, new_value: values.new_value, reason: values.reason } });
      } else if (action === "change-role") {
        result = await api(`/api/users/${enc}/role`, { method: "POST", body: { role: values.role } });
      } else {
        throw new Error("Unknown action");
      }
      localError(form, "");
      toast("Saved.");
      await refreshAll();
    } catch (err) {
      localError(form, err.message || "The request was refused");
    }
  }

  async function handleDynamicButton(button) {
    const action = button.dataset.action;
    const id = button.dataset.id || "";
    const enc = encodeURIComponent(id);
    try {
      if (action === "start-curing") {
        await api(`/api/pours/${enc}/curing`, { method: "POST" });
      } else if (action === "close-pour") {
        await api(`/api/pours/${enc}/close`, { method: "POST" });
      } else if (action === "delete-pour") {
        await api(`/api/pours/${enc}`, { method: "DELETE" });
      } else if (action === "load-history") {
        await loadHistory(button.dataset.kind, id, button);
        return;
      } else if (action === "view-photo") {
        await openPhoto(id, button);
        return;
      } else if (action === "close-account") {
        await api(`/api/users/${enc}/close`, { method: "POST", body: {} });
      } else {
        return;
      }
      localError(button, "");
      toast("Saved.");
      await refreshAll();
    } catch (err) {
      localError(button, err.message || "The request was refused");
    }
  }

  async function handleSubmit(event) {
    const form = event.target;
    if (!(form instanceof HTMLFormElement)) return;
    if (form.dataset.action) {
      event.preventDefault();
      await handleDynamicForm(form);
      return;
    }
    const id = form.id;
    if (!id) return;
    event.preventDefault();
    const values = formObject(form);
    try {
      if (id === "sign-in-form") {
        showErrorFor(id, "");
        const authView = $("#auth-view");
        const appView = $("#app-view");
        if (authView) authView.hidden = true;
        if (appView) appView.hidden = false;
        try {
          const data = await api("/api/auth/sign-in", { method: "POST", body: { email: values.email, password: values.password }, auth: false });
          saveTokens(data.access_token, data.refresh_token);
          const me = await api("/api/auth/me");
          await enterApp(me);
          form.reset();
        } catch (err) {
          if (authView) authView.hidden = false;
          if (appView) appView.hidden = true;
          throw err;
        }
      } else if (id === "forgot-form") {
        showErrorFor(id, "");
        showStatusFor(id, "");
        await api("/api/auth/forgot-password", { method: "POST", body: { email: values.email }, auth: false });
        showStatusFor(id, "If an account exists for that e-mail, a single-use reset link has been sent.");
      } else if (id === "bootstrap-form") {
        showErrorFor(id, "");
        await api("/api/auth/register-first-admin", { method: "POST", body: values, auth: false });
        showStatusFor("sign-in-form", "First administrator created. Sign in now.");
        const signInEmail = $("#sign-in-email");
        if (signInEmail) signInEmail.value = values.email;
        form.reset();
      } else if (id === "reset-form") {
        showErrorFor(id, "");
        const hash = window.location.hash || "";
        const prefix = "#reset=";
        if (!hash.startsWith(prefix)) throw new Error("This reset link is missing its token");
        const token = decodeURIComponent(hash.slice(prefix.length));
        await api("/api/auth/reset-password", { method: "POST", body: { token, new_password: values.new_password }, auth: false });
        window.history.replaceState(null, "", window.location.pathname);
        const panel = $("#reset-panel");
        if (panel) panel.hidden = true;
        showStatusFor("sign-in-form", "Password changed. Sign in with the new password.");
        form.reset();
      } else if (id === "pour-form") {
        showErrorFor(id, "");
        await api("/api/pours", { method: "POST", body: values });
        form.reset();
        toast("Pour opened.");
        await refreshAll();
      } else if (id === "pour-filter") {
        saveFilters();
        await loadPours();
      } else if (id === "inspection-form") {
        showErrorFor(id, "");
        const pourId = values.pour_id;
        await api(`/api/pours/${encodeURIComponent(pourId)}/inspections`, { method: "POST", body: { element: values.element, stage: values.stage } });
        form.reset();
        populatePourSelects();
        toast("Inspection request raised.");
        await refreshAll();
      } else if (id === "inspection-filter") {
        saveFilters();
        await loadInspections();
      } else if (id === "reading-form") {
        showErrorFor(id, "");
        const pourId = values.pour_id;
        await api(`/api/pours/${encodeURIComponent(pourId)}/temperature-readings`, {
          method: "POST",
          body: {
            taken_at: localDateTimeToIso(values.taken_at),
            point: values.point,
            concrete_temp_c: Number(values.concrete_temp_c),
            ambient_temp_c: Number(values.ambient_temp_c),
          },
        });
        form.reset();
        populatePourSelects();
        toast("Reading recorded.");
        await refreshAll();
      } else if (id === "removal-form") {
        showErrorFor(id, "");
        const pourId = values.pour_id;
        await api(`/api/pours/${encodeURIComponent(pourId)}/removal-requests`, { method: "POST", body: { element: values.element, reason: values.reason } });
        form.reset();
        populatePourSelects();
        toast("Removal request raised.");
        await refreshAll();
      } else if (id === "cylinder-set-form") {
        showErrorFor(id, "");
        const pourId = values.pour_id;
        await api(`/api/pours/${encodeURIComponent(pourId)}/cylinder-sets`, {
          method: "POST",
          body: {
            cylinder_count: Number(values.cylinder_count),
            cast_date: values.cast_date,
            required_strength_mpa: Number(values.required_strength_mpa),
            break_ages_days: state.breakAges.slice(),
          },
        });
        form.reset();
        state.breakAges = [];
        renderBreakAges();
        populatePourSelects();
        toast("Cylinder set cast.");
        await refreshAll();
      } else if (id === "ncr-form") {
        showErrorFor(id, "");
        const pourId = values.pour_id;
        await api(`/api/pours/${encodeURIComponent(pourId)}/non-conformances`, { method: "POST", body: { requirement: values.requirement, kind: values.kind } });
        form.reset();
        populatePourSelects();
        toast("Non-conformance raised.");
        await refreshAll();
      } else if (id === "preferences-form") {
        showErrorFor(id, "");
        for (const channel of ["smtp", "email", "webhook", "slack"]) {
          const box = $(`#pref-${channel}`);
          const enabled = !!(box && box.checked);
          const result = await api("/api/notifications/preferences", { method: "POST", body: { channel, enabled } });
          state.preferences[channel] = enabled;
          if (result.preferences) state.preferences = { ...state.preferences };
        }
        renderPreferences();
        toast("Notification preferences saved.");
        await loadNotices();
      } else if (id === "admin-notice-form") {
        showErrorFor(id, "");
        await api("/api/notifications/notify", {
          method: "POST",
          body: {
            recipient_id: values.recipient_id,
            kind: values.kind,
            subject: values.subject,
            message: values.message,
          },
        });
        form.reset();
        toast("Notice raised.");
        await loadNotices();
      } else if (id === "user-form") {
        showErrorFor(id, "");
        await api("/api/users", { method: "POST", body: values });
        form.reset();
        toast("User created.");
        await loadUsers();
        await refreshAll();
      } else if (id === "customer-form") {
        showErrorFor(id, "");
        const result = await api("/api/customers", { method: "POST", body: values });
        form.reset();
        toast(`Customer opened: ${result.name || values.name}`);
      } else if (id === "change-password-form") {
        showErrorFor(id, "");
        showStatusFor(id, "");
        const result = await api("/api/auth/change-password", {
          method: "POST",
          body: { current_password: values.current_password, new_password: values.new_password },
        });
        form.reset();
        showStatusFor(id, result.other_sessions_ended ? "Password changed; other sessions ended." : "Password changed.");
      } else if (id === "ask-form") {
        showErrorFor(id, "");
        const result = await api("/api/ask", { method: "POST", body: { question: values.question } });
        renderAnswer(result);
        form.reset();
      }
    } catch (err) {
      if (id === "sign-in-form" || id === "forgot-form" || id === "bootstrap-form" || id === "reset-form") {
        showErrorFor(id, err.message || "The request was refused");
      } else {
        showErrorFor(id, err.message || "The request was refused");
      }
    }
  }

  function renderAnswer(result) {
    const root = $("#ask-answer");
    if (!root) return;
    const citations = result.citations || [];
    const suggestions = result.suggestions || [];
    let html = `<div class="answer-text">${esc(result.answer || "")}</div>`;
    if (citations.length) {
      html += `<h3>Citations</h3><ul class="citation-list">${citations.map((c) => (
        `<li>${esc(typeof c === "string" ? c : (c.citation || `${c.record_type || "record"} ${c.record_id || ""}`))}</li>`
      )).join("")}</ul>`;
    }
    if (suggestions.length) {
      html += `<h3>You can ask</h3><ul class="citation-list">${suggestions.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>`;
    }
    root.innerHTML = html;
  }

  function renderBreakAges() {
    const chips = $("#break-ages-chips");
    if (!chips) return;
    chips.innerHTML = state.breakAges.map((age, index) => (
      `<span class="chip">${esc(age)} days <button type="button" data-action="remove-break-age" data-index="${index}">×</button></span>`
    )).join("");
  }

  function wireEvents() {
    document.addEventListener("submit", handleSubmit);

    document.addEventListener("click", async (event) => {
      const target = event.target;
      const button = target && target.closest ? target.closest("button[data-action]") : null;
      if (button && button.type !== "submit") {
        event.preventDefault();
        if (button.dataset.action === "remove-break-age") {
          const index = Number(button.dataset.index);
          if (Number.isInteger(index)) {
            state.breakAges.splice(index, 1);
            renderBreakAges();
          }
          return;
        }
        await handleDynamicButton(button);
        return;
      }
      if (target && target.id === "sign-out-btn") {
        event.preventDefault();
        try { await api("/api/auth/sign-out", { method: "POST", body: {} }); } catch (_e) { /* session already gone */ }
        clearSession();
        return;
      }
      if (target && target.id === "add-break-age") {
        event.preventDefault();
        const input = $("#cylinder-age");
        const value = input ? Number(input.value) : NaN;
        if (!Number.isInteger(value) || value < 1) {
          showErrorFor("cylinder-set-form", "Break age must be a whole number of days, one or more");
          return;
        }
        state.breakAges.push(value);
        if (input) input.value = "";
        renderBreakAges();
        return;
      }
      if (target && target.id === "send-open-btn") {
        event.preventDefault();
        try {
          showErrorFor("preferences-form", "");
          const result = await api("/api/notifications/send-open", { method: "POST", body: {} });
          const status = $("#send-open-status");
          if (status) status.textContent = `Sent ${result.sent}, failed ${result.failed}, still open ${result.open}.`;
          await loadNotices();
        } catch (err) {
          showErrorFor("preferences-form", err.message);
        }
        return;
      }
      if (target && target.id === "refresh-notices-btn") {
        event.preventDefault();
        try { await loadNotices(); } catch (err) { showErrorFor("preferences-form", err.message); }
        return;
      }
      if (target && target.id === "clear-pour-filter") {
        event.preventDefault();
        ["#filter-pour-reference", "#filter-pour-element", "#filter-pour-state", "#filter-pour-from", "#filter-pour-to"].forEach((id) => { const el = $(id); if (el) el.value = ""; });
        saveFilters();
        await loadPours();
        return;
      }
      if (target && target.id === "clear-inspection-filter") {
        event.preventDefault();
        ["#filter-inspection-pour", "#filter-inspection-element", "#filter-inspection-status", "#filter-inspection-from", "#filter-inspection-to"].forEach((id) => { const el = $(id); if (el) el.value = ""; });
        saveFilters();
        await loadInspections();
        return;
      }
    });

    document.addEventListener("change", async (event) => {
      const target = event.target;
      if (!target) return;
      if (["readings-pour", "removals-pour", "cylinder-sets-pour", "ncrs-pour"].includes(target.id)) {
        try {
          if (target.id === "readings-pour") await loadReadings();
          if (target.id === "removals-pour") await loadRemovals();
          if (target.id === "cylinder-sets-pour") await loadCylinderSets();
          if (target.id === "ncrs-pour") await loadNcrs();
        } catch (err) {
          toast(err.message);
        }
      }
      if (target.closest && target.closest("#pour-filter, #inspection-filter")) {
        saveFilters();
      }
    });
  }

  function showResetPanelIfNeeded() {
    const hash = window.location.hash || "";
    const panel = $("#reset-panel");
    if (hash.startsWith("#reset=") && panel) {
      panel.hidden = false;
      const auth = $("#auth-view");
      if (auth) auth.hidden = false;
      const app = $("#app-view");
      if (app) app.hidden = true;
    }
  }

  async function init() {
    wireEvents();
    renderBreakAges();
    showResetPanelIfNeeded();
    await maybeResumeSession();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
