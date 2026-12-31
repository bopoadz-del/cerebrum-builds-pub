'use strict';

const ROLE_PERMS = {
  manager: ['customers.manage','customers.read','bookings.manage','hires.manage','hires.read','waivers.request','damages.write','conditions.write','repairs.manage','prices.manage','approvals.decide','staff.manage','reports.read','board.read','chat.ask','tools.read','audit.read'],
  counter: ['customers.manage','customers.read','bookings.manage','hires.manage','hires.read','waivers.request','reports.read','board.read','chat.ask','tools.read'],
  workshop: ['damages.write','conditions.write','repairs.manage','hires.read','board.read','chat.ask','tools.read'],
  platform_admin: ['board.read'],
};

const TABS = [
  ['board', 'Board'],
  ['customers', 'Customers', 'customers.read'],
  ['tools', 'Tools', 'tools.read'],
  ['bookings', 'Bookings', 'bookings.manage'],
  ['hires', 'Hires', 'hires.read'],
  ['reports', 'Reports', 'reports.read'],
  ['chat', 'Chat', 'chat.ask'],
  ['staff', 'Staff', 'staff.manage'],
  ['audit', 'Audit', 'audit.read'],
  ['account', 'My password'],
];

const state = {
  token: sessionStorage.getItem('hd_token') || '',
  me: JSON.parse(sessionStorage.getItem('hd_me') || 'null'),
  tab: 'board',
  data: { board: null, customers: null, tools: null, bookings: null, hires: null, staff: null, audit: null, verify: null },
  selected: { customer: '', tool: '', booking: '', hire: '', damage: '', waiver: '', staff: '' },
  detail: { customer: null, repairs: null, hire: null, damages: null, waivers: null, corrections: null },
  results: { availability: null, chat: null, monthly: null, export: null },
  availabilityInputs: { from_date: '', to_date: '', tool_number: '' },
  hireCache: {},
  documents: [],
  busy: false,
};

function persistView() {
  try {
    sessionStorage.setItem('hd_view', JSON.stringify({
      tab: state.tab, selected: state.selected, availability: state.results.availability,
      availabilityInputs: state.availabilityInputs, chat: state.results.chat,
    }));
  } catch (e) { /* storage may be unavailable */ }
}

function restoreView() {
  try {
    const saved = JSON.parse(sessionStorage.getItem('hd_view') || 'null');
    if (!saved) return;
    if (saved.tab) state.tab = saved.tab;
    if (saved.selected) state.selected = Object.assign(state.selected, saved.selected);
    if (saved.availability) state.results.availability = saved.availability;
    if (saved.availabilityInputs) state.availabilityInputs = Object.assign(state.availabilityInputs, saved.availabilityInputs);
    if (saved.chat) state.results.chat = saved.chat;
  } catch (e) { /* ignore a corrupt view */ }
}

function has(perm) {
  if (!state.me) return false;
  const perms = ROLE_PERMS[state.me.role] || [];
  return perms.includes(perm);
}

function esc(value) {
  return String(value === null || value === undefined ? '' : value)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

function $(selector) { return document.querySelector(selector); }
function $all(selector) { return Array.from(document.querySelectorAll(selector)); }

function fmt(value) { return value === null || value === undefined || value === '' ? '—' : esc(value); }

function shopToday() {
  const fromBoard = state.data.board && state.data.board.date ? String(state.data.board.date).slice(0, 10) : '';
  return fromBoard || new Date().toISOString().slice(0, 10);
}

function addDays(isoDay, n) {
  const d = new Date(String(isoDay).slice(0, 10) + 'T00:00:00Z');
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

function tag(status) {
  const s = String(status || '');
  return `<span class="tag ${esc(s)}">${esc(s || '—')}</span>`;
}

function noticeHtml(kind, message) {
  if (!message) return '';
  return `<div class="notice ${kind}">${esc(message)}</div>`;
}

function setResult(kind, message, form) {
  let box = null;
  if (form) box = form.querySelector('.notice');
  if (!box) box = $('#app-notice');
  if (!box) return;
  box.className = 'notice ' + (kind === 'error' ? 'error' : kind === 'ok' ? 'ok' : '');
  box.textContent = message || '';
}

function showFormError(form, error) {
  const message = error && error.message ? error.message : String(error);
  setResult('error', message, form);
}

async function api(method, path, options = {}) {
  const headers = {};
  if (state.token && options.auth !== false) headers['Authorization'] = 'Bearer ' + state.token;
  let body;
  if (options.form) {
    body = options.form;
  } else if (options.json !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(options.json);
  }
  const response = await fetch(path, { method, headers, body });
  let data = null;
  const text = await response.text();
  try { data = text ? JSON.parse(text) : null; } catch (e) { data = text; }
  if (!response.ok) {
    let message = '';
    if (data && data.detail) {
      if (typeof data.detail === 'string') message = data.detail;
      else if (Array.isArray(data.detail)) message = data.detail.map(d => (d.loc ? d.loc.slice(-1)[0] + ': ' : '') + d.msg).join('; ');
      else message = JSON.stringify(data.detail);
    } else message = text || ('HTTP ' + response.status);
    if (response.status === 401 && options.auth !== false && !path.startsWith('/api/auth/sign-in')) {
      clearSessionLocal();
    }
    const err = new Error(message);
    err.status = response.status;
    throw err;
  }
  return data;
}

function clearSessionLocal() {
  state.token = '';
  state.me = null;
  state.tab = 'board';
  state.selected = { customer: '', tool: '', booking: '', hire: '', damage: '', waiver: '', staff: '' };
  state.detail = { customer: null, repairs: null, hire: null, damages: null, waivers: null, corrections: null };
  state.data = { board: null, customers: null, tools: null, bookings: null, hires: null, staff: null, audit: null, verify: null };
  state.results = { availability: null, chat: null, monthly: null, export: null };
  state.availabilityInputs = { from_date: '', to_date: '', tool_number: '' };
  state.hireCache = {};
  state.documents = [];
  sessionStorage.removeItem('hd_token');
  sessionStorage.removeItem('hd_me');
  sessionStorage.removeItem('hd_view');
  showAuthScreen();
}

function showAuthScreen() {
  $('#auth-screen').hidden = false;
  $('#tabs').hidden = true;
  $('#workspace').hidden = true;
  $('#signout-btn').hidden = true;
  $('#whoami').textContent = '';
  $('#app-notice').textContent = '';
  $('#tabs').innerHTML = '';
  $('#workspace').innerHTML = '';
}

function showWorkspace() {
  $('#auth-screen').hidden = true;
  $('#tabs').hidden = false;
  $('#workspace').hidden = false;
  $('#signout-btn').hidden = false;
  $('#whoami').textContent = `${state.me.name || state.me.email} (${state.me.role})`;
  renderTabs();
  const visible = TABS.filter(([id, , perm]) => !perm || has(perm)).map(([id]) => id);
  if (!visible.includes(state.tab)) state.tab = visible[0] || 'account';
  renderCurrentTab();
}

function renderTabs() {
  const nav = $('#tabs');
  nav.innerHTML = TABS.filter(([id, , perm]) => !perm || has(perm))
    .map(([id, label]) => `<button type="button" data-tab="${esc(id)}" class="${state.tab === id ? 'active' : ''}">${esc(label)}</button>`)
    .join('');
}

function renderCurrentTab() {
  persistView();
  renderTabs();
  const ws = $('#workspace');
  const renderers = {
    board: renderBoard, customers: renderCustomers, tools: renderTools, bookings: renderBookings,
    hires: renderHires, reports: renderReports, chat: renderChat, staff: renderStaff, audit: renderAudit, account: renderAccount,
  };
  ws.innerHTML = (renderers[state.tab] || renderBoard)();
  $('#app-notice').textContent = '';
}

async function refreshAll() {
  if (!state.token || !state.me) return;
  try {
    const jobs = {};
    jobs.board = api('GET', '/api/board');
    if (has('tools.read')) jobs.tools = api('GET', '/api/tools');
    if (has('customers.read')) jobs.customers = api('GET', '/api/customers');
    if (has('bookings.manage')) jobs.bookings = api('GET', '/api/bookings');
    if (has('hires.read')) jobs.hires = api('GET', '/api/hires');
    if (state.me.shop_id) jobs.staff = api('GET', '/api/staff');
    const keys = Object.keys(jobs);
    const values = await Promise.all(keys.map(k => jobs[k]));
    keys.forEach((k, i) => { state.data[k] = values[i]; });
    if (state.data.hires && state.data.hires.hires) {
      const cache = {};
      await Promise.all(state.data.hires.hires.slice(0, 60).map(async h => {
        try {
          const [hire, damages, waivers, corrections] = await Promise.all([
            api('GET', '/api/hires/' + h.hire_id),
            api('GET', '/api/hires/' + h.hire_id + '/damages'),
            api('GET', '/api/hires/' + h.hire_id + '/waivers'),
            api('GET', '/api/hires/' + h.hire_id + '/corrections'),
          ]);
          cache[h.hire_id] = { hire, damages: damages.damages || [], waivers: waivers.waivers || [], corrections: corrections.corrections || [] };
        } catch (e) { /* detail for this hire is not readable now */ }
      }));
      state.hireCache = cache;
    } else {
      state.hireCache = {};
    }
    await refreshSelectedDetail();
    // Keep selections that still exist.
    pruneSelections();
    renderCurrentTab();
  } catch (error) {
    if (error.status === 401) return;
    const box = $('#app-notice');
    box.className = 'notice error';
    box.textContent = error.message;
  }
}

function pruneSelections() {
  const match = (list, key, id) => !id || (list || []).some(item => item[key] === id);
  if (!match(state.data.customers && state.data.customers.customers, 'customer_id', state.selected.customer)) state.selected.customer = '';
  if (!match(state.data.tools && state.data.tools.tools, 'tool_id', state.selected.tool)) state.selected.tool = '';
  if (!match(state.data.bookings && state.data.bookings.bookings, 'booking_id', state.selected.booking)) state.selected.booking = '';
  if (!match(state.data.hires && state.data.hires.hires, 'hire_id', state.selected.hire)) state.selected.hire = '';
  if (!match(state.data.staff && state.data.staff.staff, 'user_id', state.selected.staff)) state.selected.staff = '';
}

async function refreshSelectedDetail() {
  if (state.selected.customer && has('customers.read')) {
    try { state.detail.customer = await api('GET', '/api/customers/' + state.selected.customer); } catch (e) { state.detail.customer = null; }
  } else state.detail.customer = null;
  if (state.selected.tool && has('tools.read')) {
    try { state.detail.repairs = await api('GET', '/api/tools/' + state.selected.tool + '/repairs'); } catch (e) { state.detail.repairs = null; }
  } else state.detail.repairs = null;
  if (state.selected.hire && has('hires.read') && state.hireCache[state.selected.hire]) {
    const cached = state.hireCache[state.selected.hire];
    state.detail.hire = cached.hire;
    state.detail.damages = cached.damages;
    state.detail.waivers = cached.waivers;
    state.detail.corrections = cached.corrections;
  } else if (state.selected.hire && has('hires.read')) {
    try {
      const [hire, damages, waivers, corrections] = await Promise.all([
        api('GET', '/api/hires/' + state.selected.hire),
        api('GET', '/api/hires/' + state.selected.hire + '/damages'),
        api('GET', '/api/hires/' + state.selected.hire + '/waivers'),
        api('GET', '/api/hires/' + state.selected.hire + '/corrections'),
      ]);
      state.detail.hire = hire;
      state.detail.damages = damages.damages || [];
      state.detail.waivers = waivers.waivers || [];
      state.detail.corrections = corrections.corrections || [];
    } catch (e) {
      state.detail.hire = null; state.detail.damages = null; state.detail.waivers = null; state.detail.corrections = null;
    }
  } else {
    state.detail.hire = null; state.detail.damages = null; state.detail.waivers = null; state.detail.corrections = null;
  }
}

function options(items, valueKey, labelFn, selected) {
  const head = '<option value="">-- choose --</option>';
  return head + (items || []).map(item => {
    const val = item[valueKey];
    return `<option value="${esc(val)}" ${String(selected) === String(val) ? 'selected' : ''}>${esc(labelFn(item))}</option>`;
  }).join('');
}

function fieldHtml(label, name, attrs = '') {
  const id = 'f-' + name + '-' + Math.random().toString(36).slice(2, 7);
  return `<label for="${id}">${esc(label)}</label><input id="${id}" name="${esc(name)}" ${attrs}>`;
}

function fileFieldHtml(label, name, attrs = '') {
  const id = 'f-' + name + '-' + Math.random().toString(36).slice(2, 7);
  return `<label for="${id}">${esc(label)}</label><input id="${id}" name="${esc(name)}" type="file" ${attrs}>`;
}

function selectHtml(label, name, values, selected, attrs = '') {
  const id = 'f-' + name + '-' + Math.random().toString(36).slice(2, 7);
  return `<label for="${id}">${esc(label)}</label><select id="${id}" name="${esc(name)}" ${attrs}>` +
    (values || []).map(([val, text]) => `<option value="${esc(val)}" ${String(selected) === String(val) ? 'selected' : ''}>${esc(text)}</option>`).join('') +
    '</select>';
}

function figuresBlock(pairs) {
  return '<div class="figures">' + pairs.map(([label, value]) => `<div><strong>${esc(label)}</strong>${esc(value === null || value === undefined || value === '' ? '—' : value)}</div>`).join('') + '</div>';
}

/* ------------------------------ Board ------------------------------ */

function renderBoard() {
  const b = state.data.board;
  if (!b) return '<div class="card">Loading board…</div>';
  const handouts = (b.hand_outs_today || []).map(h => `
    <li>
      <strong>${esc(h.reference)}</strong> — ${esc(h.customer_name)} — tool ${esc(h.tool_number)}
      <span class="muted">(${esc(h.from_date)} to ${esc(h.to_date)})</span><br>
      Deposit recorded: ${h.deposit_taken ? 'yes (' + esc(h.deposit_taken_amount) + ')' : 'no'} ·
      ID photo on file: ${h.id_photo_on_file ? 'yes' : 'no'} ·
      Tool in repair: ${h.tool_in_repair ? 'yes' : 'no'}<br>
      ${h.can_hand_out ? '<span class="tag approved">ready to hand out</span>' : `<span class="blocked">Hand out tool unavailable: ${esc(h.block_reason)}</span>`}
    </li>`).join('') || '<li>No hand-outs are due today.</li>';
  const returns = (b.returns_due_today || []).map(r => `<li><strong>${esc(r.reference)}</strong> — ${esc(r.customer_name)} — tool ${esc(r.tool_number)} — due ${esc(r.due_date)}</li>`).join('') || '<li>No returns are due today.</li>';
  const late = (b.late_returns || []).map(r => `<li><strong>${esc(r.reference)}</strong> — ${esc(r.customer_name)} — tool ${esc(r.tool_number)} — due ${esc(r.due_date)} — <strong>${esc(r.late_days)} late day(s)</strong> — late fee so far ${esc(r.late_fee_total)} ${esc(r.currency)} (net ${esc(r.late_fee_net)} + VAT ${esc(r.late_fee_vat)})</li>`).join('') || '<li>Nothing is late.</li>';
  const counts = b.counts || {};
  const avail = state.results.availability;
  return `
  <div class="card">
    <h2>Today at the counter — shop local day ${esc(b.date)}</h2>
    ${figuresBlock([['Hand-outs due today', counts.hand_outs_today || 0], ['Returns due today', counts.returns_due_today || 0], ['Late hires', counts.late_returns || 0]])}
    <p class="hint">HireDesk records deposits and repayments and does not hold or move money.</p>
  </div>
  <div class="card"><h2>Hand-outs due today</h2><ul class="rows">${handouts}</ul></div>
  <div class="card"><h2>Still out and due back today</h2><ul class="rows">${returns}</ul></div>
  <div class="card"><h2>Late returns</h2><ul class="rows">${late}</ul></div>
  <div class="card">
    <h2>Which tools are free for these dates</h2>
    <form data-action="availability">
      ${fieldHtml('Free from date', 'from_date', `type="date" required value="${esc(state.availabilityInputs.from_date || shopToday())}"`)}
      ${fieldHtml('Free to date', 'to_date', `type="date" required value="${esc(state.availabilityInputs.to_date || addDays(shopToday(), 2))}"`)}
      ${fieldHtml('Tool number contains', 'tool_number', `type="text" value="${esc(state.availabilityInputs.tool_number || '')}"`)}
      <button type="submit">Find free tools</button>
      <div class="notice"></div>
    </form>
    ${avail ? `<h3>Free tools ${esc(avail.from_date)} to ${esc(avail.to_date)} (${esc(avail.count)})</h3>` + ((avail.free_tools || []).length ? '<ul class="rows">' + avail.free_tools.map(t => `<li>Tool <strong>${esc(t.number)}</strong> — ${esc(t.daily_price)} ${esc(t.currency)} a day, deposit ${esc(t.deposit)}</li>`).join('') + '</ul>' : '<p>No tool is free on those days.</p>') : ''}
  </div>`;
}

/* ------------------------------ Customers ------------------------------ */

function renderCustomers() {
  const list = (state.data.customers && state.data.customers.customers) || [];
  const rows = list.map(c => `<tr>
      <td>${esc(c.name)}</td><td>${esc(c.phone)}</td><td>${esc(c.email || '')}</td>
      <td>${tag(c.status)}</td><td>${c.has_id_photo ? 'on file' : 'missing'}</td>
    </tr>`).join('') || '<tr><td colspan="5">No customers yet.</td></tr>';
  const detail = state.detail.customer;
  let detailHtml = '';
  if (detail) {
    const photos = (detail.id_photos || []).map(p => `<li>${esc(p.filename)} — kind ${esc(p.kind)} — ${p.is_image ? 'image (shown inline when opened)' : 'not an image (downloaded with nosniff)'} — by ${esc(personName(p.uploaded_by))} at ${esc(p.uploaded_at)} <button type="button" class="small secondary" data-action="open-file" data-file-id="${esc(p.file_id)}">Open file</button></li>`).join('') || '<li>No ID photo on file.</li>';
    detailHtml = `
    <div class="panel">
      <h3>${esc(detail.name)} — ${tag(detail.status)}</h3>
      ${figuresBlock([['Phone', detail.phone], ['Email', detail.email || '—'], ['ID photo on file', detail.has_id_photo ? 'yes' : 'no']])}
      <h3>ID photo history (never overwritten)</h3>
      <ul class="rows">${photos}</ul>
      <form data-action="customer-change">
        <input type="hidden" name="customer_id" value="${esc(detail.customer_id)}">
        ${fieldHtml('Customer name', 'name', `type="text" value="${esc(detail.name)}" required`)}
        ${fieldHtml('Customer phone', 'phone', `type="text" value="${esc(detail.phone)}" required`)}
        ${fieldHtml('Customer email', 'email', `type="email" value="${esc(detail.email || '')}"`)}
        <button type="submit">Correct customer</button>
        <div class="notice"></div>
      </form>
      <form data-action="customer-photo" enctype="multipart/form-data">
        <input type="hidden" name="customer_id" value="${esc(detail.customer_id)}">
        ${fileFieldHtml('Newer ID photo', 'photo', 'required')}
        <button type="button" class="small secondary" data-action="capture-file" data-target="photo">Capture newer ID photo</button>
        <button type="submit">Add newer ID photo</button>
        <div class="notice"></div>
      </form>
      ${detail.status === 'closed' ? '<p class="hint">This customer is closed: history stays readable and no new booking is accepted.</p>' : `<form data-action="customer-close">
        <input type="hidden" name="customer_id" value="${esc(detail.customer_id)}">
        ${fieldHtml('Customer close reason', 'reason', 'type="text" required')}
        <button type="submit" class="danger">Close customer</button>
        <div class="notice"></div>
      </form>`}
    </div>`;
  }
  return `
  <div class="card">
    <h2>Customers of this shop</h2>
    <table><thead><tr><th>Name</th><th>Phone</th><th>Email</th><th>Status</th><th>ID photo</th></tr></thead><tbody>${rows}</tbody></table>
    <label for="pick-customer">Select customer</label>
    <select id="pick-customer" data-picker="customer">${options(list, 'customer_id', c => `${c.name} — ${c.phone} (${c.status})`, state.selected.customer)}</select>
    ${detailHtml}
  </div>
  <div class="card">
    <h2>Save a new customer</h2>
    <form data-action="customer-create" enctype="multipart/form-data">
      ${fieldHtml('Customer name', 'name', 'type="text" required')}
      ${fieldHtml('Customer phone', 'phone', 'type="text" required')}
      ${fieldHtml('Customer email', 'email', 'type="email"')}
      ${fileFieldHtml('ID photo', 'id_photo')}
      <button type="button" class="small secondary" data-action="capture-file" data-target="id_photo">Capture ID photo</button>
      <button type="submit">Save customer</button>
      <div class="notice"></div>
    </form>
  </div>`;
}

/* ------------------------------ Tools ------------------------------ */

function renderTools() {
  const tools = (state.data.tools && state.data.tools.tools) || [];
  const rows = tools.map(t => `<tr>
      <td>${esc(t.number)}</td><td>${esc(t.daily_price)}</td><td>${esc(t.deposit)} ${esc(t.currency)}</td>
      <td>${tag(t.status)}</td><td>${esc(t.repair_state)}</td>
      <td>${t.photo_file_id ? `<button type="button" class="small secondary" data-action="open-file" data-file-id="${esc(t.photo_file_id)}">Open tool photo</button>` : '—'}</td>
    </tr>`).join('') || '<tr><td colspan="6">No tools yet.</td></tr>';
  const chosen = tools.find(t => t.tool_id === state.selected.tool);
  let detailHtml = '';
  if (chosen) {
    const repairs = (state.detail.repairs && state.detail.repairs.repairs) || [];
    const repairRows = repairs.map((r, i) => `<li>Repair ${i + 1} — in ${esc(r.in_date)} — out ${esc(r.out_date || '—')} — ${tag(r.status)} — ${esc(r.reason)} ${r.note ? '— ' + esc(r.note) : ''}</li>`).join('') || '<li>No repairs on record.</li>';
    const openRepairs = repairs.filter(r => r.status === 'open');
    let actions = '';
    if (has('prices.manage')) {
      actions += `
      <form data-action="tool-number">
        <input type="hidden" name="tool_id" value="${esc(chosen.tool_id)}">
        ${fieldHtml('New tool number', 'number', `type="text" value="${esc(chosen.number)}" required`)}
        ${fieldHtml('Change reason', 'reason', 'type="text"')}
        <button type="submit">Change tool number</button>
        <div class="notice"></div>
      </form>
      <form data-action="tool-prices">
        <input type="hidden" name="tool_id" value="${esc(chosen.tool_id)}">
        ${fieldHtml('Daily price', 'daily_price', `type="text" inputmode="decimal" value="${esc(chosen.daily_price)}" required`)}
        ${fieldHtml('Deposit', 'deposit', `type="text" inputmode="decimal" value="${esc(chosen.deposit)}" required`)}
        ${fieldHtml('Price change reason', 'reason', 'type="text"')}
        <button type="submit">Save tool prices</button>
        <div class="notice"></div>
      </form>
      <form data-action="tool-photo" enctype="multipart/form-data">
        <input type="hidden" name="tool_id" value="${esc(chosen.tool_id)}">
        ${fileFieldHtml('New tool photo', 'photo', 'required')}
        <button type="button" class="small secondary" data-action="capture-file" data-target="photo">Capture new tool photo</button>
        <button type="submit">Add tool photo</button>
        <div class="notice"></div>
      </form>
      ${chosen.status !== 'retired' ? `<form data-action="tool-retire">
        <input type="hidden" name="tool_id" value="${esc(chosen.tool_id)}">
        ${fieldHtml('Retire reason', 'reason', 'type="text" required')}
        <button type="submit" class="danger">Retire tool</button>
        <div class="notice"></div>
      </form>` : ''}`;
    }
    if (has('repairs.manage') && chosen.status === 'active') {
      actions += `
      <form data-action="repair-start">
        <input type="hidden" name="tool_id" value="${esc(chosen.tool_id)}">
        ${fieldHtml('Repair reason', 'reason', 'type="text" required')}
        ${fieldHtml('Repair in date', 'in_date', `type="date" required value="${esc(shopToday())}"`)}
        <button type="submit">Start repair</button>
        <div class="notice"></div>
      </form>
      ${openRepairs.length ? `<form data-action="repair-finish">
        ${selectHtml('Select repair', 'repair_id', openRepairs.map(r => [r.repair_id, `in ${r.in_date} — ${r.reason}`]), openRepairs[0].repair_id)}
        ${fieldHtml('Out date', 'out_date', `type="date" required value="${esc(shopToday())}"`)}
        ${fieldHtml('Repair note', 'note', 'type="text"')}
        <button type="submit">Finish repair</button>
        <div class="notice"></div>
      </form>` : ''}`;
    }
    detailHtml = `<div class="panel">
      <h3>Tool ${esc(chosen.number)} — ${tag(chosen.status)}</h3>
      ${figuresBlock([['Daily price', chosen.daily_price + ' ' + chosen.currency], ['Deposit', chosen.deposit + ' ' + chosen.currency], ['Repair state', chosen.repair_state]])}
      <h3>Repair history</h3><ul class="rows">${repairRows}</ul>
      ${actions || '<p class="hint">Your role cannot change this tool.</p>'}
    </div>`;
  }
  const createHtml = has('prices.manage') ? `
  <div class="card">
    <h2>Save a new tool</h2>
    <form data-action="tool-create" enctype="multipart/form-data">
      ${fieldHtml('Tool number', 'number', 'type="text" required')}
      ${fieldHtml('Daily price', 'daily_price', 'type="text" inputmode="decimal" required')}
      ${fieldHtml('Deposit', 'deposit', 'type="text" inputmode="decimal" required')}
      ${fileFieldHtml('Tool photo', 'photo')}
      <button type="button" class="small secondary" data-action="capture-file" data-target="photo">Capture tool photo</button>
      <button type="submit">Save new tool number</button>
      <div class="notice"></div>
    </form>
  </div>` : '';
  return `
  <div class="card">
    <h2>Tools of this shop</h2>
    <table><thead><tr><th>Number</th><th>Daily price</th><th>Deposit</th><th>Status</th><th>Repair</th><th>Photo</th></tr></thead><tbody>${rows}</tbody></table>
    <label for="pick-tool">Select tool</label>
    <select id="pick-tool" data-picker="tool">${options(tools, 'tool_id', t => `${t.number} — ${t.status}`, state.selected.tool)}</select>
    ${detailHtml}
  </div>
  ${createHtml}`;
}

/* ------------------------------ Bookings ------------------------------ */

function customerName(id) {
  const c = ((state.data.customers && state.data.customers.customers) || []).find(x => x.customer_id === id);
  return c ? c.name : 'unknown customer';
}
function toolNumber(id) {
  const t = ((state.data.tools && state.data.tools.tools) || []).find(x => x.tool_id === id);
  return t ? t.number : 'unknown tool';
}
function personName(userId) {
  if (!userId) return '—';
  const list = (state.data.staff && state.data.staff.staff) || [];
  const hit = list.find(s => s.user_id === userId);
  if (hit) return hit.name || hit.email || 'a staff member';
  if (state.me && state.me.user_id === userId) return state.me.name || state.me.email || 'a staff member';
  return 'a former staff member';
}
function hireReference(hireId) {
  if (!hireId) return '—';
  const list = (state.data.hires && state.data.hires.hires) || [];
  const hit = list.find(h => h.hire_id === hireId);
  return hit ? hit.reference : '—';
}

function renderBookings() {
  const bookings = (state.data.bookings && state.data.bookings.bookings) || [];
  const rows = bookings.map(b => `<tr>
      <td>${esc(b.reference)}</td><td>${esc(customerName(b.customer_id))}</td><td>${esc(toolNumber(b.tool_id))}</td>
      <td>${esc(b.from_date)}</td><td>${esc(b.to_date)}</td><td>${tag(b.status)}</td><td>${b.deposit_taken_amount ? esc(b.deposit_taken_amount) : 'no'}</td>
    </tr>`).join('') || '<tr><td colspan="7">No bookings yet.</td></tr>';
  const chosen = bookings.find(b => b.booking_id === state.selected.booking);
  let detailHtml = '';
  if (chosen) {
    const canHandOut = chosen.status === 'booked' && !chosen.block_reason && has('hires.manage');
    const actions = [];
    if (chosen.status === 'booked') {
      actions.push(`<form data-action="booking-days">
        <input type="hidden" name="booking_id" value="${esc(chosen.booking_id)}">
        ${fieldHtml('New from date', 'from_date', `type="date" value="${esc(chosen.from_date)}" required`)}
        ${fieldHtml('New to date', 'to_date', `type="date" value="${esc(chosen.to_date)}" required`)}
        <button type="submit">Change booking days</button><div class="notice"></div>
      </form>`);
      if (!chosen.deposit_taken_amount) {
        actions.push(`<form data-action="booking-deposit">
          <input type="hidden" name="booking_id" value="${esc(chosen.booking_id)}">
          ${fieldHtml('Deposit amount', 'amount', `type="text" inputmode="decimal" value="${esc(chosen.deposit_due)}" required`)}
          <button type="submit">Record deposit</button><div class="notice"></div>
          <p class="hint">HireDesk records the deposit taken at the counter; it does not hold or move money.</p>
        </form>`);
      }
      actions.push(`<form data-action="booking-cancel">
        <input type="hidden" name="booking_id" value="${esc(chosen.booking_id)}">
        ${fieldHtml('Cancel reason', 'reason', 'type="text" required')}
        <button type="submit" class="danger">Cancel booking</button><div class="notice"></div>
      </form>`);
    }
    let handOutHtml = '';
    if (chosen.status === 'booked') {
      if (canHandOut) {
        handOutHtml = `<form data-action="hand-out" enctype="multipart/form-data">
          <input type="hidden" name="booking_id" value="${esc(chosen.booking_id)}">
          ${fieldHtml('Hand-out condition', 'condition_note', 'type="text" required')}
          ${fileFieldHtml('Hand-out photo', 'photo', 'required')}
          <button type="button" class="small secondary" data-action="capture-file" data-target="photo">Capture hand-out photo</button>
          ${fileFieldHtml('Extra hand-out photo', 'photo_extra')}
          <button type="submit">Hand out tool</button><div class="notice"></div>
          <p class="hint">HireDesk records the deposit; it does not hold or move money.</p>
        </form>`;
      } else {
        handOutHtml = `<div class="blocked">Hand out tool unavailable: ${esc(chosen.block_reason || 'your role cannot hand out')}</div>`;
      }
    }
    detailHtml = `<div class="panel">
      <h3>Booking ${esc(chosen.reference)} — ${tag(chosen.status)}</h3>
      ${figuresBlock([['Customer', customerName(chosen.customer_id)], ['Tool', toolNumber(chosen.tool_id)], ['From', chosen.from_date], ['To', chosen.to_date], ['Daily price', chosen.daily_price], ['Deposit due', chosen.deposit_due], ['Deposit taken', chosen.deposit_taken_amount || 'not yet'], ['Hire', hireReference(chosen.hire_id)]])}
      ${chosen.block_reason ? `<div class="blocked">Cannot hand out now: ${esc(chosen.block_reason)}</div>` : ''}
      ${actions.join('')}${handOutHtml}
    </div>`;
  }
  const customers = (state.data.customers && state.data.customers.customers) || [];
  const tools = ((state.data.tools && state.data.tools.tools) || []).filter(t => t.status !== 'retired');
  const avail = state.results.availability;
  return `
  <div class="card">
    <h2>Book a tool</h2>
    <form data-action="booking-create">
      <label for="book-customer">Customer</label>
      <select id="book-customer" name="customer_id" required>${options(customers.filter(c => c.status === 'active'), 'customer_id', c => `${c.name} — ${c.phone}`, '').replace('<option value=""', '<option value=""')}</select>
      <label for="book-tool">Tool</label>
      <select id="book-tool" name="tool_id" required>${options(tools, 'tool_id', t => `${t.number} (${t.status})`, '').replace('-- choose --', '-- choose --')}</select>
      ${fieldHtml('From date', 'from_date', `type="date" required value="${esc(shopToday())}"`)}
      ${fieldHtml('To date', 'to_date', `type="date" required value="${esc(addDays(shopToday(), 4))}"`)}
      <button type="submit">Book tool</button>
      <div class="notice"></div>
    </form>
  </div>
  <div class="card">
    <h2>Bookings of this shop</h2>
    <table><thead><tr><th>Reference</th><th>Customer</th><th>Tool</th><th>From</th><th>To</th><th>Status</th><th>Deposit taken</th></tr></thead><tbody>${rows}</tbody></table>
    <label for="pick-booking">Select booking</label>
    <select id="pick-booking" data-picker="booking">${options(bookings, 'booking_id', b => `${b.reference} — ${customerName(b.customer_id)} — ${toolNumber(b.tool_id)} (${b.status})`, state.selected.booking)}</select>
    ${detailHtml}
  </div>
  <div class="card">
    <h2>Which tools are free for these dates</h2>
    <form data-action="availability">
      ${fieldHtml('Booking free from', 'from_date', `type="date" required value="${esc(state.availabilityInputs.from_date || shopToday())}"`)}
      ${fieldHtml('Booking free to', 'to_date', `type="date" required value="${esc(state.availabilityInputs.to_date || addDays(shopToday(), 2))}"`)}
      ${fieldHtml('Tool number contains', 'tool_number', `type="text" value="${esc(state.availabilityInputs.tool_number || '')}"`)}
      <button type="submit">Find free tools</button>
      <div class="notice"></div>
    </form>
    ${avail ? `<h3>Free tools ${esc(avail.from_date)} to ${esc(avail.to_date)} (${esc(avail.count)})</h3>` + ((avail.free_tools || []).length ? '<ul class="rows">' + avail.free_tools.map(t => `<li>Tool <strong>${esc(t.number)}</strong> — ${esc(t.daily_price)} ${esc(t.currency)} a day</li>`).join('') + '</ul>' : '<p>No tool is free on those days.</p>') : ''}
  </div>`;
}

/* ------------------------------ Hires ------------------------------ */

function renderHires() {
  const hires = (state.data.hires && state.data.hires.hires) || [];
  const rows = hires.map(h => `<tr>
      <td>${esc(h.reference)}</td><td>${esc(h.customer_name)}</td><td>${esc(h.tool_number)}</td>
      <td>${tag(h.status)}</td><td>${esc(h.hand_out_date)}</td><td>${esc(h.due_date)}</td><td>${esc(h.late_days)}</td>
      <td>${esc(h.owed_amount)}</td><td>${esc(h.owed_remaining)}</td>
    </tr>`).join('') || '<tr><td colspan="9">No hires yet.</td></tr>';
  let detailHtml = '';
  const hire = state.detail.hire;
  if (hire) {
    const damages = state.detail.damages || [];
    const waivers = state.detail.waivers || [];
    const corrections = state.detail.corrections || [];
    const closed = hire.status === 'closed' || hire.status === 'closed_lost';
    const canHires = has('hires.manage');
    const canConditions = has('conditions.write');
    const canDamages = has('damages.write');
    const canApprove = has('approvals.decide');
    const canWaiveReq = has('waivers.request');
    const parts = [];

    parts.push(figuresBlock([
      ['Status', hire.status], ['Handed out', hire.hand_out_date], ['Due back', hire.due_date], ['Returned', hire.return_date || '—'],
      ['Daily price', hire.daily_price + ' ' + hire.currency], ['Deposit taken', hire.deposit_taken_amount], ['Hire days', hire.hire_days],
      ['Hire net', hire.hire_net], ['Hire VAT', hire.hire_vat], ['Hire total', hire.hire_total],
      ['Late days', hire.late_days], ['Late fee net', hire.late_fee_net], ['Late fee VAT', hire.late_fee_vat], ['Late fee total', hire.late_fee_total],
      ['Waived', hire.waived_amount], ['Approved damage', hire.damage_total], ['Total charges', hire.total_charges],
      ['Deposit refund due', hire.deposit_refund_due], ['Deposit refunded', hire.deposit_refunded_amount],
      ['Owed', hire.owed_amount], ['Owed remaining', hire.owed_remaining], ['Notice', hire.notification_state], ['Closed at', hire.closed_at || '—'],
    ]));
    parts.push(`<h3>Condition at hand-out and at return</h3>
      <div class="row">
        <div class="panel"><strong>Hand-out condition</strong><br>${esc(hire.hand_out_condition || '—')}<br>
          ${hire.hand_out_photo_file_id ? `<button type="button" class="small secondary" data-action="open-file" data-file-id="${esc(hire.hand_out_photo_file_id)}">Open hand-out photo</button>` : '<span class="hint">no hand-out photo</span>'}</div>
        <div class="panel"><strong>Return condition</strong><br>${esc(hire.return_condition || '—')}<br>
          ${hire.return_photo_file_id ? `<button type="button" class="small secondary" data-action="open-file" data-file-id="${esc(hire.return_photo_file_id)}">Open return photo</button>` : '<span class="hint">no return photo</span>'}</div>
      </div>`);
    parts.push(`<div class="toolbar">
      <button type="button" class="small secondary" data-action="open-agreement" data-hire-id="${esc(hire.hire_id)}">Open agreement</button>
      ${closed ? `<button type="button" class="small secondary" data-action="open-receipt" data-hire-id="${esc(hire.hire_id)}">Open receipt</button>` : ''}
      ${canHires && hire.notification_state !== 'sent' ? `<button type="button" class="small secondary" data-action="notify-hire" data-hire-id="${esc(hire.hire_id)}">Send notice</button>` : ''}
    </div>`);
    if (hire.notification_state === 'failed' && hire.notification_error) parts.push(`<div class="warn">Notice could not be sent: ${esc(hire.notification_error)}</div>`);

    if (canHires && hire.status === 'out') {
      parts.push(`<form data-action="hire-return">
        <h3>Record return</h3>
        ${fieldHtml('Return date', 'return_date', `type="date" required value="${esc(shopToday())}"`)}
        ${fieldHtml('Return note', 'note', 'type="text"')}
        <button type="submit">Record return</button><div class="notice"></div>
      </form>`);
    }
    if (canConditions && hire.status === 'awaiting_check') {
      parts.push(`<form data-action="hire-condition" enctype="multipart/form-data">
        <h3>Record return condition</h3>
        ${fieldHtml('Return condition note', 'condition_note', 'type="text" required')}
        ${fileFieldHtml('Return condition photo', 'photo', 'required')}
        <button type="button" class="small secondary" data-action="capture-file" data-target="photo">Capture return photo</button>
        ${fileFieldHtml('Extra return photo', 'photo_extra')}
        <button type="submit">Record return condition</button><div class="notice"></div>
      </form>`);
    }
    if (canConditions && !closed && hire.status !== 'out') {
      parts.push(`<form data-action="condition-correct">
        <h3>Correct condition</h3>
        ${selectHtml('Condition to correct', 'which', [['return_condition', 'Return condition'], ['hand_out_condition', 'Hand-out condition']], 'return_condition')}
        ${fieldHtml('New condition', 'new_condition', 'type="text" required')}
        ${fieldHtml('Condition correction reason', 'reason', 'type="text" required')}
        <button type="submit">Correct condition</button><div class="notice"></div>
      </form>`);
    }

    if (canDamages && hire.status !== 'out' && !closed) {
      parts.push(`<form data-action="damage-create" enctype="multipart/form-data">
        <h3>Write damage</h3>
        ${fieldHtml('Damage description', 'description', 'type="text" required')}
        ${fieldHtml('Damage cost', 'cost_aed', 'type="text" inputmode="decimal" required')}
        ${fileFieldHtml('Damage photo', 'photo', 'required')}
        <button type="button" class="small secondary" data-action="capture-file" data-target="photo">Capture damage photo</button>
        <button type="submit">Write damage</button><div class="notice"></div>
      </form>`);
    }
    if (damages.length) {
      const dmgRows = damages.map(d => `<li>
          <strong>${esc(d.description)}</strong> — ${tag(d.status)} — ${esc(d.cost_aed)} ${esc(d.currency)} — version ${esc(d.version)}
          ${d.self_approved ? ' — approved by the same person (one-manager shop)' : ''}
          ${d.refuse_reason ? ' — refused: ' + esc(d.refuse_reason) : ''}
          <details><summary>Versions and photos</summary>
            <ul>${(d.versions || []).map(v => `<li>v${esc(v.version)}: ${esc(v.cost_aed)} — ${tag(v.status)} — by ${esc(personName(v.created_by))} at ${esc(v.created_at)} ${v.self_approved ? '(one and the same person)' : ''}</li>`).join('')}</ul>
            <ul>${(d.photos || []).map(p => `<li>${esc(p.filename)} (${esc(p.kind)}) ${p.note ? '— ' + esc(p.note) : ''} <button type="button" class="small secondary" data-action="open-file" data-file-id="${esc(p.file_id)}">Open damage photo</button></li>`).join('')}</ul>
          </details>
        </li>`).join('');
      parts.push(`<h3>Damages on this hire</h3><ul class="rows">${dmgRows}</ul>`);
      parts.push(`<label for="pick-damage">Select damage</label><select id="pick-damage" data-picker="damage">${options(damages, 'damage_id', d => `${d.description} — ${d.status} — ${d.cost_aed}`, state.selected.damage)}</select>`);
      const pickedDamage = damages.find(d => d.damage_id === state.selected.damage) || damages[0];
      if (pickedDamage) {
        const did = pickedDamage.damage_id;
        if (canApprove && pickedDamage.status === 'pending') {
          parts.push(`<form data-action="damage-approve"><input type="hidden" name="damage_id" value="${esc(did)}">
            <h3>Approve damage</h3>${fieldHtml('Approval note', 'note', 'type="text"')}
            <button type="submit">Approve damage</button><div class="notice"></div></form>`);
          parts.push(`<form data-action="damage-refuse"><input type="hidden" name="damage_id" value="${esc(did)}">
            <h3>Refuse damage</h3>${fieldHtml('Refusal reason', 'reason', 'type="text" required')}
            <button type="submit" class="danger">Refuse damage</button><div class="notice"></div></form>`);
        }
        if (canDamages && pickedDamage.status !== 'refused' && !closed) {
          parts.push(`<form data-action="damage-cost"><input type="hidden" name="damage_id" value="${esc(did)}">
            <h3>Change damage cost</h3>${fieldHtml('New damage cost', 'cost_aed', `type="text" inputmode="decimal" required`)}
            ${fieldHtml('Cost change reason', 'reason', 'type="text" required')}
            <button type="submit">Change damage cost</button><div class="notice"></div></form>`);
          parts.push(`<form data-action="damage-evidence" enctype="multipart/form-data"><input type="hidden" name="damage_id" value="${esc(did)}">
            <h3>Add damage evidence</h3>${fieldHtml('Evidence note', 'note', 'type="text"')}
            ${fileFieldHtml('Evidence photo', 'photo', 'required')}
            <button type="button" class="small secondary" data-action="capture-file" data-target="photo">Capture evidence photo</button>
            <button type="submit">Add damage evidence</button><div class="notice"></div></form>`);
        }
        if (canDamages && pickedDamage.status !== 'refused') {
          parts.push(`<form data-action="damage-correct"><input type="hidden" name="damage_id" value="${esc(did)}">
            <h3>Correct damage cost</h3>${fieldHtml('Corrected damage cost', 'cost_aed', 'type="text" inputmode="decimal" required')}
            ${fieldHtml('Damage correction reason', 'reason', 'type="text" required')}
            <button type="submit">Correct damage cost</button><div class="notice"></div></form>`);
        }
      }
    }
    if (canDamages && closed) {
      parts.push(`<form data-action="post-close-damage" enctype="multipart/form-data">
        <h3>Add post-close damage</h3>
        ${fieldHtml('Post-close damage description', 'description', 'type="text" required')}
        ${fieldHtml('Post-close damage cost', 'cost_aed', 'type="text" inputmode="decimal" required')}
        ${fileFieldHtml('Post-close damage photo', 'photo', 'required')}
        <button type="button" class="small secondary" data-action="capture-file" data-target="photo">Capture post-close photo</button>
        ${fieldHtml('Post-close damage reason', 'reason', 'type="text" required')}
        <button type="submit">Add post-close damage</button><div class="notice"></div>
      </form>`);
    }

    if (waivers.length) {
      parts.push(`<h3>Waiver requests</h3><ul class="rows">${waivers.map(w => `<li>${esc(w.waived_amount)} ${esc(w.currency)} — ${tag(w.status)} — reason: ${esc(w.reason)} — requested by ${esc(personName(w.requested_by))} ${w.applied_amount ? '— applied ' + esc(w.applied_amount) : ''} ${w.self_approved ? '— approved by the same person (one-manager shop)' : ''} ${w.refuse_reason ? '— refused: ' + esc(w.refuse_reason) : ''}</li>`).join('')}</ul>`);
      const pendingWaivers = waivers.filter(w => w.status === 'pending');
      if (canApprove && pendingWaivers.length) {
        parts.push(`<label for="pick-waiver">Select waiver</label><select id="pick-waiver" data-picker="waiver">${options(pendingWaivers, 'waiver_id', w => `${w.waived_amount} — ${w.reason}`, state.selected.waiver)}</select>`);
        const wid = state.selected.waiver && pendingWaivers.some(w => w.waiver_id === state.selected.waiver) ? state.selected.waiver : pendingWaivers[0].waiver_id;
        parts.push(`<form data-action="waiver-approve"><input type="hidden" name="waiver_id" value="${esc(wid)}"><button type="submit">Approve waiver</button><div class="notice"></div></form>`);
        parts.push(`<form data-action="waiver-refuse"><input type="hidden" name="waiver_id" value="${esc(wid)}">${fieldHtml('Waiver refusal reason', 'reason', 'type="text" required')}<button type="submit" class="danger">Refuse waiver</button><div class="notice"></div></form>`);
      }
    }
    if (canWaiveReq && !closed && hire.status !== 'settled') {
      parts.push(`<form data-action="waiver-request">
        <h3>Request waiver</h3>
        ${fieldHtml('Waiver amount', 'waived_amount', 'type="text" inputmode="decimal" required')}
        ${fieldHtml('Waiver reason', 'reason', 'type="text" required')}
        <button type="submit">Request waiver</button><div class="notice"></div>
      </form>`);
    }

    if (canHires && hire.status === 'returned') {
      parts.push(`<form data-action="settle"><h3>Settle deposit</h3><button type="submit">Settle deposit</button><div class="notice"></div>
        <p class="hint">HireDesk records deposits and repayments and does not hold or move money.</p></form>`);
    }
    if (canHires && hire.status === 'settled') {
      parts.push(`<form data-action="close-hire"><h3>Close hire</h3><button type="submit">Close hire</button><div class="notice"></div></form>`);
    }
    if (canApprove && hire.status === 'out') {
      parts.push(`<form data-action="close-lost"><h3>Close as lost</h3>
        ${fieldHtml('Lost date', 'lost_date', `type="date" required value="${esc(shopToday())}"`)}
        ${fieldHtml('Lost reason', 'reason', 'type="text" required')}
        <button type="submit" class="danger">Close as lost</button><div class="notice"></div></form>`);
    }
    if (canHires && closed && parseFloat(hire.owed_remaining || '0') > 0) {
      parts.push(`<form data-action="owed-payment"><h3>Record owed payment</h3>
        ${fieldHtml('Owed payment amount', 'amount', 'type="text" inputmode="decimal" required')}
        ${fieldHtml('Owed payment note', 'note', 'type="text"')}
        <button type="submit">Record owed payment</button><div class="notice"></div>
        <p class="hint">HireDesk records this owed payment at the counter; it does not hold or move money.</p></form>`);
      if (canApprove) {
        parts.push(`<form data-action="owed-writeoff"><h3>Write off owed</h3>
          ${fieldHtml('Write-off reason', 'reason', 'type="text" required')}
          <button type="submit" class="danger">Write off owed</button><div class="notice"></div></form>`);
      }
    }
    if (canHires) {
      parts.push(`<form data-action="hire-correct">
        <h3>Correct hire value</h3>
        ${selectHtml('Field to correct', 'field', [['hand_out_date','hand_out_date'],['due_date','due_date'],['return_date','return_date'],['daily_price','daily_price'],['deposit_taken_amount','deposit_taken_amount'],['hand_out_condition','hand_out_condition'],['return_condition','return_condition']], 'return_date')}
        ${fieldHtml('New date', 'new_date', 'type="date"')}
        ${fieldHtml('New amount', 'new_amount', 'type="text" inputmode="decimal"')}
        ${fieldHtml('New text', 'new_text', 'type="text"')}
        ${fieldHtml('Correction reason', 'reason', 'type="text" required')}
        <button type="submit">Correct value</button><div class="notice"></div>
      </form>`);
    }
    if (corrections.length) {
      parts.push(`<h3>Corrections (old value kept beside the new)</h3><ul class="rows">${corrections.map(c => `<li>${esc(c.field)}: ${esc(c.old_value)} → ${esc(c.new_value)} — ${tag(c.status)} — ${esc(c.reason)} — by ${esc(personName(c.corrected_by))} at ${esc(c.corrected_at)}</li>`).join('')}</ul>`);
    }
    detailHtml = `<div class="panel">
      <h3>Hire ${esc(hire.reference)} — ${tag(hire.status)}</h3>
      ${parts.join('')}
    </div>`;
  }
  return `
  <div class="card">
    <h2>Hires of this shop (closed hires are marked closed)</h2>
    <table><thead><tr><th>Reference</th><th>Customer</th><th>Tool</th><th>Status</th><th>Handed out</th><th>Due</th><th>Late days</th><th>Owed</th><th>Owed remaining</th></tr></thead><tbody>${rows}</tbody></table>
    <label for="pick-hire">Select hire</label>
    <select id="pick-hire" data-picker="hire">${options(hires, 'hire_id', h => `${h.reference} — ${h.customer_name} — ${h.tool_number} (${h.status})`, state.selected.hire)}</select>
  </div>
  ${detailHtml || '<div class="card"><p class="hint">Pick a hire to see its figures, conditions, damages, waivers and actions.</p></div>'}`;
}

/* ------------------------------ Reports ------------------------------ */

function renderReports() {
  const docs = state.documents.length ? `<h3>Documents produced this session (latest version counts)</h3><ul class="rows">${state.documents.map(d => `<li>${esc(d.file_name)} — ${esc(d.doc_type || d.format || '')} — sha256 ${esc(d.sha256 || '')} <button type="button" class="small secondary" data-action="open-document" data-document-id="${esc(d.document_id)}">Download ${esc(d.file_name)}</button></li>`).join('')}</ul>` : '';
  return `
  <div class="card">
    <h2>Monthly hires, late fees and damage report</h2>
    <form data-action="report-monthly">
      ${fieldHtml('Report month', 'month', 'type="text" placeholder="YYYY-MM"')}
      ${selectHtml('Report format', 'format', [['xlsx','xlsx'],['pdf','pdf']], 'xlsx')}
      <button type="submit">Generate monthly report</button>
      <div class="notice"></div>
    </form>
  </div>
  <div class="card">
    <h2>Shop data export</h2>
    <form data-action="export-data">
      ${selectHtml('Export format', 'format', [['csv','csv'],['pdf','pdf']], 'csv')}
      <button type="submit">Export shop data</button>
      <div class="notice"></div>
    </form>
  </div>
  <div class="card">${docs || '<p class="hint">No document produced yet.</p>'}</div>`;
}

/* ------------------------------ Chat ------------------------------ */

function renderChat() {
  const res = state.results.chat;
  const answer = res ? `<div class="panel"><h3>Answer</h3><p>${esc(res.answer)}</p>
    ${res.citations && res.citations.length ? '<h3>Citations</h3><ul class="rows">' + res.citations.map(c => `<li>${esc(c.type)} ${esc(c.reference)}</li>`).join('') + '</ul>' : ''}</div>` : '';
  return `
  <div class="card">
    <h2>Ask HireDesk about this shop's records</h2>
    <form data-action="chat-ask">
      ${fieldHtml('Question', 'question', 'type="text" required placeholder="Where is tool 114? What is late? What is owed?"')}
      <button type="submit">Ask</button>
      <div class="notice"></div>
    </form>
    <p class="hint">Answers come only from this shop's records with their source cited; a question with no record is answered "I do not know".</p>
  </div>
  ${answer}`;
}

/* ------------------------------ Staff ------------------------------ */

function renderStaff() {
  const staff = (state.data.staff && state.data.staff.staff) || [];
  const rows = staff.map(s => `<tr><td>${esc(s.name)}</td><td>${esc(s.email)}</td><td>${esc(s.role)}</td><td>${tag(s.status)}</td></tr>`).join('') || '<tr><td colspan="4">No staff yet.</td></tr>';
  const chosen = staff.find(s => s.user_id === state.selected.staff);
  let detailHtml = '';
  if (chosen) {
    detailHtml = chosen.status === 'closed' ? `<div class="panel">
      <h3>${esc(chosen.name)} — ${esc(chosen.email)} — ${tag(chosen.status)}</h3>
      <p class="hint">This account is closed; everything it entered stays in the shop with its name.</p>
    </div>` : `<div class="panel">
      <h3>${esc(chosen.name)} — ${esc(chosen.email)} — ${tag(chosen.status)}</h3>
      <form data-action="staff-role">
        <input type="hidden" name="user_id" value="${esc(chosen.user_id)}">
        ${selectHtml('New role', 'role', [['counter','counter'],['workshop','workshop'],['manager','manager']], chosen.role)}
        <button type="submit">Change role</button><div class="notice"></div>
      </form>
      <form data-action="staff-reset">
        <input type="hidden" name="user_id" value="${esc(chosen.user_id)}">
        <button type="submit" class="secondary">Start password reset</button><div class="notice"></div>
      </form>
      <form data-action="staff-close">
        <input type="hidden" name="user_id" value="${esc(chosen.user_id)}">
        ${fieldHtml('Close account reason', 'reason', 'type="text" required')}
        <button type="submit" class="danger">Close account</button><div class="notice"></div>
      </form>
    </div>`;
  }
  return `
  <div class="card">
    <h2>Staff of this shop</h2>
    <table><thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Status</th></tr></thead><tbody>${rows}</tbody></table>
    <label for="pick-staff">Select staff member</label>
    <select id="pick-staff" data-picker="staff">${options(staff, 'user_id', s => `${s.name} — ${s.email} (${s.role}, ${s.status})`, state.selected.staff)}</select>
    ${detailHtml}
  </div>
  <div class="card">
    <h2>Add staff member</h2>
    <form data-action="staff-add">
      ${fieldHtml('Member name', 'name', 'type="text" required')}
      ${fieldHtml('Member email', 'email', 'type="email" required')}
      ${selectHtml('Member role', 'role', [['counter','counter'],['workshop','workshop'],['manager','manager']], 'counter')}
      ${fieldHtml('Member password', 'password', 'type="password" required')}
      <p class="hint">Passwords are 10 to 128 characters (minimum 10, maximum 128).</p>
      <button type="submit">Add staff member</button><div class="notice"></div>
    </form>
  </div>`;
}

/* ------------------------------ Audit ------------------------------ */

function renderAudit() {
  const audit = state.data.audit;
  const verify = state.data.verify;
  const entries = audit ? `<h3>Audit entries (newest first, total ${esc(audit.total)})</h3><ul class="rows">${(audit.entries || []).map(e => `<li>#${esc(e.number)} — ${esc(e.action)} — by ${esc(personName(e.principal_id))} — ${esc(e.resource_type || '')} — ${esc(e.happened_at)} — hash ${esc((e.hash || '').slice(0, 16))}…</li>`).join('') || '<li>No entries.</li>'}</ul>` : '';
  const verified = verify ? `<div class="${verify.verified ? 'ok' : 'error'}">Chain verified: ${verify.verified ? 'yes' : 'NO'} — records walked: ${esc(verify.records_walked)} — violations: ${(verify.violations || []).length ? esc(JSON.stringify(verify.violations)) : 'none'}</div>` : '';
  return `
  <div class="card">
    <h2>Audit trail of this shop</h2>
    <div class="toolbar">
      <button type="button" data-action="audit-load">Load audit</button>
      <button type="button" data-action="audit-verify">Verify chain</button>
    </div>
    <div id="audit-result">${verified}${entries}</div>
  </div>`;
}

/* ------------------------------ Account ------------------------------ */

function renderAccount() {
  return `
  <div class="card">
    <h2>Change my password</h2>
    <form data-action="change-password">
      ${fieldHtml('Current password', 'current_password', 'type="password" required')}
      ${fieldHtml('New password', 'new_password', 'type="password" required')}
      <p class="hint">New passwords are 10 to 128 characters (minimum 10, maximum 128).</p>
      <button type="submit">Change password</button><div class="notice"></div>
    </form>
    <p class="hint">Changing your password ends your other sign-ins.</p>
  </div>`;
}

/* ------------------------------ Actions ------------------------------ */

async function uploadWithFile(method, path, formEl, fieldMap) {
  const data = new FormData();
  for (const [formName, apiName] of Object.entries(fieldMap)) {
    const input = formEl.elements[formName];
    if (!input) continue;
    if (input.type === 'file') {
      if (input.files && input.files.length) data.append(apiName, input.files[0], input.files[0].name);
    } else if (input.value !== undefined && String(input.value).trim() !== '') {
      data.append(apiName, input.value);
    }
  }
  return api(method, path, { form: data });
}

async function handleAction(action, form) {
  const val = name => {
    const field = form.elements[name];
    return field ? String(field.value || '').trim() : '';
  };
  const json = obj => api('POST', actionPath(action, form), { json: obj });

  switch (action) {
    case 'availability': {
      state.availabilityInputs = { from_date: val('from_date'), to_date: val('to_date'), tool_number: val('tool_number') };
      const qs = new URLSearchParams({ from_date: val('from_date'), to_date: val('to_date') });
      if (val('tool_number')) qs.set('tool_number', val('tool_number'));
      state.results.availability = await api('GET', '/api/availability?' + qs.toString());
      persistView();
      return 'Free tools listed below.';
    }
    case 'customer-create': {
      const out = await uploadWithFile('POST', '/api/customers', form, { name: 'name', phone: 'phone', email: 'email', id_photo: 'id_photo' });
      state.selected.customer = out.customer_id;
      return 'Customer saved.';
    }
    case 'customer-change': {
      await json({ name: val('name'), phone: val('phone'), email: val('email') || null });
      return 'Customer corrected.';
    }
    case 'customer-photo': {
      await uploadWithFile('POST', `/api/customers/${val('customer_id')}/id-photos`, form, { photo: 'photo' });
      return 'Newer ID photo added; older photos are kept.';
    }
    case 'customer-close': {
      await json({ reason: val('reason') });
      return 'Customer closed; history stays readable.';
    }
    case 'tool-create': {
      const out = await uploadWithFile('POST', '/api/tools', form, { number: 'number', daily_price: 'daily_price', deposit: 'deposit', photo: 'photo' });
      state.selected.tool = out.tool_id;
      return 'Tool saved.';
    }
    case 'tool-number': {
      await api('PATCH', `/api/tools/${val('tool_id')}`, { json: { number: val('number'), reason: val('reason') || null } });
      return 'Tool number changed; earlier snapshots stand.';
    }
    case 'tool-prices': {
      await api('PATCH', `/api/tools/${val('tool_id')}`, { json: { daily_price: val('daily_price'), deposit: val('deposit'), reason: val('reason') || null } });
      return 'Prices saved; earlier snapshots stand.';
    }
    case 'tool-photo': {
      await uploadWithFile('POST', `/api/tools/${val('tool_id')}/photo`, form, { photo: 'photo' });
      return 'Tool photo added.';
    }
    case 'tool-retire': {
      await api('POST', `/api/tools/${val('tool_id')}/retire`, { json: { reason: val('reason') } });
      return 'Tool retired; history stays readable.';
    }
    case 'repair-start': {
      await api('POST', `/api/tools/${val('tool_id')}/repairs`, { json: { reason: val('reason'), in_date: val('in_date') } });
      return 'Repair started; the tool cannot be booked or handed out while open.';
    }
    case 'repair-finish': {
      await api('POST', `/api/repairs/${val('repair_id')}/finish`, { json: { out_date: val('out_date'), note: val('note') || null } });
      return 'Repair finished; the tool can be booked again.';
    }
    case 'booking-create': {
      const out = await api('POST', '/api/bookings', { json: { customer_id: val('customer_id'), tool_id: val('tool_id'), from_date: val('from_date'), to_date: val('to_date') } });
      state.selected.booking = out.booking_id;
      return 'Booking saved: ' + out.reference;
    }
    case 'booking-days': {
      await api('PATCH', `/api/bookings/${val('booking_id')}/days`, { json: { from_date: val('from_date'), to_date: val('to_date') } });
      return 'Booking days changed.';
    }
    case 'booking-deposit': {
      await api('POST', `/api/bookings/${val('booking_id')}/deposit`, { json: { amount: val('amount') } });
      return 'Deposit recorded as taken (recorded, not held or moved).';
    }
    case 'booking-cancel': {
      const out = await api('POST', `/api/bookings/${val('booking_id')}/cancel`, { json: { reason: val('reason') } });
      return 'Booking cancelled; deposit returned: ' + out.deposit_returned_amount;
    }
    case 'hand-out': {
      const out = await uploadWithFile('POST', `/api/bookings/${val('booking_id')}/hand-out`, form, { condition_note: 'condition_note', photo: 'photo', photo_extra: 'photo_extra' });
      state.selected.hire = out.hire_id;
      state.selected.booking = '';
      state.tab = 'hires';
      return 'Tool handed out: hire ' + out.reference + '; notice ' + out.notification_state;
    }
    case 'hire-return': {
      await api('POST', `/api/hires/${val('hire_id') || state.detail.hire.hire_id}/return`, { json: { return_date: val('return_date'), note: val('note') || null } });
      return 'Return recorded; record the return condition next.';
    }
    case 'hire-condition': {
      await uploadWithFile('POST', `/api/hires/${state.detail.hire.hire_id}/condition`, form, { condition_note: 'condition_note', photo: 'photo', photo_extra: 'photo_extra' });
      return 'Return condition recorded.';
    }
    case 'condition-correct': {
      const which = val('which') === 'hand_out_condition' ? 'handout-condition' : 'return-condition';
      await api('POST', `/api/hires/${state.detail.hire.hire_id}/${which}/correct`, { json: { new_condition: val('new_condition'), reason: val('reason') } });
      return 'Condition corrected; the old value stays in history.';
    }
    case 'damage-create': {
      const out = await uploadWithFile('POST', `/api/hires/${state.detail.hire.hire_id}/damages`, form, { description: 'description', cost_aed: 'cost_aed', photo: 'photo' });
      state.selected.damage = out.damage_id;
      return 'Damage written; it charges nothing until the manager approves it.';
    }
    case 'damage-approve': {
      const out = await api('POST', `/api/damages/${val('damage_id')}/approve`, { json: { note: val('note') || null } });
      return 'Damage approved: ' + out.charged_amount + (out.self_approved ? ' (one and the same person approved it)' : '');
    }
    case 'damage-refuse': {
      await api('POST', `/api/damages/${val('damage_id')}/refuse`, { json: { reason: val('reason') } });
      return 'Damage refused; nothing is charged.';
    }
    case 'damage-cost': {
      await api('PATCH', `/api/damages/${val('damage_id')}/cost`, { json: { cost_aed: val('cost_aed'), reason: val('reason') } });
      return 'Damage cost changed; it needs the manager approval again.';
    }
    case 'damage-evidence': {
      await uploadWithFile('POST', `/api/damages/${val('damage_id')}/evidence`, form, { note: 'note', photo: 'photo' });
      return 'Evidence added; a new approval is needed.';
    }
    case 'damage-correct': {
      await api('POST', `/api/damages/${val('damage_id')}/corrections`, { json: { cost_aed: val('cost_aed'), reason: val('reason') } });
      return 'Damage cost corrected; pending the manager approval.';
    }
    case 'post-close-damage': {
      const out = await uploadWithFile('POST', `/api/hires/${state.detail.hire.hire_id}/corrections/damage`, form, { description: 'description', cost_aed: 'cost_aed', photo: 'photo', reason: 'reason' });
      state.selected.damage = out.damage_id;
      return 'Post-close damage added; once approved it becomes owed.';
    }
    case 'waiver-request': {
      await api('POST', `/api/hires/${state.detail.hire.hire_id}/waiver-requests`, { json: { waived_amount: val('waived_amount'), reason: val('reason') } });
      return 'Waiver requested; the fee stands until the manager approves it.';
    }
    case 'waiver-approve': {
      const out = await api('POST', `/api/waivers/${val('waiver_id')}/approve`);
      return 'Waiver approved; applied ' + out.applied_amount + (out.self_approved ? ' (one and the same person)' : '');
    }
    case 'waiver-refuse': {
      await api('POST', `/api/waivers/${val('waiver_id')}/refuse`, { json: { reason: val('reason') } });
      return 'Waiver refused; the full late fee stands.';
    }
    case 'settle': {
      const out = await api('POST', `/api/hires/${state.detail.hire.hire_id}/settle`);
      return 'Deposit settled: refunded ' + out.deposit_refunded_amount + ', owed ' + out.owed_amount + ' (recorded, not moved).';
    }
    case 'close-hire': {
      const out = await api('POST', `/api/hires/${state.detail.hire.hire_id}/close`);
      return 'Hire closed; receipt issued; owed ' + out.owed_amount;
    }
    case 'close-lost': {
      const out = await api('POST', `/api/hires/${state.detail.hire.hire_id}/close-lost`, { json: { lost_date: val('lost_date'), reason: val('reason') } });
      return 'Hire closed as lost; tool retired; owed ' + out.owed_amount;
    }
    case 'owed-payment': {
      const out = await api('POST', `/api/hires/${state.detail.hire.hire_id}/owed-payments`, { json: { amount: val('amount'), note: val('note') || null } });
      return 'Owed payment recorded; owed remaining ' + out.owed_remaining;
    }
    case 'owed-writeoff': {
      const out = await api('POST', `/api/hires/${state.detail.hire.hire_id}/owed-write-off`, { json: { reason: val('reason') } });
      return 'Owed amount written off: ' + out.written_off_amount + '; owed remaining ' + out.owed_remaining;
    }
    case 'hire-correct': {
      const f = val('field');
      const body = { field: f, reason: val('reason') };
      if (['hand_out_date','due_date','return_date'].includes(f)) body.new_date = val('new_date');
      else if (['daily_price','deposit_taken_amount'].includes(f)) body.new_amount = val('new_amount');
      else body.new_text = val('new_text');
      const out = await api('POST', `/api/hires/${state.detail.hire.hire_id}/corrections`, { json: body });
      return 'Hire value corrected: ' + out.old_value + ' → ' + out.new_value + '; documents reissued.';
    }
    case 'report-monthly': {
      const body = { format: val('format') };
      if (val('month')) body.month = val('month');
      const out = await api('POST', '/api/reports/monthly', { json: body });
      state.documents.unshift({ ...out, doc_type: 'monthly ' + body.format });
      return 'Monthly report made: ' + out.file_name;
    }
    case 'export-data': {
      const body = { format: val('format') };
      const out = await api('POST', '/api/exports/data', { json: body });
      state.documents.unshift({ ...out, doc_type: 'export ' + body.format });
      return 'Export made: ' + out.file_name;
    }
    case 'chat-ask': {
      state.results.chat = await api('POST', '/api/chat/ask', { json: { question: val('question') } });
      persistView();
      return '';
    }
    case 'staff-add': {
      await api('POST', '/api/staff', { json: { name: val('name'), email: val('email'), role: val('role'), password: val('password') } });
      return 'Staff member added.';
    }
    case 'staff-role': {
      await api('PATCH', `/api/staff/${val('user_id')}/role`, { json: { role: val('role') } });
      return 'Role changed; it applies on the next request.';
    }
    case 'staff-close': {
      await api('POST', `/api/staff/${val('user_id')}/close`, { json: { reason: val('reason') } });
      return 'Account closed; its records stay with its name.';
    }
    case 'staff-reset': {
      const out = await api('POST', `/api/staff/${val('user_id')}/password-reset`);
      return out.message || 'Reset link sent.';
    }
    case 'change-password': {
      const out = await api('POST', '/api/auth/change-password', { json: { current_password: val('current_password'), new_password: val('new_password') } });
      return 'Password changed; other sessions ended: ' + out.sessions_ended;
    }
    default:
      return null;
  }
}

function actionPath(action, form) {
  const v = name => (form.elements[name] ? String(form.elements[name].value || '').trim() : '');
  switch (action) {
    case 'customer-change': return `/api/customers/${v('customer_id')}`;
    case 'customer-close': return `/api/customers/${v('customer_id')}/close`;
    default: return '';
  }
}

async function handleSubmit(event) {
  const form = event.target;
  if (!form || !form.dataset || !form.dataset.action) return;
  event.preventDefault();
  const action = form.dataset.action;
  const button = form.querySelector('button[type="submit"]');
  if (button) button.disabled = true;
  try {
    const message = await handleAction(action, form);
    await refreshAll();
    persistView();
    if (state.tab === 'chat' || state.tab === 'reports') renderCurrentTab();
    if (message) {
      const box = $('#app-notice');
      box.className = 'notice ok';
      box.textContent = message;
    }
  } catch (error) {
    showFormError(form, error);
  } finally {
    if (button) button.disabled = false;
  }
}

async function openBlob(path) {
  const response = await fetch(path, { headers: { Authorization: 'Bearer ' + state.token } });
  if (!response.ok) {
    let message = 'Could not open the file';
    try { const data = await response.json(); message = data.detail || message; } catch (e) {}
    throw new Error(message);
  }
  const type = (response.headers.get('content-type') || '').toLowerCase();
  let blob;
  if (type.includes('application/json')) {
    const meta = await response.json();
    const binary = atob(meta.file_base64 || meta.file || '');
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
    blob = new Blob([bytes], { type: meta.content_type || 'application/octet-stream' });
  } else {
    blob = await response.blob();
  }
  const url = URL.createObjectURL(blob);
  window.open(url, '_blank', 'noopener');
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

async function handleClick(event) {
  const target = event.target.closest('button');
  if (!target) return;
  if (target.dataset.tab) {
    state.tab = target.dataset.tab;
    persistView();
    renderCurrentTab();
    return;
  }
  const action = target.dataset.action;
  if (!action) return;
  try {
    if (action === 'open-file') {
      await openBlob('/api/files/' + encodeURIComponent(target.dataset.fileId));
    } else if (action === 'open-agreement') {
      await openBlob('/api/hires/' + encodeURIComponent(target.dataset.hireId) + '/agreement');
    } else if (action === 'open-receipt') {
      await openBlob('/api/hires/' + encodeURIComponent(target.dataset.hireId) + '/receipt');
    } else if (action === 'open-document') {
      await openBlob('/api/documents/' + encodeURIComponent(target.dataset.documentId) + '/download');
    } else if (action === 'notify-hire') {
      const out = await api('POST', '/api/hires/' + encodeURIComponent(target.dataset.hireId) + '/notify');
      await refreshAll();
      $('#app-notice').className = 'notice ' + (out.sent ? 'ok' : 'warn');
      $('#app-notice').textContent = 'Notice state: ' + out.notification_state + (out.error ? ' — ' + out.error : '');
    } else if (action === 'audit-load') {
      state.data.audit = await api('GET', '/api/audit?limit=100');
      renderCurrentTab();
    } else if (action === 'audit-verify') {
      state.data.verify = await api('GET', '/api/audit/verify');
      renderCurrentTab();
    } else if (action === 'capture-file') {
      const form = target.closest('form');
      const fieldName = target.dataset.target;
      const input = form && form.querySelector(`input[type="file"][name="${fieldName}"]`);
      if (!input) { throw new Error('No photo field to attach to.'); }
      const canvas = document.createElement('canvas');
      canvas.width = 120; canvas.height = 80;
      const ctx = canvas.getContext('2d');
      ctx.fillStyle = '#165d9c'; ctx.fillRect(0, 0, 120, 80);
      ctx.fillStyle = '#ffffff'; ctx.font = '12px sans-serif'; ctx.fillText('HireDesk counter photo', 6, 42);
      await new Promise((resolve) => canvas.toBlob((blob) => {
        if (blob) {
          const file = new File([blob], (fieldName || 'photo') + '-counter.png', { type: 'image/png' });
          const transfer = new DataTransfer();
          transfer.items.add(file);
          input.files = transfer.files;
        }
        resolve();
      }, 'image/png'));
      setResult('ok', 'Counter photo attached.', form);
    }
  } catch (error) {
    $('#app-notice').className = 'notice error';
    $('#app-notice').textContent = error.message;
  }
}

async function handleChange(event) {
  const target = event.target;
  if (!target || !target.dataset || !target.dataset.picker) return;
  state.selected[target.dataset.picker] = target.value;
  persistView();
  if (target.dataset.picker === 'hire' && state.hireCache[target.value]) {
    const cached = state.hireCache[target.value];
    state.detail.hire = cached.hire;
    state.detail.damages = cached.damages;
    state.detail.waivers = cached.waivers;
    state.detail.corrections = cached.corrections;
    renderCurrentTab();
    return;
  }
  try {
    await refreshSelectedDetail();
    renderCurrentTab();
  } catch (error) {
    $('#app-notice').className = 'notice error';
    $('#app-notice').textContent = error.message;
  }
}

/* ------------------------------ Auth forms ------------------------------ */

function fieldValue(form, name) {
  const field = form.elements[name];
  return field ? String(field.value || '') : '';
}

function bindAuth() {
  $('#signin-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const form = event.target;
    try {
      const out = await api('POST', '/api/auth/sign-in', { auth: false, json: { email: fieldValue(form, 'email').trim(), password: fieldValue(form, 'password') } });
      state.token = out.access_token;
      state.me = { user_id: out.user_id, shop_id: out.shop_id, email: out.email, name: out.name, role: out.role };
      sessionStorage.setItem('hd_token', state.token);
      sessionStorage.setItem('hd_me', JSON.stringify(state.me));
      form.reset();
      setResult('ok', '', form);
      showWorkspace();
      await refreshAll();
    } catch (error) {
      showFormError(form, error);
    }
  });

  $('#open-shop-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const form = event.target;
    try {
      const payload = {
        shop_name: fieldValue(form, 'shop_name').trim(), manager_name: fieldValue(form, 'manager_name').trim(),
        manager_email: fieldValue(form, 'manager_email').trim(), manager_password: fieldValue(form, 'manager_password'),
        setup_code: fieldValue(form, 'setup_code').trim(),
      };
      await api('POST', '/api/shops/open', { auth: false, json: payload });
      const out = await api('POST', '/api/auth/sign-in', { auth: false, json: { email: payload.manager_email, password: payload.manager_password } });
      state.token = out.access_token;
      state.me = { user_id: out.user_id, shop_id: out.shop_id, email: out.email, name: out.name, role: out.role };
      sessionStorage.setItem('hd_token', state.token);
      sessionStorage.setItem('hd_me', JSON.stringify(state.me));
      form.reset();
      showWorkspace();
      await refreshAll();
    } catch (error) {
      showFormError(form, error);
    }
  });

  $('#claim-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const form = event.target;
    try {
      const out = await api('POST', '/api/platform/administrators/claim', { auth: false, json: {
        admin_email: fieldValue(form, 'admin_email').trim(), admin_name: fieldValue(form, 'admin_name').trim(),
        admin_password: fieldValue(form, 'admin_password'), setup_code: fieldValue(form, 'setup_code').trim(),
      } });
      setResult('ok', 'Platform administrator claimed: ' + out.email, form);
    } catch (error) { showFormError(form, error); }
  });

  $('#forgot-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const form = event.target;
    try {
      const out = await api('POST', '/api/auth/forgot-password', { auth: false, json: { email: fieldValue(form, 'email').trim() } });
      setResult('ok', out.message || 'If that account exists, a reset link has been sent.', form);
    } catch (error) { showFormError(form, error); }
  });

  $('#reset-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const form = event.target;
    try {
      await api('POST', '/api/auth/reset-password', { auth: false, json: { token: fieldValue(form, 'token').trim(), new_password: fieldValue(form, 'new_password') } });
      setResult('ok', 'Password reset. You can sign in now.', form);
      form.reset();
    } catch (error) { showFormError(form, error); }
  });

  $('#signout-btn').addEventListener('click', async () => {
    try { await api('POST', '/api/auth/sign-out'); } catch (error) {}
    clearSessionLocal();
  });
}

document.addEventListener('DOMContentLoaded', async () => {
  bindAuth();
  document.addEventListener('submit', handleSubmit);
  document.addEventListener('click', handleClick);
  document.addEventListener('change', handleChange);
  const params = new URLSearchParams(window.location.search);
  const resetToken = params.get('reset_token');
  if (resetToken) {
    const input = $('#reset-token');
    if (input) input.value = resetToken;
  }
  if (state.token && state.me) {
    restoreView();
    showWorkspace();
    await refreshAll();
  } else {
    showAuthScreen();
  }
});
