"use strict";

const STORE_KEY = "pour_platform_tokens_v1";
let tokens = null;
let sessionInfo = null;

const GRADES = ["C20/25", "C25/30", "C30/37", "C35/45", "C40/50", "C45/55", "C50/60", "C60/75"];
const SETTING_KEYS = ["striking_floor_hours", "striking_floor_special_hours", "striking_surface_min_nmm2",
  "maturity_datum_c", "maturity_reference_c", "maturity_a_days", "maturity_b", "mass_core_limit_c",
  "mass_diff_limit_c", "volume_minor_percent", "volume_major_percent", "acceptance_single_delta",
  "acceptance_single_ratio", "acceptance_age_days"];

function saveTokens(t) {
  tokens = t;
  if (t) sessionStorage.setItem(STORE_KEY, JSON.stringify(t));
  else sessionStorage.removeItem(STORE_KEY);
}
function loadTokens() {
  try { tokens = JSON.parse(sessionStorage.getItem(STORE_KEY) || "null"); } catch (_) { tokens = null; }
  return tokens;
}
function newKey() {
  if (globalThis.crypto && crypto.randomUUID) return crypto.randomUUID();
  return "k-" + Date.now() + "-" + Math.random().toString(36).slice(2);
}
async function rawJson(path, opts = {}, withAuth = true) {
  const headers = new Headers(opts.headers || {});
  if (withAuth && tokens && tokens.access_token) headers.set("Authorization", "Bearer " + tokens.access_token);
  const resp = await fetch(path, { ...opts, headers });
  const ct = resp.headers.get("content-type") || "";
  let body = null;
  if (ct.includes("application/json")) { try { body = await resp.json(); } catch (_) { body = null; } }
  else { try { body = { detail: await resp.text() }; } catch (_) {} }
  return { resp, body };
}
async function refreshTokens() {
  if (!tokens || !tokens.refresh_token) return false;
  const body = JSON.stringify({ refresh_token: tokens.refresh_token });
  const { resp, body: data } = await rawJson("/api/auth/refresh", { method: "POST", headers: { "Content-Type": "application/json" }, body }, false);
  if (!resp.ok || !data) return false;
  saveTokens({ ...tokens, ...data });
  return true;
}
/* A 401 triggers the refresh call and re-sends the SAME request with the SAME idempotency key and values. */
async function api(path, opts = {}) {
  let res = await rawJson(path, opts, true);
  if (res.resp.status === 401 && tokens && tokens.refresh_token) {
    const ok = await refreshTokens();
    if (ok) res = await rawJson(path, opts, true);
    else { await clearSessionAndPage(); return res; }
  }
  return res;
}
async function apiJson(path, method, payload) {
  const opts = { method: method || "POST", headers: { "Content-Type": "application/json" } };
  if (payload !== undefined) opts.body = JSON.stringify(payload);
  const { resp, body } = await api(path, opts);
  if (!resp.ok) throw new Error(detailOf(body, resp.status));
  return body;
}
async function apiForm(path, formData) {
  const { resp, body } = await api(path, { method: "POST", body: formData });
  if (!resp.ok) throw new Error(detailOf(body, resp.status));
  return body;
}
async function apiBlob(path) {
  const headers = new Headers();
  if (tokens && tokens.access_token) headers.set("Authorization", "Bearer " + tokens.access_token);
  const resp = await fetch(path, { headers });
  if (resp.status === 401 && tokens && tokens.refresh_token) {
    const ok = await refreshTokens();
    if (!ok) { await clearSessionAndPage(); throw new Error("Session ended. Sign in again."); }
    return apiBlob(path);
  }
  if (!resp.ok) {
    let msg = "HTTP " + resp.status;
    try { const j = await resp.json(); msg = detailOf(j, resp.status); } catch (_) {}
    throw new Error(msg);
  }
  return resp.blob();
}
function detailOf(body, status) {
  if (!body) return "Request failed (HTTP " + status + ")";
  if (typeof body.detail === "string") return body.detail;
  if (Array.isArray(body.detail)) return body.detail.map(x => (x.loc || []).slice(-1)[0] + ": " + x.msg).join("; ");
  if (body.detail) return JSON.stringify(body.detail);
  if (body.error) return body.error;
  return "Request failed (HTTP " + status + ")";
}
function setError(elOrForm, msg) {
  const form = elOrForm.matches && elOrForm.matches("form") ? elOrForm : elOrForm.closest("form") || elOrForm;
  let p = form.querySelector ? form.querySelector("[data-error]") : null;
  if (!p && form.id) p = document.querySelector("#" + form.id + " [data-error]");
  if (!p) return;
  p.classList.remove("hint");
  p.classList.add("error");
  p.textContent = msg || "";
}
function setSuccess(form, msg) {
  const p = form.querySelector("[data-error]");
  if (!p) return;
  p.classList.remove("error");
  p.classList.add("hint");
  p.textContent = msg || "";
}
function clearErrors() {
  document.querySelectorAll("[data-error]").forEach(p => { p.textContent = ""; p.classList.remove("hint"); p.classList.add("error"); });
}
function labelText(key) {
  return String(key || "").replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase());
}
function formatCell(value) {
  if (value === null || value === undefined) return "—";
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (typeof value === "number") return String(value);
  if (Array.isArray(value)) {
    if (value.every(v => v === null || typeof v !== "object")) return value.join(", ") || "—";
    return value.map(v => formatCell(v)).join("; ");
  }
  if (typeof value === "object") {
    const keys = Object.keys(value).slice(0, 4);
    return keys.map(k => labelText(k) + ": " + formatCell(value[k])).join("; ");
  }
  const text = String(value);
  return text.length > 800 ? text.slice(0, 800) + "…" : text;
}
function isSimpleArray(value) {
  return Array.isArray(value) && value.every(v => v === null || typeof v !== "object" || Array.isArray(v));
}
function escapeHtml(text) {
  return String(text == null ? "" : text).replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}
function openCitationUrl(url) {
  const raw = String(url || "");
  const [pathPart, fragment] = raw.split("#");
  let page = "1", section = "";
  try {
    const parsed = new URL(pathPart, window.location.origin);
    page = parsed.searchParams.get("page") || "1";
    section = parsed.searchParams.get("section") || "";
  } catch (_) {
    const m = String(fragment || "").match(/page=(\d+)/);
    if (m) page = m[1];
  }
  return apiBlob(pathPart).then(blob => {
    if ((blob.type || "").includes("pdf")) {
      // Open the original PDF at the cited page (and search the cited section text).
      let objUrl = URL.createObjectURL(blob) + "#page=" + encodeURIComponent(page);
      if (section) objUrl += "&search=" + encodeURIComponent(section);
      window.open(objUrl, "_blank", "noopener");
      setTimeout(() => URL.revokeObjectURL(objUrl), 60000);
      return;
    }
    if ((blob.type || "").startsWith("text/") || /\.(md|txt|csv|json)$/i.test(pathPart)) {
      // Section anchor in a rendered copy of the original text, so a text citation opens at the quoted place.
      return blob.text().then(text => {
        let marked = escapeHtml(text);
        const secEsc = escapeHtml(section);
        if (secEsc) {
          const idx = marked.toLowerCase().indexOf(secEsc.toLowerCase());
          if (idx >= 0) {
            marked = marked.slice(0, idx) + '<a id="cited-place"></a><mark>' + marked.slice(idx, idx + secEsc.length)
              + "</mark>" + marked.slice(idx + secEsc.length);
          }
        }
        const html = '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Cited place</title>' +
          '<style>body{font-family:system-ui,Arial,sans-serif;margin:1rem;line-height:1.5;color:#111827;background:#fff}' +
          'pre{white-space:pre-wrap;word-break:break-word}mark{background:#fde68a;color:#111827}</style></head><body>' +
          '<p>Cited place: page ' + escapeHtml(page) + (secEsc ? " — " + secEsc : "") + '</p>' +
          '<pre>' + marked + '</pre></body></html>';
        const objUrl = URL.createObjectURL(new Blob([html], { type: "text/html" })) + "#cited-place";
        window.open(objUrl, "_blank", "noopener");
        setTimeout(() => URL.revokeObjectURL(objUrl), 60000);
      });
    }
    const objUrl = URL.createObjectURL(blob);
    window.open(objUrl, "_blank", "noopener");
    setTimeout(() => URL.revokeObjectURL(objUrl), 60000);
  }).catch(e => alert(e.message || String(e)));
}
function citationButton(url) {
  const b = document.createElement("button");
  b.type = "button"; b.className = "secondary"; b.textContent = "Open at cited place";
  b.addEventListener("click", () => openCitationUrl(url));
  return b;
}
function buildTableView(rows) {
  const table = document.createElement("table");
  table.className = "data-view";
  const keys = [];
  for (const row of rows) {
    if (row && typeof row === "object" && !Array.isArray(row)) {
      for (const k of Object.keys(row)) if (!keys.includes(k)) keys.push(k);
    }
  }
  const thead = document.createElement("thead");
  const tr = document.createElement("tr");
  for (const k of keys) {
    const th = document.createElement("th"); th.scope = "col"; th.textContent = labelText(k); tr.appendChild(th);
  }
  thead.appendChild(tr); table.appendChild(thead);
  const tbody = document.createElement("tbody");
  for (const row of rows) {
    const trb = document.createElement("tr");
    for (const k of keys) {
      const td = document.createElement("td");
      const v = row && typeof row === "object" ? row[k] : null;
      if (typeof v === "string" && (k.endsWith("_url") || k === "open_url")) td.appendChild(citationButton(v));
      else if (v && typeof v === "object") td.appendChild(buildView(v));
      else td.textContent = formatCell(v);
      trb.appendChild(td);
    }
    tbody.appendChild(trb);
  }
  table.appendChild(tbody);
  return table;
}
function buildView(value) {
  if (value === null || value === undefined) {
    const span = document.createElement("span"); span.textContent = "—"; return span;
  }
  if (Array.isArray(value)) {
    if (!value.length) { const p = document.createElement("span"); p.textContent = "None"; return p; }
    if (isSimpleArray(value)) {
      const ul = document.createElement("ul"); ul.className = "record-list";
      for (const item of value) { const li = document.createElement("li"); li.textContent = formatCell(item); ul.appendChild(li); }
      return ul;
    }
    return buildTableView(value);
  }
  if (typeof value === "object") {
    const wrap = document.createElement("div"); wrap.className = "structured-view";
    const dl = document.createElement("dl"); dl.className = "view-grid";
    for (const [k, v] of Object.entries(value)) {
      if (v === undefined) continue;
      const dt = document.createElement("dt"); dt.textContent = labelText(k);
      const dd = document.createElement("dd");
      if (typeof v === "string" && (k.endsWith("_url") || k === "open_url")) dd.appendChild(citationButton(v));
      else if (typeof v === "string" && k === "citation") { const span = document.createElement("span"); span.textContent = v; dd.appendChild(span); }
      else if (v && typeof v === "object") dd.appendChild(buildView(v));
      else dd.textContent = formatCell(v);
      dl.appendChild(dt); dl.appendChild(dd);
    }
    wrap.appendChild(dl);
    return wrap;
  }
  const span = document.createElement("span");
  span.textContent = formatCell(value);
  return span;
}
function showOutput(id, data) {
  const el = document.getElementById(id);
  if (!el) return;
  el.innerHTML = "";
  if (typeof data === "string") {
    const p = document.createElement("p"); p.textContent = data; el.appendChild(p);
  } else {
    el.appendChild(buildView(data));
  }
}
function lines(text) {
  return String(text || "").split(/\r?\n/).map(s => s.trim()).filter(Boolean);
}
function csList(text) {
  return String(text || "").split(",").map(s => s.trim()).filter(s => s !== "").map(Number);
}
function parseJsonField(text, label) {
  try { return JSON.parse(String(text || "null")); }
  catch (e) { throw new Error(label + " must be valid JSON: " + e.message); }
}
function isoOrValue(v) {
  if (!v) return v;
  if (/[zZ]|[+-]\d\d:?\d\d$/.test(v)) return v;
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(v)) {
    const d = new Date(v);
    if (!isNaN(d.getTime())) return d.toISOString();
  }
  return v;
}
function formValues(form) {
  const out = {};
  for (const el of form.elements) {
    if (!el.name || el.disabled) continue;
    const name = el.name;
    if (el.type === "checkbox") out[name] = el.checked;
    else if (el.type === "file") out[name] = el.files && el.files[0] ? el.files[0] : null;
    else if (el.value !== "") out[name] = el.value;
  }
  return out;
}
function downloadBase64File(fileName, b64) {
  const bytes = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
  const blob = new Blob([bytes]);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = fileName || "export";
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}
function downloadBlob(blob, fileName) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = fileName || "download";
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}
function setOptions(select, items, labelFn) {
  if (!select) return;
  const old = select.value;
  select.innerHTML = "";
  const blank = document.createElement("option");
  blank.value = ""; blank.textContent = "— pick from the list —";
  if (!select.required) blank.selected = true;
  select.appendChild(blank);
  for (const item of items) {
    const opt = document.createElement("option");
    opt.value = item.id;
    opt.textContent = labelFn(item);
    select.appendChild(opt);
  }
  if (old && [...select.options].some(o => o.value === old)) select.value = old;
}
function fillStaticSelects() {
  document.querySelectorAll('select[data-source="setting-keys"]').forEach(s => {
    s.innerHTML = SETTING_KEYS.map(k => `<option value="${k}">${k}</option>`).join("");
  });
  document.querySelectorAll('select[data-source="grades"]').forEach(s => {
    s.innerHTML = GRADES.map(g => `<option value="${g}">${g}</option>`).join("");
  });
}

/* ---------- session and role visibility ---------- */
function applyRoleVisibility() {
  const roles = new Set(sessionInfo ? (sessionInfo.roles || []) : []);
  if (sessionInfo && sessionInfo.customer_id) { /* roles list contains project roles */ }
  document.querySelectorAll(".signed-only").forEach(el => { el.hidden = !sessionInfo; });
  document.querySelectorAll("[data-roles]").forEach(el => {
    const needed = String(el.dataset.roles || "").split(",").map(s => s.trim()).filter(Boolean);
    if (!sessionInfo) { el.hidden = true; return; }
    const ok = roles.has("admin") || needed.some(r => roles.has(r));
    el.hidden = !ok;
  });
  const out = document.getElementById("btn-logout");
  if (out) out.hidden = !sessionInfo;
  document.getElementById("signed-in-as").textContent = sessionInfo
    ? (sessionInfo.name || sessionInfo.email) + " — " + (sessionInfo.email || "") + (sessionInfo.customer_id ? "" : " (no organisation yet)")
    : "Not signed in";
}
async function loadSession() {
  if (!tokens || !tokens.access_token) { sessionInfo = null; applyRoleVisibility(); return; }
  try {
    const info = await apiJson("/api/auth/session", "GET");
    sessionInfo = info;
    applyRoleVisibility();
    await refreshLookups();
  } catch (e) {
    await clearSessionAndPage();
  }
}
async function clearSessionAndPage() {
  saveTokens(null);
  sessionInfo = null;
  lookupCache = {};
  applyRoleVisibility();
  // Clear everything the last person saw, including rendered records and pick-lists.
  document.querySelectorAll(".record-list").forEach(ul => { ul.innerHTML = ""; });
  document.querySelectorAll(".output").forEach(div => { div.innerHTML = ""; });
  document.querySelectorAll("p.hint[id$='-output'], p.hint[id^='ai-']").forEach(p => { p.textContent = ""; });
  document.querySelectorAll("select").forEach(sel => {
    if (["setting-keys", "grades"].includes(sel.dataset.source || "")) return;
    sel.innerHTML = "";
  });
  document.querySelectorAll("form").forEach(f => { if (!["form-login", "form-register"].includes(f.id)) f.reset(); });
  document.querySelectorAll("[data-state-note]").forEach(p => { p.textContent = ""; });
  clearErrors();
}
async function logout() {
  try { if (tokens && tokens.access_token) await apiJson("/api/auth/logout", "POST", {}); } catch (_) {}
  await clearSessionAndPage();
}

/* ---------- lookups ---------- */
let lookupCache = {};
async function refreshLookups() {
  if (!sessionInfo) return;
  fillStaticSelects();
  try {
    const projects = await apiJson("/api/projects", "GET");
    lookupCache.projects = projects.projects || [];
    document.querySelectorAll('select[data-source="projects"]').forEach(s => setOptions(s, lookupCache.projects, p => p.name + " — " + p.site_name));
    renderProjectsList();
  } catch (_) {}
  try {
    const pours = await apiJson("/api/pours", "GET");
    lookupCache.pours = pours.pours || [];
    document.querySelectorAll('select[data-source="pours"]').forEach(s => setOptions(s, lookupCache.pours, p => p.element_name + " — " + p.location + " (" + p.status + ")"));
    renderPoursList();
  } catch (_) {}
  const projectId = (document.getElementById("select-ir-project") || {}).value;
  try {
    let irs = [];
    for (const p of (lookupCache.projects || [])) {
      const reg = await apiJson("/api/registers?register=inspection_requests_by_age&project_id=" + encodeURIComponent(p.project_id || p.id) + "&limit=500", "GET").catch(() => null);
      if (reg && reg.rows) irs = irs.concat(reg.rows.map(r => ({ ...r, id: r.ir_id, ir_id: r.ir_id, label: r.ir_number + " — " + (r.status || "") + (r.pour_id ? "" : "") })));
    }
    lookupCache.inspection_requests = irs;
    document.querySelectorAll('select[data-source="inspection_requests"]').forEach(s => setOptions(s, lookupCache.inspection_requests, r => r.label));
  } catch (_) {}
  try {
    const ncrs = await apiJson("/api/nonconformances", "GET");
    lookupCache.nonconformances = (ncrs.records || []).map(r => ({ ...r, label: r.ncr_number + " — " + r.status + " — " + (r.defect_type || "") }));
    document.querySelectorAll('select[data-source="nonconformances"]').forEach(s => setOptions(s, lookupCache.nonconformances, r => r.label));
    renderNcrsList();
    const ncrOpt = document.getElementById("select-ncr");
    if (ncrOpt) setOptions(ncrOpt, lookupCache.nonconformances, r => r.label);
  } catch (_) {}
  try {
    const diaries = await apiJson("/api/diaries", "GET");
    lookupCache.diaries = (diaries.diaries || []).map(r => ({ ...r, label: r.site_name + " — " + r.diary_date + " (" + r.status + ")" }));
    document.querySelectorAll('select[data-source="diaries"]').forEach(s => setOptions(s, lookupCache.diaries, r => r.label));
    renderDiariesList();
  } catch (_) {}
  try {
    const members = await apiJson("/api/admin/members", "GET");
    lookupCache.members = members.members || [];
    document.querySelectorAll('select[data-source="members"]').forEach(s => setOptions(s, lookupCache.members, m => (m.name || m.email) + " — " + (m.email || "") + (m.blocked ? " (closed)" : "")));
    renderMembersList();
  } catch (_) {}
  try {
    const notices = await apiJson("/api/notifications", "GET");
    lookupCache.notices = (notices.notices || []).map(n => ({ ...n, label: (n.subject || n.kind) + " — " + n.delivery_state + (n.read ? " (read)" : " (unread)") }));
    const sel = document.getElementById("select-notice");
    if (sel) setOptions(sel, lookupCache.notices, n => n.label);
    renderNoticesList(notices);
  } catch (_) {}
  try {
    const reg = await apiJson("/api/registers?register=tests_due_28d&limit=500", "GET");
    lookupCache.cylinder_tests = (reg.rows || []).map(r => ({ ...r, id: r.test_id, label: (r.grade || "") + " — " + (r.sampling_date || "") + " — " + (r.average_strength_nmm2 || "") + " N/mm2" }));
    document.querySelectorAll('select[data-source="cylinder_tests"]').forEach(s => setOptions(s, lookupCache.cylinder_tests, r => r.label));
    const selTest = document.getElementById("select-test");
    if (selTest) setOptions(selTest, lookupCache.cylinder_tests, r => r.label);
  } catch (_) {}
  // Detail-backed pick-lists: readings, approvals, exceedances and evidence are chosen by name,
  // never by typing an internal id. Records are read from the product's own pour views.
  const readings = [], approvalRequests = [], approvals = [], exceedances = [];
  const evidence = (lookupCache.evidence || []).slice();
  lookupCache.pourDetails = {};
  lookupCache.irDetails = {};
  for (const p of (lookupCache.pours || [])) {
    try {
      const d = await apiJson("/api/pours/" + encodeURIComponent(p.pour_id), "GET");
      lookupCache.pourDetails[p.pour_id] = d;
      for (const r of ((d.temperature_monitoring || {}).readings || [])) {
        readings.push({ id: r.reading_id, label: p.element_name + " — " + (r.label || ("reading " + r.reading_order)) });
      }
      for (const a of (d.approval_requests || [])) approvalRequests.push({ id: a.approval_request_id, label: a.label || ("Approval request — " + a.status) });
      for (const a of (d.approvals || [])) approvals.push({ id: a.approval_id, label: a.label || ("Approval — " + a.status) });
      for (const e of (d.temperature_holds || [])) {
        exceedances.push({ id: e.exceedance_id, label: p.element_name + " — arrival " + e.arrival_temperature_c + " C / limit " + e.limit_temperature_c + " C — " + (e.decision || e.status || "hold"), status: e.status, requires_decision: e.requires_decision });
      }
      for (const ev of (d.evidence || [])) {
        if (!evidence.some(x => x.id === ev.evidence_id)) {
          evidence.push({ ...ev, id: ev.evidence_id, label: ev.original_filename + " — " + (ev.description || "") + " (" + ev.record_type + ")" + (ev.is_current ? "" : " [replaced]") });
        }
      }
    } catch (_) {}
  }
  lookupCache.readings = readings;
  lookupCache.approval_requests = approvalRequests;
  lookupCache.approvals = approvals;
  lookupCache.exceedances = exceedances;
  lookupCache.evidence = evidence;
  document.querySelectorAll('select[data-source="readings"]').forEach(s => setOptions(s, readings, r => r.label));
  document.querySelectorAll('select[data-source="approval_requests"]').forEach(s => setOptions(s, approvalRequests, r => r.label));
  document.querySelectorAll('select[data-source="approvals"]').forEach(s => setOptions(s, approvals, r => r.label));
  document.querySelectorAll('select[data-source="exceedances"]').forEach(s => setOptions(s, exceedances, r => r.label));
  document.querySelectorAll('select[data-source="evidence"]').forEach(s => setOptions(s, evidence, r => r.label));
  lookupCache.documents = [];
  for (const project of (lookupCache.projects || [])) {
    try {
      const d = await apiJson("/api/projects/" + encodeURIComponent(project.project_id || project.id) + "/documents", "GET");
      lookupCache.documents = lookupCache.documents.concat((d.documents || []).map(x => ({ ...x, id: x.document_id, label: x.title + " — " + x.document_type + (x.text_incomplete ? " (text cut)" : "") })));
    } catch (_) {}
  }
  document.querySelectorAll('select[data-source="documents"]').forEach(s => setOptions(s, lookupCache.documents || [], r => r.label));
  await applyStateRules();
}

/* ---------- state-aware controls ---------- */
const NCR_STATUS_ORDER = ["RAISED", "ACKNOWLEDGED", "DISPOSITION PROPOSED", "DISPOSITION REVIEWED",
  "APPROVED", "IMPLEMENTING", "VERIFYING", "CLOSED"];

function stateNoteEl(form) {
  let el = form.querySelector("[data-state-note]");
  if (!el) {
    el = document.createElement("p");
    el.className = "state-note";
    el.setAttribute("role", "status");
    el.setAttribute("data-state-note", "");
    const submit = form.querySelector('button[type="submit"]');
    if (submit && submit.parentNode === form) submit.insertAdjacentElement("afterend", el);
    else form.appendChild(el);
  }
  return el;
}
function setFormAllowed(form, allowed, reason) {
  if (!form) return;
  form.querySelectorAll("input, select, textarea, button").forEach(c => {
    // Keep the record picker itself usable so the user can choose another record.
    const isPicker = !!(c.matches && c.matches("select[data-source]") && (c.name || "").endsWith("_id"));
    c.disabled = !allowed && !isPicker;
  });
  stateNoteEl(form).textContent = allowed ? "" : (reason || "This record cannot take this action now.");
  form.dataset.stateBlocked = allowed ? "false" : "true";
}
function fieldVal(form, name) {
  const el = form.querySelector(`[name="${name}"]`);
  return el ? String(el.value || "") : "";
}
function pourOf(pid) {
  return (lookupCache.pourDetails && lookupCache.pourDetails[pid]) ||
    (lookupCache.pours || []).find(p => p.pour_id === pid) || null;
}
async function irDetail(id) {
  if (!id) return null;
  lookupCache.irDetails = lookupCache.irDetails || {};
  if (lookupCache.irDetails[id]) return lookupCache.irDetails[id];
  try {
    const d = await apiJson("/api/inspection-requests/" + encodeURIComponent(id), "GET");
    lookupCache.irDetails[id] = d;
    registerEvidence(d.evidence || []);
    return d;
  } catch (_) { return null; }
}
function registerEvidence(items) {
  lookupCache.evidence = lookupCache.evidence || [];
  let changed = false;
  for (const ev of items || []) {
    if (!lookupCache.evidence.some(x => x.id === ev.evidence_id)) {
      lookupCache.evidence.push({ ...ev, id: ev.evidence_id, label: ev.original_filename + " — " + (ev.description || "") + " (" + ev.record_type + ")" + (ev.is_current ? "" : " [replaced]") });
      changed = true;
    }
  }
  if (changed) {
    document.querySelectorAll('select[data-source="evidence"]').forEach(s => setOptions(s, lookupCache.evidence, r => r.label));
  }
}
function itemOf(cacheName, id, idField) {
  const rows = lookupCache[cacheName] || [];
  return rows.find(r => (r[idField] || r.id) === id) || null;
}
async function applyStateRules() {
  if (!sessionInfo) return;
  const pourClosed = (pid) => {
    const p = pourOf(pid);
    return !!(p && p.status === "closed");
  };
  const closedReason = "A closed pour takes no new work. Raise a new non-conformance or reopen the pour with a reason.";
  for (const form of document.querySelectorAll("form")) {
    const fid = form.id;
    // Pour-state controlled forms
    const pourControlled = {
      "form-start-pour": "start", "form-finish-pour": "finish", "form-close-pour": "close",
      "form-reopen-pour": "reopen", "form-create-ir": "newwork", "form-temperatures": "newwork",
      "form-early-strength": "newwork", "form-striking": "newwork", "form-approval-request": "newwork",
      "form-exceedance": "newwork", "form-cylinder-tests": "newwork", "form-acceptance": "newwork",
      "form-curing-time": "newwork",
    }[fid];
    if (pourControlled) {
      const pid = fieldVal(form, "pour_id");
      if (!pid) { setFormAllowed(form, true, ""); continue; }
      const p = pourOf(pid);
      if (!p) continue;
      if (fid === "form-curing-time") continue; // reading calculation, no pour state lock
      if (p.status === "closed") { setFormAllowed(form, false, closedReason); continue; }
      if (pourControlled === "start") {
        const cond = p.closing_conditions || {};
        if (p.status === "in_progress" || p.status === "finished") setFormAllowed(form, false, "The pour has already been started (" + p.status + ").");
        else if (!("closing_conditions" in p) || cond.inspection_accepted) setFormAllowed(form, true, "");
        else setFormAllowed(form, false, "Pour is held: no ACCEPTED inspection result exists yet.");
      } else if (pourControlled === "finish") {
        if (p.status === "in_progress") setFormAllowed(form, true, "");
        else setFormAllowed(form, false, "The pour can be finished only while it is in progress; it is " + p.status + ".");
      } else if (pourControlled === "close") {
        const cond = p.closing_conditions || {};
        const missing = [];
        if (!cond.inspection_accepted) missing.push("inspection not accepted");
        if (!cond.strength_accepted) missing.push("28-day strength not accepted");
        if (!cond.all_ncrs_closed) missing.push("non-conformances not all closed");
        setFormAllowed(form, missing.length === 0, missing.length ? "Cannot close: " + missing.join("; ") + "." : "");
      } else if (pourControlled === "reopen") {
        if (p.status === "closed") setFormAllowed(form, true, "");
        else setFormAllowed(form, false, "Only a closed pour can be reopened; it is " + p.status + ".");
      } else {
        setFormAllowed(form, true, "");
      }
      continue;
    }
    // Correction and export forms stay available at every stage.
    if (["form-correct-pour", "form-pour-export", "form-striking-export", "form-correct-reading",
         "form-correct-test", "form-correct-ir", "form-correct-ir-result", "form-ir-export",
         "form-ir-evidence", "form-pour-evidence", "form-correct-ncr", "form-ncr-evidence",
         "form-ncr-export", "form-diary-correct", "form-diary-evidence", "form-diary-export",
         "form-export-cylinder-tests", "form-plan-pour", "form-create-ncr", "form-create-diary"].includes(fid)) {
      setFormAllowed(form, true, "");
      continue;
    }
    if (fid === "form-ir-result") {
      const irId = fieldVal(form, "ir_id");
      if (!irId) { setFormAllowed(form, true, ""); continue; }
      const d = await irDetail(irId);
      if (!d) continue;
      const irRow = (lookupCache.inspection_requests || []).find(x => x.ir_id === irId);
      const pour = irRow && irRow.pour_id ? pourOf(irRow.pour_id) : null;
      if (pour && pour.status === "closed") setFormAllowed(form, false, closedReason);
      else if (d.result) setFormAllowed(form, false, "A result is already recorded for this request; use correct-result with a reason.");
      else setFormAllowed(form, true, "");
      continue;
    }
    if (fid === "form-approval-decide") {
      const rid = fieldVal(form, "approval_request_id");
      if (!rid) { setFormAllowed(form, true, ""); continue; }
      const req = itemOf("approval_requests", rid, "approval_request_id");
      if (!req) continue;
      if (req.status === "pending") setFormAllowed(form, true, "");
      else setFormAllowed(form, false, "Only a pending approval request can be decided; it is " + req.status + ".");
      continue;
    }
    if (fid === "form-approval-withdraw") {
      const aid = fieldVal(form, "approval_id");
      if (!aid) { setFormAllowed(form, true, ""); continue; }
      const appr = itemOf("approvals", aid, "approval_id");
      if (!appr) continue;
      if (appr.status === "active") setFormAllowed(form, true, "");
      else setFormAllowed(form, false, "Only an active approval can be withdrawn; it is " + appr.status + ".");
      continue;
    }
    if (fid === "form-exceedance-decision") {
      const eid = fieldVal(form, "exceedance_id");
      if (!eid) { setFormAllowed(form, true, ""); continue; }
      const ex = itemOf("exceedances", eid, "exceedance_id");
      if (!ex) continue;
      if (ex.status === "hold") setFormAllowed(form, true, "");
      else setFormAllowed(form, false, "This exceedance has already been decided (" + ex.status + "); a second decision is refused.");
      continue;
    }
    if (fid === "form-ncr-transition") {
      const nid = fieldVal(form, "ncr_id");
      if (!nid) { setFormAllowed(form, true, ""); continue; }
      const ncr = (lookupCache.nonconformances || []).find(n => n.ncr_id === nid);
      if (!ncr) continue;
      const idx = NCR_STATUS_ORDER.indexOf(ncr.status);
      if (idx < 0 || idx >= NCR_STATUS_ORDER.length - 1) {
        setFormAllowed(form, false, "The non-conformance is CLOSED; it cannot move to another status.");
      } else {
        const next = NCR_STATUS_ORDER[idx + 1];
        const targetSel = form.querySelector('[name="target_status"]');
        if (targetSel) {
          let found = false;
          for (const opt of targetSel.options) {
            opt.disabled = opt.value !== next;
            if (opt.value === next) found = true;
          }
          if (found) targetSel.value = next;
        }
        setFormAllowed(form, true, "");
        stateNoteEl(form).textContent = "Current status " + ncr.status + "; the only permitted next step is " + next + ".";
      }
      continue;
    }
    if (fid === "form-diary-confirm" || fid === "form-diary-close") {
      const did = fieldVal(form, "diary_id");
      if (!did) { setFormAllowed(form, true, ""); continue; }
      const diary = (lookupCache.diaries || []).find(d => d.diary_id === did);
      if (!diary) continue;
      if (diary.status === "closed") setFormAllowed(form, false, "This diary is closed and takes no new work.");
      else setFormAllowed(form, true, "");
      continue;
    }
    if (fid === "form-evidence-replace") {
      const eid = fieldVal(form, "evidence_id");
      if (!eid) { setFormAllowed(form, true, ""); continue; }
      const ev = itemOf("evidence", eid, "evidence_id");
      if (!ev) continue;
      if (ev.is_current === false) setFormAllowed(form, false, "This original was already replaced; add a replacement against the current file.");
      else setFormAllowed(form, true, "");
      continue;
    }
  }
}
/* ---------- renderers ---------- */
function renderProjectsList() {
  const ul = document.getElementById("projects-list");
  if (!ul) return;
  ul.innerHTML = "";
  for (const p of (lookupCache.projects || [])) {
    const li = document.createElement("li");
    li.textContent = p.name + " — " + p.site_name + " — " + p.timezone + (p.authorised_exceedance_role ? " — exceedance role: " + p.authorised_exceedance_role : "");
    ul.appendChild(li);
  }
}
function renderPoursList() {
  const ul = document.getElementById("pours-list");
  if (!ul) return;
  ul.innerHTML = "";
  for (const p of (lookupCache.pours || [])) {
    const li = document.createElement("li");
    li.textContent = p.element_name + " — " + p.location + " — " + p.concrete_grade + " — " + p.status
      + " — net " + (p.net_planned_volume_m3 ?? "not given") + " m3" + (p.hold_reason ? " — hold: " + p.hold_reason : "");
    const b = document.createElement("button");
    b.type = "button"; b.className = "secondary"; b.textContent = "Show";
    b.addEventListener("click", () => { const sel = document.getElementById("select-pour-detail"); if (sel) sel.value = p.pour_id; readPour(); });
    li.appendChild(document.createTextNode(" ")); li.appendChild(b);
    ul.appendChild(li);
  }
}
function renderNcrsList() {
  const ul = document.getElementById("ncrs-list");
  if (!ul) return;
  ul.innerHTML = "";
  for (const n of (lookupCache.nonconformances || [])) {
    const li = document.createElement("li");
    li.textContent = n.ncr_number + " — " + n.status + " — " + (n.severity || "") + " — " + (n.defect_type || "") + " — " + (n.location || "");
    const b = document.createElement("button");
    b.type = "button"; b.className = "secondary"; b.textContent = "Show";
    b.addEventListener("click", () => { const sel = document.getElementById("select-ncr"); if (sel) sel.value = n.ncr_id; readNcr(); });
    li.appendChild(document.createTextNode(" ")); li.appendChild(b);
    ul.appendChild(li);
  }
}
function renderDiariesList() {
  const ul = document.getElementById("diaries-list");
  if (!ul) return;
  ul.innerHTML = "";
  for (const d of (lookupCache.diaries || [])) {
    const li = document.createElement("li");
    li.textContent = d.site_name + " — " + d.diary_date + " — " + d.status;
    const b = document.createElement("button");
    b.type = "button"; b.className = "secondary"; b.textContent = "Show";
    b.addEventListener("click", () => { const sel = document.getElementById("select-diary"); if (sel) sel.value = d.diary_id; readDiary(); });
    li.appendChild(document.createTextNode(" ")); li.appendChild(b);
    ul.appendChild(li);
  }
}
function renderMembersList() {
  const ul = document.getElementById("members-list");
  if (!ul) return;
  ul.innerHTML = "";
  for (const m of (lookupCache.members || [])) {
    const li = document.createElement("li");
    const roles = (m.project_roles || []).map(r => r.project_role).join(", ");
    li.textContent = (m.name || m.email) + " — " + (m.email || "") + " — " + (m.membership_role || "") + (roles ? " — " + roles : "") + (m.blocked ? " (closed)" : "");
    ul.appendChild(li);
  }
}
function renderNoticesList(data) {
  const ul = document.getElementById("notices-list");
  if (!ul) return;
  ul.innerHTML = "";
  for (const n of (data.notices || [])) {
    const li = document.createElement("li");
    li.textContent = (n.subject || n.kind) + " — " + n.delivery_state + (n.read ? " — read" : " — unread") + " — " + n.message;
    ul.appendChild(li);
  }
}

/* ---------- detail views ---------- */
async function readPour() {
  const id = document.getElementById("select-pour-detail").value;
  if (!id) return;
  try {
    const data = await apiJson("/api/pours/" + encodeURIComponent(id), "GET");
    lookupCache.pourDetails = lookupCache.pourDetails || {};
    lookupCache.pourDetails[id] = data;
    registerEvidence(data.evidence || []);
    showOutput("pour-output", data);
    await applyStateRules();
  }
  catch (e) { showOutput("pour-output", "Error: " + e.message); }
}
async function closeoutReadiness() {
  const id = document.getElementById("select-pour-detail").value;
  if (!id) return;
  try {
    const data = await apiJson("/api/pours/" + encodeURIComponent(id) + "/closeout-readiness", "GET");
    showOutput("pour-output", data);
    const closeForm = document.getElementById("form-close-pour");
    if (closeForm && fieldVal(closeForm, "pour_id") === id) {
      setFormAllowed(closeForm, !!data.can_close, data.button_disabled_reason || "Closeout conditions are not met.");
    }
  }
  catch (e) { showOutput("pour-output", "Error: " + e.message); }
}
async function readIr() {
  const id = document.getElementById("select-ir").value;
  if (!id) return;
  try {
    const data = await apiJson("/api/inspection-requests/" + encodeURIComponent(id), "GET");
    lookupCache.irDetails = lookupCache.irDetails || {};
    lookupCache.irDetails[id] = data;
    registerEvidence(data.evidence || []);
    showOutput("ir-output", data);
    await applyStateRules();
  }
  catch (e) { showOutput("ir-output", "Error: " + e.message); }
}
async function readNcr() {
  const id = document.getElementById("select-ncr").value;
  if (!id) return;
  try {
    const data = await apiJson("/api/nonconformances/" + encodeURIComponent(id), "GET");
    registerEvidence(data.evidence || []);
    showOutput("ncr-output", data);
  }
  catch (e) { showOutput("ncr-output", "Error: " + e.message); }
}
async function readDiary() {
  const id = document.getElementById("select-diary").value;
  if (!id) return;
  try {
    const data = await apiJson("/api/diaries/" + encodeURIComponent(id), "GET");
    registerEvidence(data.evidence || []);
    showOutput("diary-output", data);
  }
  catch (e) { showOutput("diary-output", "Error: " + e.message); }
}
async function readTest() {
  const id = document.getElementById("select-test").value;
  if (!id) return;
  try { showOutput("test-output", await apiJson("/api/cylinder-tests/" + encodeURIComponent(id), "GET")); }
  catch (e) { showOutput("test-output", "Error: " + e.message); }
}
async function loadDocuments() {
  const projectId = (document.getElementById("select-doc-project") || {}).value;
  const ul = document.getElementById("documents-list");
  if (ul) ul.innerHTML = "";
  if (!projectId) return;
  try {
    const data = await apiJson("/api/projects/" + encodeURIComponent(projectId) + "/documents", "GET");
    lookupCache.documents = (data.documents || []).map(d => ({ ...d, id: d.document_id, label: d.title + " — " + d.document_type }));
    if (ul) {
      for (const d of data.documents || []) {
        const li = document.createElement("li");
        li.textContent = d.title + " — " + d.document_type + " — pages " + d.page_count + " — passages " + d.indexed_passages
          + (d.authority_name ? " — authority file" : "")
          + (d.text_incomplete ? " — TEXT CUT: " + (d.incomplete || "part of the text was cut") : "");
        ul.appendChild(li);
      }
    }
    const selDoc = document.getElementById("select-document");
    if (selDoc) setOptions(selDoc, lookupCache.documents, d => d.label);
  } catch (e) { if (ul) ul.textContent = "Error: " + e.message; }
}
async function readDocument() {
  const id = document.getElementById("select-document").value;
  if (!id) return;
  try { showOutput("document-output", await apiJson("/api/documents/" + encodeURIComponent(id), "GET")); }
  catch (e) { showOutput("document-output", "Error: " + e.message); }
}
async function loadTurns() {
  const projectId = (document.getElementById("select-turn-project") || {}).value;
  const ul = document.getElementById("turns-list");
  if (!ul) return;
  ul.innerHTML = "";
  if (!projectId) return;
  try {
    const data = await apiJson("/api/projects/" + encodeURIComponent(projectId) + "/assistant/turns?limit=20", "GET");
    for (const t of data.turns || []) {
      const li = document.createElement("li");
      const head = document.createElement("p");
      head.textContent = "Q: " + t.question + " | A: " + t.answer + " | model connected: " + (t.ai_connected ? "yes" : "no")
        + " | sources: " + (t.sources || []).length + " | removed: " + (t.removed || []).length;
      li.appendChild(head);
      for (const src of (t.sources || [])) {
        const sourceLine = document.createElement("p");
        const label = document.createElement("span");
        label.textContent = (src.citation || src.path || src.pointer || "source") + " ";
        sourceLine.appendChild(label);
        if (src.open_url) sourceLine.appendChild(citationButton(src.open_url));
        li.appendChild(sourceLine);
      }
      ul.appendChild(li);
    }
  } catch (e) { ul.textContent = "Error: " + e.message; }
}

/* ---------- action handlers ---------- */
async function handleFormSubmit(ev) {
  ev.preventDefault();
  const form = ev.currentTarget;
  const btn = form.querySelector('button[type="submit"]');
  if (btn) btn.disabled = true;
  setError(form, "");
  try {
    await performAction(form);
  } catch (e) {
    setError(form, e.message || String(e));
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function performAction(form) {
  const id = form.id;
  const v = formValues(form);
  const key = newKey();
  let result = null;
  let payload = null;

  if (id === "form-register") {
    result = await apiJson("/api/auth/register", "POST", { email: v.email, password: v.password, name: v.name, idempotency_key: key });
    setSuccess(form, "Registered. Complete the e-mail confirmation from your notices, then sign in.");
  } else if (id === "form-login") {
    const payload = { email: v.email, password: v.password };
    if (v.mfa_code) payload.mfa_code = v.mfa_code;
    result = await apiJson("/api/auth/login", "POST", payload);
    saveTokens({ access_token: result.access_token, refresh_token: result.refresh_token });
    setSuccess(form, "Signed in.");
    await loadSession();
  } else if (id === "form-forgot-password") {
    result = await apiJson("/api/auth/forgot-password", "POST", { email: v.email });
    setSuccess(form, result.message || "Reset notice sent.");
  } else if (id === "form-reset-password") {
    result = await apiJson("/api/auth/reset-password", "POST", { token: v.token, new_password: v.new_password });
    setSuccess(form, "Password changed. Sign in with the new password.");
  } else if (id === "form-confirm-start") {
    result = await apiJson("/api/auth/confirm-email/start", "POST", { email: v.email });
    setSuccess(form, result.message || "Confirmation notice sent.");
  } else if (id === "form-confirm") {
    result = await apiJson("/api/auth/confirm-email/confirm", "POST", { token: v.token });
    setSuccess(form, "Email confirmed for " + result.email + ".");
  } else if (id === "form-change-password") {
    result = await apiJson("/api/auth/change-password", "POST", { old_password: v.old_password, new_password: v.new_password });
    setSuccess(form, "Password changed; other sessions ended: " + result.sessions_ended);
  } else if (id === "form-totp-confirm") {
    result = await apiJson("/api/auth/totp/confirm", "POST", { code: v.code });
    setSuccess(form, "Authenticator enabled.");
  } else if (id === "form-totp-stop") {
    const payload = { password: v.password }; if (v.mfa_code) payload.mfa_code = v.mfa_code;
    result = await apiJson("/api/auth/totp/stop", "POST", payload);
    setSuccess(form, "Authenticator turned off.");
  } else if (id === "form-onboarding") {
    result = await apiJson("/api/onboarding/organization", "POST", { organization_name: v.organization_name, project_name: v.project_name, timezone: v.timezone, confirm_email: v.confirm_email, idempotency_key: key });
    setSuccess(form, "Organisation created. First administrator: " + (result.first_admin ? "yes" : "no"));
    await loadSession();
  } else if (id === "form-create-project") {
    payload = { name: v.name, site_name: v.site_name, timezone: v.timezone, idempotency_key: key };
    if (v.spec_reference) payload.spec_reference = v.spec_reference;
    result = await apiJson("/api/projects", "POST", payload);
    setSuccess(form, "Project created: " + result.name);
  } else if (id === "form-project-settings") {
    result = await apiJson("/api/projects/" + encodeURIComponent(v.project_id) + "/settings", "PUT", { key: v.key, value: Number(v.value), source: v.source, idempotency_key: key });
    setSuccess(form, "Project override saved (applies stricter: " + (result.applies_stricter ? "yes" : "no") + ").");
  } else if (id === "form-exceedance-authority") {
    result = await apiJson("/api/projects/" + encodeURIComponent(v.project_id) + "/exceedance-authority", "POST", { authorised_role: v.authorised_role, source_document: v.source_document, idempotency_key: key });
    setSuccess(form, "Authority recorded: " + result.authorised_role);
  } else if (id === "form-grant-role") {
    result = await apiJson("/api/admin/members/role", "POST", { user_id: v.user_id, project_id: v.project_id, project_role: v.project_role, idempotency_key: key });
    setSuccess(form, "Role granted: " + result.roles_granted.join(", "));
  } else if (id === "form-close-member") {
    result = await apiJson("/api/admin/members/" + encodeURIComponent(v.user_id) + "/close", "POST", {});
    setSuccess(form, "Account closed; records preserved: " + result.records_preserved);
  } else if (id === "form-clear-totp") {
    result = await apiJson("/api/admin/members/" + encodeURIComponent(v.user_id) + "/clear-totp", "POST", {});
    setSuccess(form, "Authenticator cleared; the member enrols again with a fresh secret.");
  } else if (id === "form-admin-limits") {
    payload = { key: v.key, value: Number(v.value), source: v.source, idempotency_key: key };
    if (v.effective_from) payload.effective_from = v.effective_from;
    result = await apiJson("/api/admin/settings/limits", "PUT", payload);
    setSuccess(form, "Setting version " + result.version + " saved for " + result.key);
  } else if (id === "form-defect-table") {
    result = await apiJson("/api/admin/settings/defect-table", "POST", { defect_name: v.defect_name, severity: v.severity, action: v.action, source: v.source, idempotency_key: key });
    setSuccess(form, "Defect table version " + result.version + " saved for " + result.defect_name);
  } else if (id === "form-ai-test") {
    result = await apiJson("/api/admin/ai/test", "POST", { probe: v.probe });
    document.getElementById("ai-test-output").textContent = "connected: " + result.connected + " — " + result.status + " — " + result.message;
  } else if (id === "form-plan-pour") {
    const payload = { project_id: v.project_id, element_name: v.element_name, location: v.location, drawing_ref: v.drawing_ref,
      spec_ref: v.spec_ref, concrete_grade: v.concrete_grade, shape: v.shape, mass_concrete: !!v.mass_concrete, idempotency_key: key };
    for (const f of ["length_m", "width_m", "thickness_m", "diameter_m", "height_m", "waste_percent"]) if (v[f] !== undefined) payload[f] = Number(v[f]);
    if (v.element_count !== undefined) payload.element_count = parseInt(v.element_count, 10);
    result = await apiJson("/api/pours", "POST", payload);
    setSuccess(form, "Pour planned: " + result.net_volume_display + " m3 net; waste: " + result.waste_note);
  } else if (id === "form-start-pour") {
    result = await apiJson("/api/pours/" + encodeURIComponent(v.pour_id) + "/start", "POST", { started_at: isoOrValue(v.started_at), idempotency_key: key });
    setSuccess(form, "Pour started: " + result.status);
  } else if (id === "form-finish-pour") {
    payload = { finished_at: isoOrValue(v.finished_at), volume_poured_m3: Number(v.volume_poured_m3), idempotency_key: key };
    if (v.deviation_reason) payload.deviation_reason = v.deviation_reason;
    result = await apiJson("/api/pours/" + encodeURIComponent(v.pour_id) + "/finish", "POST", payload);
    setSuccess(form, "Reconciled: " + result.deviation_grade + " (" + result.difference_percent + "%)" + (result.ncr_id ? "; NCR raised" : ""));
  } else if (id === "form-correct-pour") {
    let corrected = v.corrected_value;
    if (["mass_concrete"].includes(v.field_name)) corrected = String(v.corrected_value).toLowerCase() === "true";
    else if (["started_at", "finished_at"].includes(v.field_name)) corrected = isoOrValue(corrected);
    else if (!["element_name","location","drawing_ref","spec_ref","concrete_grade","shape"].includes(v.field_name)) { const n = Number(corrected); if (!isNaN(n)) corrected = n; }
    result = await apiJson("/api/pours/" + encodeURIComponent(v.pour_id) + "/corrections", "POST", { field_name: v.field_name, corrected_value: corrected, reason: v.reason, idempotency_key: key });
    setSuccess(form, "Correction saved; approval reopened: " + (result.approval_reopened ? "yes" : "no"));
  } else if (id === "form-close-pour") {
    result = await apiJson("/api/pours/" + encodeURIComponent(v.pour_id) + "/close", "POST", { note: v.note, idempotency_key: key });
    setSuccess(form, "Pour closed; same person: " + (result.same_person ? "yes" : "no"));
  } else if (id === "form-reopen-pour") {
    result = await apiJson("/api/pours/" + encodeURIComponent(v.pour_id) + "/reopen", "POST", { reason: v.reason, idempotency_key: key });
    setSuccess(form, "Pour reopened: " + result.status);
  } else if (id.endsWith("-evidence") && form.dataset.recordType) {
    const map = { pour: "pours", inspection_request: "inspection-requests", nonconformance: "nonconformances", diary: "diaries" };
    const fd = new FormData();
    fd.append("file", v.file);
    fd.append("description", v.description);
    if (v.expires_on) fd.append("expires_on", v.expires_on);
    fd.append("idempotency_key", key);
    result = await apiForm("/api/" + map[form.dataset.recordType] + "/" + encodeURIComponent(v.record_id) + "/evidence", fd);
    setSuccess(form, "Evidence stored encrypted: " + result.evidence_id + " sha256 " + result.sha256.slice(0, 12) + "…");
  } else if (id === "form-evidence-replace") {
    const fd = new FormData();
    fd.append("file", v.file); fd.append("reason", v.reason); fd.append("idempotency_key", key);
    result = await apiForm("/api/evidence/" + encodeURIComponent(v.evidence_id) + "/replace", fd);
    setSuccess(form, "Replacement stored: " + result.new_evidence_id);
  } else if (id === "form-pour-export") {
    result = await apiJson("/api/pours/" + encodeURIComponent(v.pour_id) + "/export", "POST", { format: v.format });
    downloadBase64File(result.file_name, result.content_base64); setSuccess(form, "Exported " + result.file_name + " (" + result.size_bytes + " bytes)");
  } else if (id === "form-striking-export") {
    result = await apiJson("/api/pours/" + encodeURIComponent(v.pour_id) + "/exports/striking-assessment", "POST", { format: v.format });
    downloadBase64File(result.file_name, result.content_base64); setSuccess(form, "Exported " + result.file_name);
  } else if (id === "form-create-ir") {
    const payload = { activity: v.activity, location: v.location, drawing_ref: v.drawing_ref, spec_ref: v.spec_ref,
      requested_at: isoOrValue(v.requested_at), checks: lines(v.checks), signatory: v.signatory,
      structural_hold_point: !!v.structural_hold_point, points: parseJsonField(v.points, "Points"), idempotency_key: key };
    result = await apiJson("/api/pours/" + encodeURIComponent(v.pour_id) + "/inspection-requests", "POST", payload);
    setSuccess(form, "Inspection request " + result.ir_number + "; notice " + result.notice_hours + " h; criteria ready: " + result.criteria_ready);
  } else if (id === "form-ir-result") {
    payload = { result: v.result, condition_note: v.condition_note || "", reason: v.reason || "", idempotency_key: key };
    result = await apiJson("/api/inspection-requests/" + encodeURIComponent(v.ir_id) + "/result", "POST", payload);
    setSuccess(form, "Result " + result.result + "; hold released: " + result.hold_released + (result.ncr_id ? "; NCR " + result.ncr_id : ""));
  } else if (id === "form-correct-ir-result") {
    result = await apiJson("/api/inspection-requests/" + encodeURIComponent(v.ir_id) + "/correct-result", "POST", { result: v.result, condition_note: v.condition_note || "", reason: v.reason, idempotency_key: key });
    setSuccess(form, "Corrected result " + result.result + "; history count " + result.history_count);
  } else if (id === "form-correct-ir") {
    let corrected = v.corrected_value;
    if (v.field_name === "checks") corrected = lines(corrected);
    else if (v.field_name === "points") corrected = parseJsonField(corrected, "Corrected points");
    else if (v.field_name === "requested_at") corrected = isoOrValue(corrected);
    else if (v.field_name === "structural_hold_point") corrected = String(corrected).toLowerCase() === "true";
    result = await apiJson("/api/inspection-requests/" + encodeURIComponent(v.ir_id) + "/corrections", "POST", { field_name: v.field_name, corrected_value: corrected, reason: v.reason, idempotency_key: key });
    setSuccess(form, "Request corrected; criteria ready: " + result.criteria_ready);
  } else if (id === "form-ir-export") {
    result = await apiJson("/api/inspection-requests/" + encodeURIComponent(v.ir_id) + "/export", "POST", { format: v.format });
    downloadBase64File(result.file_name, result.content_base64); setSuccess(form, "Exported " + result.file_name);
  } else if (id === "form-temperatures") {
    const payload = { temperatures_c: csList(v.temperatures_c), duration_hours: csList(v.duration_hours), recorded_at: isoOrValue(v.recorded_at), idempotency_key: key };
    if (v.core_temperatures_c) payload.core_temperatures_c = csList(v.core_temperatures_c);
    if (v.surface_temperatures_c) payload.surface_temperatures_c = csList(v.surface_temperatures_c);
    result = await apiJson("/api/pours/" + encodeURIComponent(v.pour_id) + "/temperature-readings", "POST", payload);
    setSuccess(form, "Readings recorded: " + result.reading_ids.length + "; any risk: " + result.any_risk + "; max difference: " + result.max_difference_c);
  } else if (id === "form-correct-reading") {
    let corrected = v.corrected_value;
    if (["temperature_c","duration_hours","core_temperature_c","surface_temperature_c"].includes(v.field_name)) corrected = Number(corrected);
    else if (v.field_name === "recorded_at") corrected = isoOrValue(corrected);
    result = await apiJson("/api/temperature-readings/" + encodeURIComponent(v.reading_id) + "/corrections", "POST", { field_name: v.field_name, corrected_value: corrected, reason: v.reason, idempotency_key: key });
    setSuccess(form, "Reading corrected; early strength restated: " + (result.restated_early_strength_result_id || "none") + "; approval reopened: " + result.approval_reopened);
  } else if (id === "form-early-strength") {
    result = await apiJson("/api/pours/" + encodeURIComponent(v.pour_id) + "/early-strength", "POST", { idempotency_key: key });
    setSuccess(form, "Early strength " + result.early_strength_nmm2 + " N/mm2 (" + result.display_strength_share + "); " + result.label);
  } else if (id === "form-curing-time") {
    payload = { target_share: Number(v.target_share), idempotency_key: key };
    if (v.pour_id) payload.pour_id = v.pour_id;
    result = await apiJson("/api/curing-time", "POST", payload);
    setSuccess(form, result.refused ? result.note : ("Curing days: " + result.days + "; " + result.note));
  } else if (id === "form-striking") {
    payload = { proposed_hours: Number(v.proposed_hours), strength_source: v.strength_source, idempotency_key: key };
    for (const f of ["strength_at_striking_nmm2", "designer_required_nmm2", "project_min_hours"]) if (v[f] !== undefined) payload[f] = Number(v[f]);
    result = await apiJson("/api/pours/" + encodeURIComponent(v.pour_id) + "/formwork-striking", "POST", payload);
    setSuccess(form, result.answer);
  } else if (id === "form-approval-request") {
    result = await apiJson("/api/pours/" + encodeURIComponent(v.pour_id) + "/striking-approval-requests", "POST", { reason: v.reason, expires_in_hours: Number(v.expires_in_hours || 24), idempotency_key: key });
    setSuccess(form, "Approval request " + result.approval_request_id + " expires " + result.expires_at);
  } else if (id === "form-approval-decide") {
    result = await apiJson("/api/striking-approval-requests/" + encodeURIComponent(v.approval_request_id) + "/decide", "POST", { decision: v.decision, reference: v.reference, note: v.note || "", idempotency_key: key });
    setSuccess(form, "Decision recorded: " + result.status + "; approval id " + result.approval_id + "; same person: " + result.same_person);
  } else if (id === "form-approval-withdraw") {
    result = await apiJson("/api/approvals/" + encodeURIComponent(v.approval_id) + "/withdraw", "POST", { reason: v.reason, idempotency_key: key });
    setSuccess(form, "Approval withdrawn; assessments reopened: " + result.restated_assessments.length);
  } else if (id === "form-exceedance") {
    result = await apiJson("/api/pours/" + encodeURIComponent(v.pour_id) + "/temperature-exceedance", "POST", { arrival_temperature_c: Number(v.arrival_temperature_c), limit_temperature_c: Number(v.limit_temperature_c), limit_source: v.limit_source, idempotency_key: key });
    setSuccess(form, "Hold recorded: exceedance " + result.exceedance_id + "; authorised role: " + (result.authorised_role || "none named"));
  } else if (id === "form-exceedance-decision") {
    result = await apiJson("/api/temperature-exceedances/" + encodeURIComponent(v.exceedance_id) + "/decision", "POST", { decision: v.decision, decider_role: v.decider_role, reason: v.reason, reference: v.reference, idempotency_key: key });
    setSuccess(form, "Decision recorded: " + result.status + "; same person: " + result.same_person);
  } else if (id === "form-cylinder-tests") {
    result = await apiJson("/api/pours/" + encodeURIComponent(v.pour_id) + "/cylinder-tests", "POST", { grade: v.grade, specimen_type: v.specimen_type, samples: parseJsonField(v.samples, "Samples"), idempotency_key: key });
    setSuccess(form, "Tests recorded: " + result.test_ids.length + "; averages " + result.averages.join(", ") + "; defaults used: " + (result.diameter_default_used || result.height_default_used));
  } else if (id === "form-correct-test") {
    let corrected = v.corrected_value;
    if (v.field_name === "age_days") corrected = parseInt(corrected, 10);
    result = await apiJson("/api/cylinder-tests/" + encodeURIComponent(v.test_id) + "/corrections", "POST", { field_name: v.field_name, corrected_value: corrected, reason: v.reason, idempotency_key: key });
    setSuccess(form, "Test corrected to " + result.new_average_strength_nmm2 + " N/mm2; new version " + result.new_test_id);
  } else if (id === "form-acceptance") {
    result = await apiJson("/api/pours/" + encodeURIComponent(v.pour_id) + "/strength-acceptance", "POST", { idempotency_key: key });
    setSuccess(form, "Acceptance: " + result.status + "; rolling average " + result.rolling_average + "; failing " + (result.failing_test_ids || []).join(", "));
  } else if (id === "form-create-ncr") {
    result = await apiJson("/api/nonconformances", "POST", { pour_id: v.pour_id, location: v.location, requirement_quoted: v.requirement_quoted, observation_date: v.observation_date, observation_text: v.observation_text, defect_type: v.defect_type, work_type: v.work_type, supplier_name: v.supplier_name, idempotency_key: key });
    setSuccess(form, "NCR " + result.ncr_number + " raised; severity " + result.severity + "; required action: " + result.required_action);
  } else if (id === "form-ncr-transition") {
    payload = { target_status: v.target_status, note: v.note, idempotency_key: key };
    if (v.disposition) payload.disposition = v.disposition;
    if (v.client_waiver_reference) payload.client_waiver_reference = v.client_waiver_reference;
    if (v.verification_record) payload.verification_record = v.verification_record;
    if (v.possible_cause) payload.possible_cause = v.possible_cause;
    result = await apiJson("/api/nonconformances/" + encodeURIComponent(v.ncr_id) + "/transition", "POST", payload);
    setSuccess(form, "NCR is now " + result.status + "; same person: " + result.same_person + "; notices: " + result.notices_raised);
  } else if (id === "form-correct-ncr") {
    result = await apiJson("/api/nonconformances/" + encodeURIComponent(v.ncr_id) + "/corrections", "POST", { field_name: v.field_name, corrected_value: v.corrected_value, reason: v.reason, idempotency_key: key });
    setSuccess(form, "NCR correction saved; disposition reapproval required: " + result.disposition_reapproval_required);
  } else if (id === "form-ncr-export") {
    result = await apiJson("/api/nonconformances/" + encodeURIComponent(v.ncr_id) + "/export", "POST", { format: v.format });
    downloadBase64File(result.file_name, result.content_base64); setSuccess(form, "Exported " + result.file_name);
  } else if (id === "form-create-diary") {
    payload = { project_id: v.project_id, site_name: v.site_name, diary_date: v.diary_date, weather: v.weather, labour_and_plant: v.labour_and_plant, activities: v.activities };
    for (const f of ["deliveries","instructions","visitors","incidents"]) if (v[f]) payload[f] = v[f];
    if (v.delays) payload.delays = parseJsonField(v.delays, "Delays");
    if (v.things_to_confirm) payload.things_to_confirm = parseJsonField(v.things_to_confirm, "Things to confirm");
    result = await apiJson("/api/diaries", "POST", { ...payload, idempotency_key: key });
    setSuccess(form, "Diary saved; open confirmations: " + result.open_confirmations.length);
  } else if (id === "form-diary-confirm") {
    result = await apiJson("/api/diaries/" + encodeURIComponent(v.diary_id) + "/confirmations", "POST", { item: v.item, answer: v.answer, answered_on: v.answered_on, idempotency_key: key });
    setSuccess(form, "Answer saved; open confirmations: " + result.open_confirmations.length);
  } else if (id === "form-diary-close") {
    result = await apiJson("/api/diaries/" + encodeURIComponent(v.diary_id) + "/close", "POST", { note: v.note, idempotency_key: key });
    setSuccess(form, "Diary closed; open confirmations still visible: " + result.open_confirmations.length);
  } else if (id === "form-diary-correct") {
    let corrected = v.corrected_value;
    if (v.field_name === "delays") corrected = parseJsonField(corrected, "Corrected delays");
    else if (v.field_name === "things_to_confirm") corrected = parseJsonField(corrected, "Corrected things to confirm");
    result = await apiJson("/api/diaries/" + encodeURIComponent(v.diary_id) + "/corrections", "POST", { field_name: v.field_name, corrected_value: corrected, reason: v.reason, idempotency_key: key });
    setSuccess(form, "Diary correction saved.");
  } else if (id === "form-export-cylinder-tests") {
    result = await apiJson("/api/projects/" + encodeURIComponent(v.project_id) + "/exports/cylinder-tests", "POST", { format: v.format });
    downloadBase64File(result.file_name, result.content_base64); setSuccess(form, "Exported " + result.file_name);
  } else if (id === "form-diary-export") {
    result = await apiJson("/api/diaries/" + encodeURIComponent(v.diary_id) + "/export", "POST", { format: v.format });
    downloadBase64File(result.file_name, result.content_base64); setSuccess(form, "Exported " + result.file_name);
  } else if (id === "form-evidence-get") {
    result = await apiJson("/api/evidence/" + encodeURIComponent(v.evidence_id), "GET");
    showOutput("evidence-output", result);
    window._lastEvidenceId = v.evidence_id;
    registerEvidence([result]);
  } else if (id === "form-upload-document") {
    const fd = new FormData();
    fd.append("file", v.file); fd.append("title", v.title); fd.append("document_type", v.document_type); fd.append("idempotency_key", key);
    result = await apiForm("/api/projects/" + encodeURIComponent(v.project_id) + "/documents", fd);
    setSuccess(form, "Document stored: " + result.document_id + "; pages " + result.page_count + "; passages " + result.indexed_passages);
    await loadDocuments();
  } else if (id === "form-search-documents") {
    const qs = new URLSearchParams({ q: v.q, limit: String(v.limit || 10) });
    result = await apiJson("/api/projects/" + encodeURIComponent(v.project_id) + "/documents/search?" + qs.toString(), "GET");
    showOutput("search-output", result);
    setSuccess(form, "Found " + result.count + " passages.");
  } else if (id === "form-ask") {
    result = await apiJson("/api/projects/" + encodeURIComponent(v.project_id) + "/assistant/questions", "POST", { question: v.question, idempotency_key: key });
    showOutput("assistant-output", result);
    const out = document.getElementById("assistant-output");
    if (out && !result.ai_connected) out.dataset.aiConnected = "false";
    await loadTurns();
  } else if (id === "form-notify") {
    result = await apiJson("/api/notifications/notify", "POST", { recipient_user_id: v.recipient_user_id, kind: v.kind, subject: v.subject, message: v.message, idempotency_key: key });
    setSuccess(form, "Notice stored: " + result.notice_id + " — " + result.delivery_state);
  } else if (id === "form-register") {
    /* report register form has id form-register-report? handled below */
  } else if (id === "form-audit") {
    const qs = new URLSearchParams({ limit: String(v.limit || 50), verify: v.verify ? "true" : "false" });
    if (v.since) qs.set("since", isoOrValue(v.since));
    result = await apiJson("/api/audit?" + qs.toString(), "GET");
    showOutput("audit-output", result);
    setSuccess(form, "Audit events: " + result.count + "; verified: " + result.verified + "; violations: " + (result.violations || []).length);
  } else if (id === "form-dashboard-layout") {
    const widgetIds = lines(v.widget_ids);
    result = await apiJson("/api/dashboard/layout", "PUT", { widget_ids: widgetIds, columns: parseInt(v.columns, 10) });
    showOutput("dashboard-output", result);
    setSuccess(form, "Layout saved for " + result.updated_by);
  } else if (id === "form-register-report" || form.querySelector('select[name="register"]')) {
    const qs = new URLSearchParams({ register: v.register, limit: String(v.limit || 50) });
    if (v.project_id) qs.set("project_id", v.project_id);
    result = await apiJson("/api/registers?" + qs.toString(), "GET");
    showOutput("register-output", result);
    setSuccess(form, "Register rows: " + result.count);
  } else {
    throw new Error("This form has no action.");
  }
  if (sessionInfo) {
    await refreshLookups();
    // Keep an open record detail in step with the lists after each action.
    const detailRefreshers = [
      ["select-pour-detail", "pour-output", readPour],
      ["select-ir", "ir-output", readIr],
      ["select-ncr", "ncr-output", readNcr],
      ["select-diary", "diary-output", readDiary],
      ["select-test", "test-output", readTest],
    ];
    for (const [selId, outId, fn] of detailRefreshers) {
      const sel = document.getElementById(selId);
      const out = document.getElementById(outId);
      if (sel && sel.value && out && out.innerHTML.trim()) {
        try { await fn(); } catch (_) {}
      }
    }
  }
  return result;
}

/* ---------- buttons ---------- */
async function doAction(btn, fn) {
  const old = btn.disabled; btn.disabled = true;
  try { await fn(); } catch (e) { alert(e.message || String(e)); } finally { btn.disabled = old; }
}
function wire() {
  fillStaticSelects();
  document.querySelectorAll("form").forEach(f => f.addEventListener("submit", handleFormSubmit));

  const on = (id, fn) => { const el = document.getElementById(id); if (el) el.addEventListener("click", () => doAction(el, fn)); };
  on("btn-logout", logout);
  on("btn-refresh-session", async () => { await loadSession(); });
  on("btn-load-sessions", async () => {
    const data = await apiJson("/api/auth/sessions", "GET");
    const ul = document.getElementById("sessions-list"); ul.innerHTML = "";
    for (const s of data.sessions || []) {
      const li = document.createElement("li");
      li.textContent = s.session + " — " + (s.device || "device") + " — made " + s.made_at + (s.this ? " — this session" : "");
      ul.appendChild(li);
    }
  });
  on("btn-totp-setup", async () => {
    const r = await apiJson("/api/auth/totp/setup", "POST", {});
    const out = document.getElementById("totp-setup-output");
    if (out) out.textContent = "Secret: " + r.secret + " — URI: " + r.uri + " — shown only here; confirm with a current code.";
    window._totpSecret = r.secret;
  });
  on("btn-load-projects", async () => { await refreshLookups(); });
  on("btn-load-pours", async () => { await refreshLookups(); });
  on("btn-load-irs", async () => { await refreshLookups(); });
  on("btn-load-ncrs", async () => { await refreshLookups(); });
  on("btn-load-diaries", async () => { await refreshLookups(); });
  on("btn-load-members", async () => { await refreshLookups(); });
  on("btn-load-notices", async () => { await refreshLookups(); });
  on("btn-load-tests", async () => { await refreshLookups(); });
  on("btn-load-turns", loadTurns);
  on("btn-read-project", async () => {
    const sel = document.getElementById("select-project-detail");
    const id = sel ? sel.value : "";
    if (!id) throw new Error("Pick a project first.");
    showOutput("project-detail-output", await apiJson("/api/projects/" + encodeURIComponent(id), "GET"));
  });
  on("btn-read-pour", readPour);
  on("btn-closeout-readiness", closeoutReadiness);
  on("btn-read-ir", readIr);
  on("btn-read-ncr", readNcr);
  on("btn-read-diary", readDiary);
  on("btn-read-test", readTest);
  on("btn-load-docs", loadDocuments);
  on("btn-read-doc", readDocument);
  on("btn-download-doc", async () => {
    const id = (document.getElementById("select-document") || {}).value;
    if (!id) throw new Error("Pick a document first.");
    const blob = await apiBlob("/api/documents/" + encodeURIComponent(id) + "/file");
    downloadBlob(blob, "document-" + id);
  });
  on("btn-evidence-file", async () => {
    const id = window._lastEvidenceId || (document.querySelector('#form-evidence-get [name="evidence_id"]') || {}).value;
    if (!id) throw new Error("Show an evidence item first.");
    const blob = await apiBlob("/api/evidence/" + encodeURIComponent(id) + "/file");
    downloadBlob(blob, "evidence-" + id);
  });
  on("btn-mark-read", async () => {
    const id = (document.getElementById("select-notice") || {}).value;
    if (!id) throw new Error("Pick a notice first.");
    const r = await apiJson("/api/notifications/" + encodeURIComponent(id) + "/read", "POST", {});
    document.getElementById("notice-error").textContent = "Notice marked read.";
    await refreshLookups();
  });
  on("btn-send-open", async () => {
    const r = await apiJson("/api/notifications/send-open", "POST", {});
    showOutput("delivery-output", r);
  });
  on("btn-run-escalations", async () => {
    const r = await apiJson("/api/escalations/run", "POST", { idempotency_key: newKey() });
    showOutput("delivery-output", r);
  });
  on("btn-load-dashboard", async () => {
    showOutput("dashboard-output", await apiJson("/api/dashboard", "GET"));
  });
  on("btn-ai-status", async () => {
    const r = await apiJson("/api/admin/ai/status", "GET");
    const out = document.getElementById("ai-status-output");
    if (out) out.textContent = "AI connected: " + (r.ai_connected ? "yes" : "no") + " — provider: " + (r.provider || "none") + " — model: " + (r.model || "none") + " — " + r.status;
  });
  on("btn-load-limits", async () => {
    showOutput("limits-output", await apiJson("/api/admin/settings/limits", "GET"));
  });
  on("btn-load-project-settings", async () => {
    const form = document.getElementById("form-project-settings");
    const projectId = form.querySelector('[name="project_id"]').value;
    if (!projectId) throw new Error("Pick a project first.");
    showOutput("project-settings-output", await apiJson("/api/projects/" + encodeURIComponent(projectId) + "/settings", "GET"));
  });
  document.querySelectorAll('select[data-source="projects"]').forEach(sel => {
    sel.addEventListener("change", () => {
      if (sel.id === "select-doc-project") loadDocuments();
      if (sel.id === "select-turn-project") loadTurns();
    });
  });
  // State-aware controls: re-evaluate whenever a record picker changes.
  document.querySelectorAll('select[name="pour_id"], select[name="ir_id"], select[name="ncr_id"], ' +
    'select[name="diary_id"], select[name="reading_id"], select[name="approval_request_id"], ' +
    'select[name="approval_id"], select[name="exceedance_id"], select[name="evidence_id"], select[name="test_id"]')
    .forEach(sel => sel.addEventListener("change", () => { applyStateRules().catch(() => {}); }));
}
async function boot() {
  wire();
  loadTokens();
  if (tokens && tokens.access_token) await loadSession();
  else applyRoleVisibility();
  // Keep tokens fresh in the background while the page is open.
  setInterval(() => { if (tokens && tokens.refresh_token) refreshTokens().catch(() => {}); }, 5 * 60 * 1000);
}
document.addEventListener("DOMContentLoaded", boot);
