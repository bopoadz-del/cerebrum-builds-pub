'use strict';

const $ = (sel, root) => (root || document).querySelector(sel);
const state = {
  token: sessionStorage.getItem('f101_token') || null,
  me: null,
  data: {},
  disputes: [],
  activeTab: 'machines',
  ui: {},
  lastChat: null,
  lastHistory: null,
  selectedLocations: null,
  selectedInvoiceView: null,
  selectedDue: null,
  selectedRateCurrent: null,
  selectedContract: null,
  busy: false,
};

function esc(value) {
  return String(value === null || value === undefined ? '' : value).replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));
}

function fmt(value) {
  if (value === null || value === undefined) return '—';
  if (Array.isArray(value)) return value.length ? esc(value.join(', ')) : '—';
  if (typeof value === 'object') return esc(JSON.stringify(value));
  return esc(value);
}

function badge(text, kind) {
  return `<span class="badge ${kind || ''}">${esc(text)}</span>`;
}

async function api(method, path, body, btn) {
  if (btn) btn.disabled = true;
  try {
    const headers = {};
    if (state.token) headers['Authorization'] = 'Bearer ' + state.token;
    if (body !== undefined && body !== null) headers['Content-Type'] = 'application/json';
    const res = await fetch(path, { method, headers, body: body !== undefined && body !== null ? JSON.stringify(body) : undefined });
    let data = null;
    try { data = await res.json(); } catch (e) { data = null; }
    if (!res.ok) {
      const msg = (data && (data.error || data.detail || data.reason)) || ('Request failed (HTTP ' + res.status + ')');
      const err = new Error(msg);
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  } finally {
    if (btn) btn.disabled = false;
  }
}

function setMsg(el, text, isError) {
  if (!el) return;
  el.textContent = text || '';
  el.className = 'msg ' + (isError ? 'error' : (text ? 'ok' : ''));
}

function el(tag, attrs, html) {
  const node = document.createElement(tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (k === 'class') node.className = v;
      else if (k === 'type') node.type = v;
      else if (v !== undefined && v !== null) node.setAttribute(k, v);
    }
  }
  if (html !== undefined) node.innerHTML = html;
  return node;
}

function labelFor(field) {
  return field.label || field.name.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
}

function buildField(field) {
  const wrap = el('label');
  wrap.appendChild(document.createTextNode(labelFor(field) + (field.hint ? ' — ' + field.hint : '')));
  let input;
  if (field.type === 'select') {
    input = document.createElement('select');
    const opts = typeof field.options === 'function' ? field.options() : (field.options || []);
    for (const opt of opts) {
      const option = document.createElement('option');
      option.value = opt.value === undefined ? opt : opt.value;
      option.textContent = opt.label === undefined ? opt : opt.label;
      if (String(option.value) === String(field.value === undefined ? '' : field.value)) option.selected = true;
      input.appendChild(option);
    }
  } else if (field.type === 'textarea') {
    input = document.createElement('textarea');
    input.value = field.value === undefined ? '' : field.value;
  } else {
    input = document.createElement('input');
    input.type = field.type || 'text';
    if (field.step) input.step = field.step;
    if (field.min !== undefined) input.min = field.min;
    if (field.max !== undefined) input.max = field.max;
    if (field.placeholder) input.placeholder = field.placeholder;
    if (field.value !== undefined && field.value !== null) input.value = field.value;
  }
  if (field.name) input.name = field.name;
  if (field.required) input.required = true;
  if (field.minLength) input.minLength = field.minLength;
  wrap.appendChild(input);
  return wrap;
}

function collectForm(form, fields) {
  const out = {};
  for (const field of fields) {
    const input = form.querySelector('[name="' + field.name + '"]');
    if (!input) continue;
    let value = input.value;
    if (field.omitEmpty && value === '') continue;
    if (field.type === 'number' && value !== '' && !field.asText) value = Number(value);
    out[field.name] = value;
  }
  return out;
}

function makeForm(parent, fields, submitLabel, onSubmit, className) {
  const form = el('form', { class: 'form ' + (className || '') });
  for (const field of fields) form.appendChild(buildField(field));
  const row = el('div', { class: 'row-actions' });
  const btn = el('button', { type: 'submit', class: 'btn' }, esc(submitLabel));
  const msg = el('div', { class: 'msg' });
  row.appendChild(btn);
  form.appendChild(row);
  form.appendChild(msg);
  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    setMsg(msg, '');
    const values = collectForm(form, fields);
    try {
      const result = await onSubmit(values, btn, msg);
      if (result && result.__message) setMsg(msg, result.__message, false);
    } catch (err) {
      setMsg(msg, err.message || 'Refused', true);
    }
  });
  parent.appendChild(form);
  return form;
}


function machineRef(id) {
  const m = (state.data.machines && state.data.machines.machines || []).find(x => String(x.id) === String(id));
  return m ? m.fleet_ref : 'machine #' + id;
}
function machineOptions(onlyAvailable) {
  const list = (state.data.machines && state.data.machines.machines) || [];
  return list.filter(m => !onlyAvailable || (m.status === 'available')).map(m => ({ value: m.id, label: m.fleet_ref + ' — ' + m.machine_class + ' (' + m.status + ')' }));
}
function renterOptions() {
  const list = (state.data.renters && state.data.renters.renters) || [];
  return list.map(r => ({ value: r.id, label: (r.company_name || r.name || r.email) + ' — ' + r.name + ' (' + r.email + ')' }));
}
function scheduleOptions() {
  const list = (state.data.schedules && state.data.schedules.schedules) || [];
  return list.map(s => ({ value: s.id, label: machineRef(s.machine_id) + ' — ' + (s.machine_class || '') + ' (' + (s.interval_hours ? s.interval_hours + 'h' : '') + (s.interval_days ? ' ' + s.interval_days + 'd' : '') + ')' }));
}
function bookingOptions(filterStatuses) {
  const list = (state.data.bookings && state.data.bookings.bookings) || [];
  return list.filter(b => !filterStatuses || filterStatuses.includes(b.status)).map(b => ({ value: b.id, label: 'Booking #' + b.id + ' — ' + machineRef(b.machine_id) + ' — ' + b.status + ' — ' + b.site_name }));
}
function contractOptions() {
  const list = (state.data.contracts && state.data.contracts.contracts) || [];
  return list.map(c => ({ value: c.id, label: c.contract_number + ' — ' + c.status + ' — ' + machineRef(c.machine_id) + ' — ' + c.renter_name }));
}
function invoiceOptions() {
  const list = (state.data.invoices && state.data.invoices.invoices) || [];
  return list.map(i => ({ value: i.id, label: i.invoice_number + ' — ' + i.status + ' — balance ' + i.balance + ' AUD' }));
}
const METHODS = [
  { value: 'cash', label: 'Cash' }, { value: 'bank_transfer', label: 'Bank transfer' },
  { value: 'cheque', label: 'Cheque' }, { value: 'card_recorded', label: 'Card (recorded only)' },
  { value: 'other', label: 'Other' },
];
const PAY_NOTE = 'Payment is only recorded by Fleet101; no money is moved by this product.';

function note(text) { return `<div class="note">${esc(text)}</div>`; }

function panelCard(title, innerHtml) {
  const card = el('section', { class: 'card' });
  if (title) card.appendChild(el('h2', null, esc(title)));
  if (innerHtml) card.appendChild(el('div', null, innerHtml));
  return card;
}

/* ------------------------------------------------------------------ loading */

async function loadAll() {
  const safe = async (path) => { try { return await api('GET', path); } catch (e) { return null; } };
  const [me, machines, renters, rates, schedules, due, bookings, contracts, invoices, notices] = await Promise.all([
    safe('/auth/me'), safe('/machines'), safe('/renters'), safe('/rates'), safe('/maintenance-schedules'),
    safe('/maintenance/due'), safe('/bookings'), safe('/contracts'), safe('/invoices'), safe('/notifications'),
  ]);
  if (!me) { await doSignOutLocal(); return; }
  state.me = me;
  state.data = { machines, renters, rates, schedules, due, bookings, contracts, invoices, notices };
  const disputes = [];
  const bookingList = (bookings && bookings.bookings) || [];
  const histories = await Promise.all(bookingList.map(b => safe('/bookings/' + b.id + '/history')));
  bookingList.forEach((b, idx) => {
    const h = histories[idx];
    if (!h || !h.history) return;
    for (const entry of h.history) {
      if (entry.kind === 'dispute') {
        disputes.push({
          id: entry.id, booking_id: b.id, status: entry.status, reason: entry.reason,
          decision: entry.decision, decision_reason: entry.decision_reason,
          raised_at: entry.changed_at, credit_note_id: entry.credit_note_id,
          fleet_ref: machineRef(b.machine_id), same_person_decided: entry.same_person_decided,
        });
      }
    }
  });
  state.disputes = disputes;
  $('#who').textContent = (me.name || me.email) + ' — ' + me.role + ' — ' + me.email;
}

/* ------------------------------------------------------------------ auth */

async function refreshSetup() {
  try {
    const setup = await api('GET', '/auth/setup');
    const notice = $('#setup-notice');
    const text = $('#setup-text');
    if (!setup.admin_configured) {
      notice.classList.remove('hidden');
      text.textContent = 'No administrator is configured: FLEET101_FIRST_ADMIN_EMAIL is not set, so the product runs with no owner and registration is closed. Set that deploy setting to the owner\'s email and restart to enable first-owner registration.';
      $('#register-box').classList.add('hidden');
    } else if (setup.registration_open) {
      notice.classList.remove('hidden');
      text.textContent = 'First administrator setup is open only to the email named by FLEET101_FIRST_ADMIN_EMAIL: ' +
        'register that email below, then sign in.';
      $('#register-box').classList.remove('hidden');
    } else {
      notice.classList.add('hidden');
      $('#register-box').classList.add('hidden');
    }
  } catch (e) { /* leave hidden */ }
}

async function doSignIn(token) {
  state.token = token;
  sessionStorage.setItem('f101_token', token);
  $('#auth-screen').classList.add('hidden');
  $('#app-screen').classList.remove('hidden');
  $('#signout-btn').classList.remove('hidden');
  await loadAll();
  renderTabs();
  await renderActive();
}

async function doSignOutLocal() {
  state.token = null;
  state.me = null;
  state.data = {};
  state.disputes = [];
  state.lastChat = null;
  state.lastHistory = null;
  state.selectedLocations = null;
  state.selectedInvoiceView = null;
  state.selectedDue = null;
  state.selectedRateCurrent = null;
  state.selectedContract = null;
  sessionStorage.removeItem('f101_token');
  $('#who').textContent = '';
  $('#signout-btn').classList.add('hidden');
  $('#app-screen').classList.add('hidden');
  $('#panels').innerHTML = '';
  $('#tabs').innerHTML = '';
  $('#auth-screen').classList.remove('hidden');
  refreshSetup();
}

function wireAuth() {
  $('#login-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const form = ev.target;
    const msg = $('.msg[data-for="login"]', form);
    setMsg(msg, '');
    const btn = form.querySelector('button[type=submit]');
    btn.disabled = true;
    try {
      const out = await api('POST', '/auth/login', { email: form.email.value, password: form.password.value }, btn);
      form.password.value = '';
      await doSignIn(out.access_token);
    } catch (err) { setMsg(msg, err.message, true); }
    finally { btn.disabled = false; }
  });
  $('#register-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const form = ev.target;
    const msg = $('.msg[data-for="register"]', form);
    setMsg(msg, '');
    const btn = form.querySelector('button[type=submit]');
    btn.disabled = true;
    try {
      const out = await api('POST', '/auth/register', { email: form.email.value, name: form.name.value, password: form.password.value }, btn);
      setMsg(msg, 'Owner created: ' + out.email + ' (' + out.customer_id + '). Sign in now.', false);
      form.password.value = '';
      refreshSetup();
    } catch (err) { setMsg(msg, err.message, true); }
    finally { btn.disabled = false; }
  });
  $('#start-reset-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const form = ev.target;
    const msg = $('.msg[data-for="start-reset"]', form);
    setMsg(msg, '');
    const btn = form.querySelector('button[type=submit]');
    btn.disabled = true;
    try {
      const out = await api('POST', '/auth/start-reset', { email: form.email.value }, btn);
      setMsg(msg, out.message || 'If that email has an account, a reset link has been sent.', false);
    } catch (err) { setMsg(msg, err.message, true); }
    finally { btn.disabled = false; }
  });
  $('#finish-reset-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const form = ev.target;
    const msg = $('.msg[data-for="finish-reset"]', form);
    setMsg(msg, '');
    const btn = form.querySelector('button[type=submit]');
    btn.disabled = true;
    try {
      await api('POST', '/auth/finish-reset', { token: form.token.value, new_password: form.new_password.value }, btn);
      setMsg(msg, 'Password changed. Sign in with the new password.', false);
      form.token.value = ''; form.new_password.value = '';
    } catch (err) { setMsg(msg, err.message, true); }
    finally { btn.disabled = false; }
  });
  $('#signout-btn').addEventListener('click', doSignOutLocal);
}

/* ------------------------------------------------------------------ tabs */

function tabsForRole() {
  if (!state.me) return [];
  if (state.me.role === 'owner') {
    return [['machines', 'Machines'], ['locations', 'Locations'], ['maintenance', 'Maintenance'], ['rates', 'Rates'],
      ['bookings', 'Bookings'], ['disputes', 'Disputes'], ['contracts', 'Contracts'], ['invoices', 'Invoices'],
      ['payments', 'Payments'], ['notifications', 'Notifications'], ['chat', 'Chat'], ['history', 'History'], ['profile', 'Profile & renters']];
  }
  return [['machines', 'Machines'], ['locations', 'Locations'], ['bookings', 'Bookings'], ['disputes', 'Disputes'],
    ['contracts', 'Contracts'], ['invoices', 'Invoices'], ['payments', 'Payments'], ['notifications', 'Notifications'],
    ['chat', 'Chat'], ['history', 'History'], ['profile', 'My details']];
}

function renderTabs() {
  const tabs = tabsForRole();
  if (!tabs.some(t => t[0] === state.activeTab)) state.activeTab = tabs.length ? tabs[0][0] : 'machines';
  const bar = $('#tabs');
  bar.innerHTML = '';
  for (const [key, label] of tabs) {
    const b = el('button', { type: 'button', class: 'tab-btn' + (key === state.activeTab ? ' active' : '') }, esc(label));
    b.addEventListener('click', async () => { state.activeTab = key; renderTabs(); await renderActive(); });
    bar.appendChild(b);
  }
}

async function renderActive() {
  const host = $('#panels');
  host.innerHTML = '';
  const panel = el('div', { class: 'panel' });
  host.appendChild(panel);
  const renderer = {
    machines: renderMachines, locations: renderLocations, maintenance: renderMaintenance, rates: renderRates,
    bookings: renderBookings, disputes: renderDisputes, contracts: renderContracts, invoices: renderInvoices,
    payments: renderPayments, notifications: renderNotifications, chat: renderChat, history: renderHistory, profile: renderProfile,
  }[state.activeTab];
  if (renderer) renderer(panel);
}

async function refreshAndRender() {
  await loadAll();
  renderTabs();
  await renderActive();
}

/* ------------------------------------------------------------------ machines */

function machineRecordCard(parent, m) {
  const isOwner = state.me.role === 'owner';
  const rec = el('div', { class: 'record' });
  rec.appendChild(el('div', { class: 'title' }, `${esc(m.fleet_ref)} — ${esc(m.machine_class)} — ${badge(m.status, m.status === 'available' ? 'ok' : '')}`));
  rec.appendChild(el('div', null, `Size ${fmt(m.size_tonnes)} t · hour meter ${fmt(m.hour_meter)} · home yard ${fmt(m.home_yard)} · id ${fmt(m.id)}`));
  const actions = el('div', { class: 'row-actions' });
  rec.appendChild(actions);

  if (isOwner && m.status !== 'retired') {
    const changeForm = makeForm(rec, [
      { name: 'fleet_ref', label: 'Fleet reference', value: m.fleet_ref },
      { name: 'machine_class', label: 'Class', type: 'select', options: ['excavator', 'road_sweeper', 'bobcat', 'forklift', 'plate_compactor', 'roller_compactor', 'power_generator'], value: m.machine_class },
      { name: 'size_tonnes', label: 'Size (tonnes)', type: 'number', step: '0.01', value: m.size_tonnes },
      { name: 'hour_meter', label: 'Hour meter', type: 'number', step: '0.001', value: m.hour_meter },
      { name: 'home_yard', label: 'Home yard', value: m.home_yard },
    ], 'Change machine', async (v, btn) => {
      await api('PATCH', '/machines/' + m.id, v, btn);
      await refreshAndRender();
    }, 'inline');
    if (m.status !== 'on_hire') {
      makeForm(rec, [{ name: 'reason', label: 'Retire reason', required: true }], 'Retire machine', async (v, btn) => {
        await api('POST', '/machines/' + m.id + '/retire', v, btn);
        await refreshAndRender();
      }, 'inline');
    }
    const removeRow = el('div', { class: 'row-actions' });
    const removeBtn = el('button', { type: 'button', class: 'btn danger' }, 'Remove machine');
    const removeMsg = el('div', { class: 'msg' });
    removeBtn.addEventListener('click', async () => {
      if (!confirm('Remove ' + m.fleet_ref + ' from the active register? Its history and audit entries stay.')) return;
      removeBtn.disabled = true;
      try { await api('DELETE', '/machines/' + m.id, null, removeBtn); await refreshAndRender(); }
      catch (err) { setMsg(removeMsg, err.message, true); }
      finally { removeBtn.disabled = false; }
    });
    removeRow.appendChild(removeBtn); removeRow.appendChild(removeMsg); rec.appendChild(removeRow);
  } else if (isOwner && m.status === 'retired') {
    rec.appendChild(el('p', { class: 'hint' }, 'A retired machine takes no new work; use a recorded correction below if a value is wrong.'));
  }

  if (isOwner) {
    makeForm(rec, [
      { name: 'field_name', label: 'Correct field', type: 'select', options: ['fleet_ref', 'machine_class', 'size_tonnes', 'hour_meter', 'home_yard'] },
      { name: 'new_value', label: 'New value', required: true },
      { name: 'reason', label: 'Reason', required: true },
    ], 'Correct (recorded)', async (v, btn) => {
      await api('POST', '/machines/' + m.id + '/corrections', v, btn);
      await refreshAndRender();
    }, 'inline');
  }

  const histRow = el('div', { class: 'row-actions' });
  const histBtn = el('button', { type: 'button', class: 'btn secondary' }, 'Show history');
  const histMsg = el('div', { class: 'msg' });
  const histBox = el('pre', { class: 'answer hidden' });
  histBtn.addEventListener('click', async () => {
    histBtn.disabled = true; setMsg(histMsg, '');
    try {
      const out = await api('GET', '/machines/' + m.id + '/history');
      histBox.textContent = JSON.stringify(out.history, null, 2);
      histBox.classList.remove('hidden');
    } catch (err) { setMsg(histMsg, err.message, true); }
    finally { histBtn.disabled = false; }
  });
  histRow.appendChild(histBtn); histRow.appendChild(histMsg); rec.appendChild(histRow); rec.appendChild(histBox);
  parent.appendChild(rec);
}

function renderMachines(panel) {
  const isOwner = state.me.role === 'owner';
  if (isOwner) {
    const card = panelCard('Add a machine');
    makeForm(card, [
      { name: 'fleet_ref', label: 'Fleet reference', required: true, placeholder: 'EX-05-001' },
      { name: 'machine_class', label: 'Machine class', type: 'select', options: ['excavator', 'road_sweeper', 'bobcat', 'forklift', 'plate_compactor', 'roller_compactor', 'power_generator'] },
      { name: 'size_tonnes', label: 'Size (tonnes)', type: 'number', step: '0.01', required: true, hint: 'excavator sizes are 3, 5, 8 or 10' },
      { name: 'hour_meter', label: 'Hour meter', type: 'number', step: '0.001', required: true },
      { name: 'home_yard', label: 'Home yard', required: true },
    ], 'Create machine', async (v, btn) => {
      await api('POST', '/machines', v, btn);
      await refreshAndRender();
    });
    panel.appendChild(card);
  }
  const listCard = panelCard(isOwner ? 'Fleet register' : 'Machines on your contracts');
  const machines = (state.data.machines && state.data.machines.machines) || [];
  if (!machines.length) listCard.appendChild(el('p', { class: 'hint' }, 'No machines yet.'));
  for (const m of machines) machineRecordCard(listCard, m);
  panel.appendChild(listCard);
}

/* ------------------------------------------------------------------ locations */

function renderLocationResults(panel) {
  const box = el('div');
  panel.appendChild(box);
  const sel = state.selectedLocations;
  if (!sel) return;
  const card = panelCard('Location for ' + (sel.machine ? sel.machine.fleet_ref : 'machine'));
  if (sel.current) {
    card.appendChild(el('p', null, `Now: ${esc(sel.current.location_type)} at ${esc(sel.current.site_name)} — set by ${esc(sel.current.set_by)} at ${esc(sel.current.recorded_at)}`));
  } else {
    card.appendChild(el('p', { class: 'hint' }, 'No location recorded yet.'));
  }
  if (sel.error) card.appendChild(el('p', { class: 'msg error' }, esc(sel.error)));
  const list = sel.locations || [];
  for (const loc of list) {
    const rec = el('div', { class: 'record' });
    rec.appendChild(el('div', { class: 'title' }, `${esc(loc.location_type)} at ${esc(loc.site_name)} — ${esc(loc.recorded_at)}`));
    rec.appendChild(el('div', null, `Set by ${esc(loc.set_by)} · note: ${fmt(loc.note)} · id ${loc.id}`));
    if (state.me.role === 'owner') {
      makeForm(rec, [
        { name: 'field_name', label: 'Correct field', type: 'select', options: ['location_type', 'site_name', 'note'] },
        { name: 'new_value', label: 'New value', required: true },
        { name: 'reason', label: 'Reason', required: true },
      ], 'Correct location', async (v, btn) => {
        await api('POST', '/locations/' + loc.id + '/corrections', v, btn);
        await refreshAndRender();
        loadLocationSelection(sel.machine && sel.machine.id, panel);
      }, 'inline');
    }
    card.appendChild(rec);
  }
  box.appendChild(card);
}

async function loadLocationSelection(machineId, panel) {
  const machine = ((state.data.machines && state.data.machines.machines) || []).find(m => String(m.id) === String(machineId));
  if (!machine) return;
  const sel = { machine, locations: [], current: null, error: null };
  try {
    const locs = await api('GET', '/machines/' + machine.id + '/locations');
    sel.locations = locs.locations || [];
    try { sel.current = await api('GET', '/machines/' + machine.id + '/location'); } catch (e) { sel.current = null; }
  } catch (err) { sel.error = err.message; }
  state.selectedLocations = sel;
  await renderActive();
}

function renderLocations(panel) {
  const machines = (state.data.machines && state.data.machines.machines) || [];
  if (state.me.role === 'owner') {
    const card = panelCard('Record a machine location');
    makeForm(card, [
      { name: 'machine_id', label: 'Machine (pick by fleet reference)', type: 'select', options: machineOptions() },
      { name: 'location_type', label: 'Location type', type: 'select', options: ['yard', 'site', 'workshop'], hint: 'a workshop move puts the machine in maintenance' },
      { name: 'site_name', label: 'Site / yard / workshop name', required: true },
      { name: 'note', label: 'Note', omitEmpty: true },
    ], 'Record location', async (v, btn) => {
      await api('POST', '/machines/' + v.machine_id + '/locations', { location_type: v.location_type, site_name: v.site_name, note: v.note }, btn);
      await refreshAndRender();
    });
    panel.appendChild(card);
  }
  const viewCard = panelCard('Where is a machine?');
  if (!machines.length) { viewCard.appendChild(el('p', { class: 'hint' }, 'No machines visible.')); panel.appendChild(viewCard); return; }
  makeForm(viewCard, [
    { name: 'machine_id', label: 'Machine', type: 'select', options: machineOptions() },
  ], 'Show location and history', async (v) => { await loadLocationSelection(v.machine_id, panel); });
  panel.appendChild(viewCard);
  renderLocationResults(panel);
}

/* ------------------------------------------------------------------ maintenance */

function dueText(s) {
  if (!s || !s.status) return '';
  const parts = [`status ${s.status}`];
  if (s.next_due_date) parts.push('next due date ' + s.next_due_date);
  if (s.next_due_hour_meter !== null && s.next_due_hour_meter !== undefined) parts.push('next due at ' + s.next_due_hour_meter + ' h');
  if (s.remaining_days !== null && s.remaining_days !== undefined) parts.push('remaining days ' + s.remaining_days);
  if (s.remaining_hours !== null && s.remaining_hours !== undefined) parts.push('remaining hours ' + s.remaining_hours);
  return parts.join(' · ');
}

function renderMaintenance(panel) {
  const card = panelCard('Set a maintenance schedule');
  makeForm(card, [
    { name: 'machine_id', label: 'Machine', type: 'select', options: machineOptions() },
    { name: 'machine_class', label: 'Machine class (optional, must match the machine)', type: 'select', options: [{ value: '', label: '— same as the machine —' }, 'excavator', 'road_sweeper', 'bobcat', 'forklift', 'plate_compactor', 'roller_compactor', 'power_generator'], omitEmpty: true },
    { name: 'interval_hours', label: 'Service every (engine hours)', type: 'number', step: '0.01', omitEmpty: true },
    { name: 'interval_days', label: 'Service every (days)', type: 'number', step: '1', omitEmpty: true },
    { name: 'last_service_date', label: 'Last service date', type: 'date', required: true },
    { name: 'last_service_hour_meter', label: 'Last service hour meter', type: 'number', step: '0.001', required: true },
  ], 'Create schedule', async (v, btn) => {
    await api('POST', '/maintenance-schedules', v, btn);
    await refreshAndRender();
  });
  panel.appendChild(card);

  const svcCard = panelCard('Record a service as done');
  svcCard.appendChild(el('p', { class: 'hint' }, 'A service needs its date and meter reading; it restarts the schedule.'));
  makeForm(svcCard, [
    { name: 'machine_id', label: 'Machine', type: 'select', options: machineOptions() },
    { name: 'schedule_id', label: 'Schedule', type: 'select', options: scheduleOptions() },
    { name: 'service_date', label: 'Service date', type: 'date', required: true },
    { name: 'meter_reading', label: 'Meter reading', type: 'number', step: '0.001', required: true },
    { name: 'note', label: 'Note', omitEmpty: true },
  ], 'Record service', async (v, btn) => {
    await api('POST', '/maintenance-services', v, btn);
    await refreshAndRender();
  });
  panel.appendChild(svcCard);

  const listCard = panelCard('Schedules');
  const schedules = (state.data.schedules && state.data.schedules.schedules) || [];
  if (!schedules.length) listCard.appendChild(el('p', { class: 'hint' }, 'No active maintenance schedules.'));
  for (const s of schedules) {
    const rec = el('div', { class: 'record' });
    rec.appendChild(el('div', { class: 'title' }, `${esc(machineRef(s.machine_id))} — ${esc(s.machine_class || '')} — ${badge(s.status || 'ok', s.status === 'overdue' ? 'failed' : (s.status === 'due' ? 'warn' : 'ok'))}`));
    rec.appendChild(el('div', null, `Interval: ${fmt(s.interval_hours)} h / ${fmt(s.interval_days)} days · last service ${esc(s.last_service_date)} at ${fmt(s.last_service_hour_meter)} h`));
    rec.appendChild(el('div', null, esc(dueText(s))));
    makeForm(rec, [
      { name: 'interval_hours', label: 'Interval hours', type: 'number', step: '0.01', omitEmpty: true },
      { name: 'interval_days', label: 'Interval days', type: 'number', step: '1', omitEmpty: true },
      { name: 'last_service_date', label: 'Last service date', type: 'date', omitEmpty: true },
      { name: 'last_service_hour_meter', label: 'Last service meter', type: 'number', step: '0.001', omitEmpty: true },
    ], 'Change schedule', async (v, btn) => {
      await api('PATCH', '/maintenance-schedules/' + s.id, v, btn);
      await refreshAndRender();
    }, 'inline');
    const endRow = el('div', { class: 'row-actions' });
    const endBtn = el('button', { type: 'button', class: 'btn danger' }, 'End schedule');
    const endMsg = el('div', { class: 'msg' });
    endBtn.addEventListener('click', async () => {
      endBtn.disabled = true;
      try { await api('DELETE', '/maintenance-schedules/' + s.id, null, endBtn); await refreshAndRender(); }
      catch (err) { setMsg(endMsg, err.message, true); }
      finally { endBtn.disabled = false; }
    });
    endRow.appendChild(endBtn); endRow.appendChild(endMsg); rec.appendChild(endRow);
    for (const svc of (s.services || [])) {
      const svcRec = el('div', { class: 'record' });
      svcRec.appendChild(el('div', { class: 'title' }, `Service ${esc(svc.service_date)} — meter ${fmt(svc.meter_reading)} h`));
      svcRec.appendChild(el('div', null, `Note: ${fmt(svc.note)} · id ${svc.id}`));
      makeForm(svcRec, [
        { name: 'field_name', label: 'Correct field', type: 'select', options: ['service_date', 'meter_reading', 'note'] },
        { name: 'new_value', label: 'New value', required: true },
        { name: 'reason', label: 'Reason', required: true },
      ], 'Correct service', async (v, btn) => {
        await api('POST', '/maintenance-services/' + svc.id + '/corrections', v, btn);
        await refreshAndRender();
      }, 'inline');
      rec.appendChild(svcRec);
    }
    listCard.appendChild(rec);
  }
  panel.appendChild(listCard);

  const dueCard = panelCard('Due and overdue services');
  makeForm(dueCard, [{ name: 'as_of_date', label: 'As of date (optional — defaults to today where the users are)', type: 'date', omitEmpty: true }],
    'Show due', async (v, btn) => {
      const q = v.as_of_date ? ('?as_of_date=' + encodeURIComponent(v.as_of_date)) : '';
      state.selectedDue = await api('GET', '/maintenance/due' + q, null, btn);
      await renderActive();
    }, 'inline');
  const dueView = state.selectedDue || state.data.due || { items: [], count: 0 };
  if (!dueView.items || !dueView.items.length) dueCard.appendChild(el('p', { class: 'hint' }, 'Nothing is due or overdue.'));
  for (const item of (dueView.items || [])) {
    dueCard.appendChild(el('div', { class: 'record' }, `<div class="title">${esc(item.fleet_ref)} — ${badge(item.status, item.status === 'overdue' ? 'failed' : 'warn')}</div><div>${esc(dueText(item))}</div>`));
  }
  panel.appendChild(dueCard);
}

/* ------------------------------------------------------------------ rates */

function renderRates(panel) {
  const entry = panelCard('Enter a rental rate (AUD)');
  makeForm(entry, [
    { name: 'machine_class', label: 'Machine class', type: 'select', options: ['excavator', 'road_sweeper', 'bobcat', 'forklift', 'plate_compactor', 'roller_compactor', 'power_generator'] },
    { name: 'hourly_rate', label: 'Hourly rate (AUD)', type: 'number', step: '0.01', required: true },
    { name: 'daily_rate', label: 'Daily rate (AUD)', type: 'number', step: '0.01', required: true },
    { name: 'weekly_rate', label: 'Weekly rate (AUD)', type: 'number', step: '0.01', required: true },
    { name: 'effective_from', label: 'Effective from', type: 'date', required: true },
  ], 'Enter rate', async (v, btn) => {
    await api('POST', '/rates', v, btn);
    await refreshAndRender();
  });
  panel.appendChild(entry);

  const lookup = panelCard('Rate in force');
  makeForm(lookup, [
    { name: 'machine_class', label: 'Machine class', type: 'select', options: ['excavator', 'road_sweeper', 'bobcat', 'forklift', 'plate_compactor', 'roller_compactor', 'power_generator'] },
    { name: 'as_of_date', label: 'As of date', type: 'date', required: true },
  ], 'Look up rate', async (v, btn) => {
    const q = '?machine_class=' + encodeURIComponent(v.machine_class) + '&as_of_date=' + encodeURIComponent(v.as_of_date);
    state.selectedRateCurrent = await api('GET', '/rates/current' + q, null, btn);
    await renderActive();
  }, 'inline');
  if (state.selectedRateCurrent) {
    const r = state.selectedRateCurrent;
    if (r.missing) {
      lookup.appendChild(el('p', { class: 'hint' }, esc(r.message || 'No rate is in force for that class on that date. Enter a rate in the catalogue.')));
    } else {
      lookup.appendChild(el('p', null, `In force: ${esc(r.machine_class)} from ${esc(r.effective_from)} — hourly ${fmt(r.hourly_rate)}, daily ${fmt(r.daily_rate)}, weekly ${fmt(r.weekly_rate)} AUD`));
    }
  }
  panel.appendChild(lookup);

  const list = panelCard('Rate catalogue');
  const rates = (state.data.rates && state.data.rates.rates) || [];
  if (!rates.length) list.appendChild(el('p', { class: 'hint' }, 'No rates entered yet. Until a rate is entered a hire of that class cannot be priced.'));
  for (const r of rates) {
    const rec = el('div', { class: 'record' });
    rec.appendChild(el('div', { class: 'title' }, `${esc(r.machine_class)} — from ${esc(r.effective_from)} — ${r.superseded_by ? badge('superseded by #' + r.superseded_by, 'warn') : badge('active', 'ok')}`));
    rec.appendChild(el('div', null, `hourly ${fmt(r.hourly_rate)} · daily ${fmt(r.daily_rate)} · weekly ${fmt(r.weekly_rate)} AUD · id ${r.id}${r.reason ? ' · ' + esc(r.reason) : ''}`));
    if (!r.superseded_by) {
      makeForm(rec, [
        { name: 'hourly_rate', label: 'Hourly rate', type: 'number', step: '0.01', required: true, value: r.hourly_rate },
        { name: 'daily_rate', label: 'Daily rate', type: 'number', step: '0.01', required: true, value: r.daily_rate },
        { name: 'weekly_rate', label: 'Weekly rate', type: 'number', step: '0.01', required: true, value: r.weekly_rate },
        { name: 'reason', label: 'Reason for superseding', required: true },
      ], 'Supersede rate', async (v, btn) => {
        await api('POST', '/rates/' + r.id + '/supersede', v, btn);
        await refreshAndRender();
      }, 'inline');
    }
    list.appendChild(rec);
  }
  panel.appendChild(list);
}

/* ------------------------------------------------------------------ bookings */

function disputeRecordsForBooking(bookingId) {
  return state.disputes.filter(d => String(d.booking_id) === String(bookingId));
}

function bookingRecordCard(parent, b) {
  const isOwner = state.me.role === 'owner';
  const rec = el('div', { class: 'record' });
  rec.appendChild(el('div', { class: 'title' },
    `Booking #${b.id} — ${esc(machineRef(b.machine_id))} — ${badge(b.status, b.status === 'on_hire' ? 'warn' : (b.status === 'returned' || b.status === 'closed' ? 'ok' : ''))} ${b.overdue ? badge('overdue', 'failed') : ''}`));
  rec.appendChild(el('div', null,
    `Site: ${esc(b.site_name)} · expected return: ${esc(b.expected_return_at)} · checked out: ${fmt(b.checked_out_at)} at ${fmt(b.checkout_hour_meter)} h · checked in: ${fmt(b.checked_in_at)} at ${fmt(b.checkin_hour_meter)} h · rental hours: ${fmt(b.rental_hours)}${b.damage_note ? ' · damage: ' + esc(b.damage_note) : ''}`));

  if (isOwner) {
    if (b.status === 'scheduled') {
      makeForm(rec, [
        { name: 'checked_out_at', label: 'Departure time (ISO with offset)', placeholder: '2024-01-25T07:30:00+11:00', required: true },
        { name: 'checkout_hour_meter', label: 'Handover hour meter', type: 'number', step: '0.001', required: true },
      ], 'Depart', async (v, btn) => {
        await api('POST', '/bookings/' + b.id + '/depart', v, btn);
        await refreshAndRender();
      }, 'inline');
      makeForm(rec, [{ name: 'reason', label: 'Cancel reason (before departure)', required: true }], 'Cancel booking', async (v, btn) => {
        await api('POST', '/bookings/' + b.id + '/cancel', v, btn);
        await refreshAndRender();
      }, 'inline');
    }
    if (b.status === 'on_hire') {
      makeForm(rec, [
        { name: 'checked_in_at', label: 'Return time (ISO with offset)', placeholder: '2024-02-01T16:30:00+11:00', required: true },
        { name: 'checkin_hour_meter', label: 'Closing hour meter', type: 'number', step: '0.001', required: true },
        { name: 'damage_note', label: 'Damage note', omitEmpty: true },
      ], 'Check in', async (v, btn) => {
        await api('POST', '/bookings/' + b.id + '/check-in', v, btn);
        await refreshAndRender();
      }, 'inline');
      if (b.overdue) {
        const overRow = el('div', { class: 'row-actions' });
        const overBtn = el('button', { type: 'button', class: 'btn secondary' }, 'Raise overdue notice');
        const overMsg = el('div', { class: 'msg' });
        overBtn.addEventListener('click', async () => {
          overBtn.disabled = true; setMsg(overMsg, '');
          try {
            const out = await api('POST', '/bookings/' + b.id + '/overdue-notice', null, overBtn);
            setMsg(overMsg, 'Overdue notice recorded' + (out.overdue_notified_at ? ' at ' + out.overdue_notified_at : '') + (out.notification_sent ? '; notice queued' : '; already notified'), false);
            await loadAll();
          } catch (err) { setMsg(overMsg, err.message, true); }
          finally { overBtn.disabled = false; }
        });
        overRow.appendChild(overBtn); overRow.appendChild(overMsg); rec.appendChild(overRow);
      }
    }
    if (b.status === 'returned') {
      makeForm(rec, [{ name: 'reason', label: 'Close reason', required: true }], 'Close hire', async (v, btn) => {
        await api('POST', '/bookings/' + b.id + '/close', v, btn);
        await refreshAndRender();
      }, 'inline');
    }
    makeForm(rec, [
      { name: 'field_name', label: 'Correct field', type: 'select', options: ['checkout_hour_meter', 'checkin_hour_meter', 'checked_out_at', 'checked_in_at', 'site_name', 'damage_note', 'expected_return_at'] },
      { name: 'new_value', label: 'New value', required: true },
      { name: 'reason', label: 'Reason', required: true },
    ], 'Correct booking (any stage)', async (v, btn) => {
      const out = await api('POST', '/bookings/' + b.id + '/corrections', v, btn);
      const noteText = out.affected_invoice_ids && out.affected_invoice_ids.length ? ' Affected invoice ids: ' + out.affected_invoice_ids.join(', ') : '';
      await refreshAndRender();
      return { __message: 'Corrected. Rental hours now ' + fmt(out.rental_hours) + '.' + noteText };
    }, 'inline');
  }

  // Dispute controls: raise dispute (both roles on visible bookings)
  const currentDisputes = disputeRecordsForBooking(b.id);
  if (!currentDisputes.some(d => d.status === 'open')) {
    makeForm(rec, [{ name: 'reason', label: 'Raise a dispute (reason)', required: true }], 'Raise dispute', async (v, btn) => {
      await api('POST', '/bookings/' + b.id + '/disputes', v, btn);
      await refreshAndRender();
    }, 'inline');
  }
  for (const d of currentDisputes) {
    const drec = el('div', { class: 'record' });
    drec.appendChild(el('div', { class: 'title' }, `Dispute #${d.id} — ${badge(d.status, d.status === 'open' ? 'warn' : 'ok')}${d.decision ? ' — decided ' + esc(d.decision) : ''}${d.same_person_decided ? ' (same person raised and decided)' : ''}`));
    drec.appendChild(el('div', null, `Reason: ${esc(d.reason)}${d.decision_reason ? ' · Decision reason: ' + esc(d.decision_reason) : ''}${d.credit_note_id ? ' · credit note id ' + d.credit_note_id : ''}`));
    if (isOwner && d.status === 'open') {
      makeForm(drec, [
        { name: 'decision', label: 'Decision', type: 'select', options: [{ value: 'for_renter', label: 'For the renter' }, { value: 'for_owner', label: 'For the owner' }] },
        { name: 'reason', label: 'Decision reason', required: true },
        { name: 'credit_amount', label: 'Credit amount (AUD, optional, for_renter only)', type: 'number', step: '0.01', omitEmpty: true },
      ], 'Decide dispute', async (v, btn) => {
        await api('POST', '/disputes/' + d.id + '/decide', v, btn);
        await refreshAndRender();
      }, 'inline');
    }
    rec.appendChild(drec);
  }
  parent.appendChild(rec);
}

function renderBookings(panel) {
  const isOwner = state.me.role === 'owner';
  if (isOwner) {
    const newCard = panelCard('Book a machine out (scheduled hold)');
    newCard.appendChild(el('p', { class: 'hint' }, 'One open booking per machine is intended. Free a machine by cancelling a scheduled hold before departure, or check it in when it comes back. A hire is overdue after its expected return plus FLEET101_OVERDUE_GRACE_HOURS (default 24 hours); the overdue notice is available once it is overdue.'));
    makeForm(newCard, [
      { name: 'machine_id', label: 'Machine (pick by fleet reference)', type: 'select', options: machineOptions(true) },
      { name: 'renter_id', label: 'Renter (pick by name)', type: 'select', options: renterOptions() },
      { name: 'site_name', label: 'Site name', required: true },
      { name: 'expected_return_at', label: 'Expected return (ISO with offset)', placeholder: '2024-02-01T16:00:00+11:00', required: true },
    ], 'Create booking', async (v, btn) => {
      await api('POST', '/bookings', v, btn);
      await refreshAndRender();
    });
    panel.appendChild(newCard);
  }
  const listCard = panelCard(isOwner ? 'All bookings' : 'My bookings');
  const bookings = (state.data.bookings && state.data.bookings.bookings) || [];
  if (!bookings.length) listCard.appendChild(el('p', { class: 'hint' }, 'No bookings yet.'));
  for (const b of bookings) bookingRecordCard(listCard, b);
  panel.appendChild(listCard);
}

function renderDisputes(panel) {
  const card = panelCard('Disputes on bookings');
  if (!state.disputes.length) card.appendChild(el('p', { class: 'hint' }, 'No disputes raised. Raise one from a booking in the Bookings panel.'));
  const isOwner = state.me.role === 'owner';
  for (const d of state.disputes) {
    const rec = el('div', { class: 'record' });
    rec.appendChild(el('div', { class: 'title' }, `Dispute #${d.id} on Booking #${d.booking_id} (${esc(d.fleet_ref)}) — ${badge(d.status, d.status === 'open' ? 'warn' : 'ok')}`));
    rec.appendChild(el('div', null, `Reason: ${esc(d.reason)}${d.decision ? ' · decision ' + esc(d.decision) + ' · ' + esc(d.decision_reason || '') : ''}${d.same_person_decided ? ' · one and the same person raised and decided' : ''}`));
    if (isOwner && d.status === 'open') {
      makeForm(rec, [
        { name: 'decision', label: 'Decision', type: 'select', options: [{ value: 'for_renter', label: 'For the renter' }, { value: 'for_owner', label: 'For the owner' }] },
        { name: 'reason', label: 'Decision reason', required: true },
        { name: 'credit_amount', label: 'Credit amount (AUD, optional)', type: 'number', step: '0.01', omitEmpty: true },
      ], 'Decide dispute', async (v, btn) => {
        await api('POST', '/disputes/' + d.id + '/decide', v, btn);
        await refreshAndRender();
      }, 'inline');
    }
    card.appendChild(rec);
  }
  panel.appendChild(card);
}

/* ------------------------------------------------------------------ contracts */

async function openContractDetail(contractId, holder) {
  try {
    const c = await api('GET', '/contracts/' + contractId);
    holder.innerHTML = '';
    holder.classList.remove('hidden');
    holder.appendChild(el('pre', { class: 'answer' }, esc(JSON.stringify(c, null, 2))));
  } catch (err) {
    holder.innerHTML = `<span class="msg error">${esc(err.message)}</span>`;
    holder.classList.remove('hidden');
  }
}

function contractRecordCard(parent, c) {
  const rec = el('div', { class: 'record' });
  const isOwner = state.me.role === 'owner';
  const mine = state.me.user_id === c.proposed_by;
  rec.appendChild(el('div', { class: 'title' }, `${esc(c.contract_number)} — ${badge(c.status, c.status === 'accepted' ? 'ok' : (c.status === 'proposed' ? 'warn' : ''))} — version ${c.version}`));
  rec.appendChild(el('div', null,
    `Machine ${esc(machineRef(c.machine_id))} · renter ${esc(c.renter_name)} · owner ${esc(c.owner_name)} · ${esc(c.rate_basis)} rates: hourly ${fmt(c.hourly_rate)}, daily ${fmt(c.daily_rate)}, weekly ${fmt(c.weekly_rate)} AUD · hire ${esc(c.hire_start)} to ${esc(c.hire_end)} · site ${esc(c.site_name)}`));
  rec.appendChild(el('div', null, `Terms: ${esc(c.terms)}${c.accepted_version ? ' · accepted version ' + c.accepted_version + ' at ' + esc(c.accepted_at) : ''}`));

  const detailRow = el('div', { class: 'row-actions' });
  const detailBtn = el('button', { type: 'button', class: 'btn secondary' }, 'Read full contract');
  const detailBox = el('div', { class: 'hidden' });
  detailBtn.addEventListener('click', () => openContractDetail(c.id, detailBox));
  detailRow.appendChild(detailBtn);
  const histBtn = el('button', { type: 'button', class: 'btn secondary' }, 'History');
  const histBox = el('pre', { class: 'answer hidden' });
  histBtn.addEventListener('click', async () => {
    histBtn.disabled = true;
    try {
      const h = await api('GET', '/contracts/' + c.id + '/history');
      histBox.textContent = JSON.stringify(h.history, null, 2);
      histBox.classList.remove('hidden');
    } catch (err) { histBox.textContent = err.message; histBox.classList.remove('hidden'); }
    finally { histBtn.disabled = false; }
  });
  detailRow.appendChild(histBtn);
  rec.appendChild(detailRow);
  rec.appendChild(detailBox);
  rec.appendChild(histBox);

  const isProposerRoleOwner = c.proposed_by === (state.me.role === 'owner' ? state.me.user_id : null) || (isOwner && c.proposed_by !== c.renter_id && state.me.role === 'owner' && c.proposed_by === state.me.user_id);
  // A side may change/withdraw only what it proposed: check proposed_by against the signed-in user, or for owner membership.
  const proposerIsOwner = isOwner && c.proposed_by === state.me.user_id;
  const proposerIsMe = c.proposed_by === state.me.user_id;
  const isCounterparty = (isOwner && !proposerIsOwner) || (!isOwner && !proposerIsMe);

  if (c.status === 'proposed') {
    if (proposerIsMe) {
      makeForm(rec, [
        { name: 'rate_basis', label: 'Rate basis', type: 'select', options: ['hourly', 'daily', 'weekly'], value: c.rate_basis },
        { name: 'hire_start', label: 'Hire start', type: 'date', value: c.hire_start },
        { name: 'hire_end', label: 'Hire end', type: 'date', value: c.hire_end },
        { name: 'site_name', label: 'Site', value: c.site_name },
        { name: 'terms', label: 'Terms', type: 'textarea', value: c.terms },
        { name: 'reason', label: 'Reason for changing terms', required: true },
      ], 'Change terms (new version)', async (v, btn) => {
        await api('PATCH', '/contracts/' + c.id, v, btn);
        await refreshAndRender();
      });
      makeForm(rec, [{ name: 'reason', label: 'Withdraw reason', required: true }], 'Withdraw contract', async (v, btn) => {
        await api('POST', '/contracts/' + c.id + '/withdraw', v, btn);
        await refreshAndRender();
      }, 'inline');
    }
    if (isCounterparty) {
      makeForm(rec, [{ name: 'seen_version', label: 'Version last seen', type: 'number', step: '1', required: true, value: c.version }], 'Accept', async (v, btn) => {
        await api('POST', '/contracts/' + c.id + '/accept', v, btn);
        await refreshAndRender();
      }, 'inline');
      makeForm(rec, [{ name: 'reason', label: 'Refuse reason', required: true }], 'Refuse', async (v, btn) => {
        await api('POST', '/contracts/' + c.id + '/refuse', v, btn);
        await refreshAndRender();
      }, 'inline');
      makeForm(rec, [
        { name: 'rate_basis', label: 'Counter rate basis', type: 'select', options: ['hourly', 'daily', 'weekly'], value: c.rate_basis },
        { name: 'hire_start', label: 'Counter hire start', type: 'date', value: c.hire_start },
        { name: 'hire_end', label: 'Counter hire end', type: 'date', value: c.hire_end },
        { name: 'site_name', label: 'Counter site', value: c.site_name },
        { name: 'terms', label: 'Counter terms', type: 'textarea', value: c.terms },
        { name: 'seen_version', label: 'Version last seen', type: 'number', step: '1', required: true, value: c.version },
      ], 'Counter offer', async (v, btn) => {
        await api('POST', '/contracts/' + c.id + '/counter', v, btn);
        await refreshAndRender();
      });
    }
  }
  if (isOwner && (c.status === 'proposed' || c.status === 'accepted')) {
    makeForm(rec, [{ name: 'reason', label: 'Close reason', required: true }], 'Close contract', async (v, btn) => {
      await api('POST', '/contracts/' + c.id + '/close', v, btn);
      await refreshAndRender();
    }, 'inline');
  }
  if (isOwner) {
    makeForm(rec, [
      { name: 'field_name', label: 'Correct field', type: 'select', options: ['rate_basis', 'hire_start', 'hire_end', 'site_name', 'terms'] },
      { name: 'new_value', label: 'New value', required: true },
      { name: 'reason', label: 'Reason', required: true },
    ], 'Correct contract', async (v, btn) => {
      const out = await api('POST', '/contracts/' + c.id + '/corrections', v, btn);
      await refreshAndRender();
      let msg = 'Corrected; version ' + out.version;
      if (out.acceptance_required) msg += '; a new renter acceptance is needed';
      if (out.affected_invoice_ids && out.affected_invoice_ids.length) msg += '; affected invoices: ' + out.affected_invoice_ids.join(', ');
      return { __message: msg };
    }, 'inline');
  }
  parent.appendChild(rec);
}

function renderContracts(panel) {
  const isOwner = state.me.role === 'owner';
  if (isOwner) {
    const propose = panelCard('Propose a rental contract');
    propose.appendChild(el('p', { class: 'hint' }, 'Rates are resolved from the catalogue for the machine class on the hire start date; they are never typed here.'));
    makeForm(propose, [
      { name: 'contract_number', label: 'Contract number', required: true },
      { name: 'renter_id', label: 'Renter', type: 'select', options: renterOptions() },
      { name: 'machine_id', label: 'Machine', type: 'select', options: machineOptions() },
      { name: 'rate_basis', label: 'Rate basis', type: 'select', options: ['hourly', 'daily', 'weekly'] },
      { name: 'hire_start', label: 'Hire start', type: 'date', required: true },
      { name: 'hire_end', label: 'Hire end', type: 'date', required: true },
      { name: 'site_name', label: 'Site name', required: true },
      { name: 'terms', label: 'Terms', type: 'textarea', required: true },
    ], 'Propose contract', async (v, btn) => {
      await api('POST', '/contracts', v, btn);
      await refreshAndRender();
    });
    panel.appendChild(propose);
  }
  const listCard = panelCard(isOwner ? 'Contracts' : 'My contracts');
  const contracts = (state.data.contracts && state.data.contracts.contracts) || [];
  if (!contracts.length) listCard.appendChild(el('p', { class: 'hint' }, 'No contracts yet.'));
  for (const c of contracts) contractRecordCard(listCard, c);
  panel.appendChild(listCard);
}

/* ------------------------------------------------------------------ invoices */

async function downloadPdf(invoiceId, btn, msgEl) {
  setMsg(msgEl, '');
  try {
    const out = await api('GET', '/invoices/' + invoiceId + '/pdf', null, btn);
    const data = Uint8Array.from(atob(out.content_base64), c => c.charCodeAt(0));
    const blob = new Blob([data], { type: out.mime_type || 'application/pdf' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = out.file_name || ('invoice-' + invoiceId + '.pdf');
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
    setMsg(msgEl, 'PDF ready: ' + out.file_name + ' (' + out.size + ' bytes)', false);
  } catch (err) { setMsg(msgEl, err.message, true); }
}

function invoiceRecordCard(parent, inv) {
  const isOwner = state.me.role === 'owner';
  const rec = el('div', { class: 'record' });
  rec.appendChild(el('div', { class: 'title' }, `${esc(inv.invoice_number)} — ${badge(inv.status, inv.status === 'paid' ? 'ok' : (inv.status === 'cancelled' ? 'failed' : 'warn'))} — total ${fmt(inv.total_amount)} AUD, balance ${fmt(inv.balance)} AUD`));
  rec.appendChild(el('div', null,
    `Booking #${inv.booking_id} · machine ${esc(machineRef(inv.machine_id))} · ${esc(inv.rate_basis)} · quantity ${fmt(inv.line_quantity)} × unit rate ${fmt(inv.line_unit_rate)} AUD · subtotal ${fmt(inv.hire_subtotal)} · GST ${fmt(inv.gst_amount)} · total ${fmt(inv.total_amount)} · paid ${fmt(inv.amount_paid)} · issued ${esc(inv.issued_at)}`));
  rec.appendChild(el('div', { class: 'note' }, PAY_NOTE));

  const actions = el('div', { class: 'row-actions' });
  const pdfBtn = el('button', { type: 'button', class: 'btn secondary' }, 'Download PDF');
  const pdfMsg = el('div', { class: 'msg' });
  pdfBtn.addEventListener('click', () => downloadPdf(inv.id, pdfBtn, pdfMsg));
  actions.appendChild(pdfBtn); actions.appendChild(pdfMsg);
  rec.appendChild(actions);

  const viewRow = el('div', { class: 'row-actions' });
  const balBtn = el('button', { type: 'button', class: 'btn secondary' }, 'Show balance');
  const balMsg = el('div', { class: 'msg' });
  const balBox = el('pre', { class: 'answer hidden' });
  balBtn.addEventListener('click', async () => {
    balBtn.disabled = true; setMsg(balMsg, '');
    try { balBox.textContent = JSON.stringify(await api('GET', '/invoices/' + inv.id + '/balance'), null, 2); balBox.classList.remove('hidden'); }
    catch (err) { setMsg(balMsg, err.message, true); }
    finally { balBtn.disabled = false; }
  });
  viewRow.appendChild(balBtn); viewRow.appendChild(balMsg);
  const payViewBtn = el('button', { type: 'button', class: 'btn secondary' }, 'Show payments');
  const payViewMsg = el('div', { class: 'msg' });
  const payViewBox = el('pre', { class: 'answer hidden' });
  payViewBtn.addEventListener('click', async () => {
    payViewBtn.disabled = true; setMsg(payViewMsg, '');
    try { payViewBox.textContent = JSON.stringify(await api('GET', '/invoices/' + inv.id + '/payments'), null, 2); payViewBox.classList.remove('hidden'); }
    catch (err) { setMsg(payViewMsg, err.message, true); }
    finally { payViewBtn.disabled = false; }
  });
  viewRow.appendChild(payViewBtn); viewRow.appendChild(payViewMsg);
  const histBtn = el('button', { type: 'button', class: 'btn secondary' }, 'History');
  const histBox = el('pre', { class: 'answer hidden' });
  histBtn.addEventListener('click', async () => {
    histBtn.disabled = true;
    try { histBox.textContent = JSON.stringify((await api('GET', '/invoices/' + inv.id + '/history')).history, null, 2); histBox.classList.remove('hidden'); }
    catch (err) { histBox.textContent = err.message; histBox.classList.remove('hidden'); }
    finally { histBtn.disabled = false; }
  });
  viewRow.appendChild(histBtn);
  rec.appendChild(viewRow);
  rec.appendChild(balBox); rec.appendChild(payViewBox); rec.appendChild(histBox);

  if (isOwner) {
    if (inv.status !== 'cancelled') {
      const netPaid = Number(inv.amount_paid || 0);
      const total = Number(inv.total_amount || 0);
      const creditsTotal = Math.max(0, Math.round((total - netPaid - Number(inv.balance || 0)) * 100) / 100);
      if (netPaid <= 0) {
        makeForm(rec, [{ name: 'reason', label: 'Cancel reason', required: true }], 'Cancel invoice', async (v, btn) => {
          const out = await api('POST', '/invoices/' + inv.id + '/cancel', v, btn);
          await refreshAndRender();
          return { __message: 'Cancelled' + (out.credit_note_id ? '; linked credit note id ' + out.credit_note_id : '; no new credit needed') };
        }, 'inline');
      } else {
        rec.appendChild(el('p', { class: 'hint' }, 'Payments are recorded on this invoice: credit the unpaid remainder, refund the recorded payments against that credit, then cancel.'));
      }
      if (creditsTotal < total) {
        makeForm(rec, [
          { name: 'credit_number', label: 'Credit note number', required: true },
          { name: 'credit_subtotal', label: 'Credit subtotal (AUD, GST added on top)', type: 'number', step: '0.01', required: true },
          { name: 'reason', label: 'Reason', required: true },
        ], 'Raise credit note', async (v, btn) => {
          await api('POST', '/invoices/' + inv.id + '/credit', v, btn);
          await refreshAndRender();
        }, 'inline');
      }
      makeForm(rec, [
        { name: 'field_name', label: 'Correct field', type: 'select', options: ['invoice_number', 'issue_date', 'line_quantity', 'line_unit_rate', 'line_description'] },
        { name: 'new_value', label: 'New value', required: true },
        { name: 'reason', label: 'Reason', required: true },
      ], 'Correct invoice', async (v, btn) => {
        await api('POST', '/invoices/' + inv.id + '/corrections', v, btn);
        await refreshAndRender();
      }, 'inline');
    } else {
      rec.appendChild(el('p', { class: 'hint' }, 'A cancelled invoice takes no correction or new credit.'));
    }
  }
  parent.appendChild(rec);
}

function renderInvoices(panel) {
  const isOwner = state.me.role === 'owner';
  if (isOwner) {
    const raise = panelCard('Raise an invoice from a returned booking');
    makeForm(raise, [
      { name: 'invoice_number', label: 'Invoice number', required: true },
      { name: 'issue_date', label: 'Issue date', type: 'date', required: true },
      { name: 'booking_id', label: 'Returned booking', type: 'select', options: bookingOptions(['returned']) },
      { name: 'line_description', label: 'Line description (optional)', omitEmpty: true },
    ], 'Raise invoice', async (v, btn) => {
      await api('POST', '/invoices', v, btn);
      await refreshAndRender();
    });
    panel.appendChild(raise);
  }
  const list = panelCard(isOwner ? 'Invoices' : 'My invoices');
  const invoices = (state.data.invoices && state.data.invoices.invoices) || [];
  if (!invoices.length) list.appendChild(el('p', { class: 'hint' }, 'No invoices yet.'));
  for (const inv of invoices) invoiceRecordCard(list, inv);
  panel.appendChild(list);
}

/* ------------------------------------------------------------------ payments */

async function loadInvoicePaymentsView(invoiceId, panel) {
  const view = { invoiceId: Number(invoiceId), summary: null, payments: null, credits: [], error: null, paymentsList: [], creditNotes: [] };
  try {
    view.summary = await api('GET', '/invoices/' + invoiceId + '/balance');
    view.payments = await api('GET', '/invoices/' + invoiceId + '/payments');
    view.paymentsList = (view.payments && view.payments.payments) || [];
    try {
      const hist = await api('GET', '/invoices/' + invoiceId + '/history');
      view.creditNotes = (hist.history || []).filter(e => e.kind === 'credit_note');
    } catch (e) { view.creditNotes = []; }
  } catch (err) { view.error = err.message; }
  state.selectedInvoiceView = view;
  await renderActive();
}

function renderPayments(panel) {
  const isOwner = state.me.role === 'owner';
  const invoices = (state.data.invoices && state.data.invoices.invoices) || [];
  const pick = panelCard('Payments, refunds and balance for an invoice');
  pick.appendChild(el('div', { class: 'note' }, PAY_NOTE));
  if (!invoices.length) { pick.appendChild(el('p', { class: 'hint' }, 'No invoices yet.')); panel.appendChild(pick); return; }
  makeForm(pick, [
    { name: 'invoice_id', label: 'Invoice (pick by invoice number)', type: 'select', options: invoiceOptions() },
  ], 'Show invoice payments', async (v) => { await loadInvoicePaymentsView(v.invoice_id, panel); });
  panel.appendChild(pick);

  const view = state.selectedInvoiceView;
  if (!view) return;
  const inv = invoices.find(i => Number(i.id) === view.invoiceId);
  const card = panelCard('Invoice ' + (inv ? inv.invoice_number : ('#' + view.invoiceId)));
  if (view.error) card.appendChild(el('p', { class: 'msg error' }, esc(view.error)));
  if (view.summary) {
    const s = view.summary;
    card.appendChild(el('p', null, `Total ${fmt(s.total_amount)} AUD · paid (net of refunds) ${fmt(s.amount_paid)} · credits ${fmt(s.credits_total)} · balance ${fmt(s.balance)} AUD · status ${esc(s.status)}`));
  }
  if (isOwner && inv && inv.status !== 'cancelled') {
    const summary = view.summary || {};
    if (Number(summary.balance || 0) > 0) {
      makeForm(card, [
        { name: 'payment_date', label: 'Payment date', type: 'date', required: true },
        { name: 'amount', label: 'Amount (AUD)', type: 'number', step: '0.01', required: true },
        { name: 'method', label: 'Method', type: 'select', options: METHODS },
        { name: 'reference', label: 'Reference', required: true },
      ], 'Record payment', async (v, btn) => {
        await api('POST', '/invoices/' + view.invoiceId + '/payments', v, btn);
        await loadInvoicePaymentsView(view.invoiceId, panel);
        await loadAll();
      });
    } else {
      card.appendChild(el('p', { class: 'hint' }, 'This invoice has no outstanding balance; no further payment can be recorded.'));
    }
    card.appendChild(el('div', { class: 'hint' }, PAY_NOTE));
    const creditOpts = (view.creditNotes || []).map(c => ({ value: c.id, label: c.credit_number + ' — total ' + c.total_amount + ' AUD' }));
    if (creditOpts.length && Number(summary.amount_paid || 0) > 0) {
      makeForm(card, [
        { name: 'credit_note_id', label: 'Credit note to refund against', type: 'select', options: creditOpts },
        { name: 'refund_date', label: 'Refund date', type: 'date', required: true },
        { name: 'amount', label: 'Amount (AUD)', type: 'number', step: '0.01', required: true },
        { name: 'method', label: 'Method', type: 'select', options: METHODS },
        { name: 'reference', label: 'Reference', required: true },
      ], 'Record refund (against credit note)', async (v, btn) => {
        await api('POST', '/invoices/' + view.invoiceId + '/refunds', v, btn);
        await loadInvoicePaymentsView(view.invoiceId, panel);
        await loadAll();
      });
    } else if (!creditOpts.length) {
      card.appendChild(el('p', { class: 'hint' }, 'No credit note on this invoice yet: raise one under Invoices before recording a refund.'));
    } else {
      card.appendChild(el('p', { class: 'hint' }, 'No net payments are recorded on this invoice, so there is nothing to refund.'));
    }
    const paymentOpts = (view.paymentsList || []).filter(p => p.kind === 'payment').map(p => ({ value: p.id, label: p.payment_date + ' — ' + p.method + ' — ' + p.reference + ' — ' + p.amount + ' AUD' }));
    if (paymentOpts.length) {
      makeForm(card, [
        { name: 'payment_id', label: 'Payment to correct', type: 'select', options: paymentOpts },
        { name: 'field_name', label: 'Correct field', type: 'select', options: ['payment_date', 'amount', 'method', 'reference'] },
        { name: 'new_value', label: 'New value', required: true },
        { name: 'reason', label: 'Reason', required: true },
      ], 'Correct payment', async (v, btn) => {
        const pid = v.payment_id;
        delete v.payment_id;
        await api('POST', '/payments/' + pid + '/corrections', v, btn);
        await loadInvoicePaymentsView(view.invoiceId, panel);
        await loadAll();
      });
    }
  }
  const table = el('div', { class: 'table-wrap' });
  const t = el('table');
  t.innerHTML = '<thead><tr><th>Kind</th><th>Date</th><th>Method</th><th>Reference</th><th>Amount</th></tr></thead>';
  const tb = el('tbody');
  for (const item of (view.paymentsList || [])) {
    const tr = el('tr');
    tr.innerHTML = `<td>${esc(item.kind)}</td><td>${esc(item.date || item.payment_date || item.refund_date)}</td><td>${esc(item.method)}</td><td>${esc(item.reference)}</td><td>${fmt(item.amount)}</td>`;
    tb.appendChild(tr);
  }
  if (!(view.paymentsList || []).length) tb.innerHTML = '<tr><td colspan="5">No payments or refunds recorded yet.</td></tr>';
  t.appendChild(tb); table.appendChild(t); card.appendChild(table);
  panel.appendChild(card);
}

/* ------------------------------------------------------------------ notifications */

function renderNotifications(panel) {
  const card = panelCard('Send a test notice to my held email');
  card.appendChild(el('p', { class: 'hint' }, 'The notice is stored first and sent to the email the product holds for your account only; no free address is accepted here.'));
  makeForm(card, [
    { name: 'subject', label: 'Subject', required: true },
    { name: 'message', label: 'Message', type: 'textarea', required: true },
  ], 'Send test notice', async (v, btn) => {
    const out = await api('POST', '/notifications/test', v, btn);
    await loadAll();
    return { __message: (out.sent ? 'Sent' : 'Not sent yet') + ' — notice id ' + out.id + ' via ' + out.channel + (out.error ? ' (' + out.error + ')' : '') };
  });
  panel.appendChild(card);

  const list = panelCard('My notices');
  const notices = (state.data.notices && state.data.notices.notices) || [];
  if (!notices.length) list.appendChild(el('p', { class: 'hint' }, 'No notices yet.'));
  for (const n of notices) {
    const rec = el('div', { class: 'record' });
    rec.appendChild(el('div', { class: 'title' },
      `${esc(n.subject || n.kind || 'Notice')} — ${badge(n.state || 'unknown', n.sent ? 'ok' : (n.failed ? 'failed' : (n.unsure ? 'warn' : '')))} ${n.read ? badge('read', 'ok') : badge('unread', 'warn')}`));
    rec.appendChild(el('div', null, `${esc(n.message)}`));
    rec.appendChild(el('div', { class: 'hint' }, `id ${esc(n.id)} · kind ${esc(n.kind)} · raised ${esc(n.raised_at)} · raised/sent/failed/unsure/read: ${n.raised}/${n.sent}/${n.failed}/${n.unsure}/${n.read}${n.error ? ' · ' + esc(n.error) : ''}`));
    if (!n.read) {
      const row = el('div', { class: 'row-actions' });
      const btn = el('button', { type: 'button', class: 'btn secondary' }, 'Mark read');
      const msg = el('div', { class: 'msg' });
      btn.addEventListener('click', async () => {
        btn.disabled = true; setMsg(msg, '');
        try { await api('POST', '/notifications/' + encodeURIComponent(n.id) + '/read', null, btn); await refreshAndRender(); }
        catch (err) { setMsg(msg, err.message, true); }
        finally { btn.disabled = false; }
      });
      row.appendChild(btn); row.appendChild(msg); rec.appendChild(row);
    }
    list.appendChild(rec);
  }
  panel.appendChild(list);
}

/* ------------------------------------------------------------------ chat */

function renderChat(panel) {
  const card = panelCard('Ask Fleet101 about your records');
  card.appendChild(el('p', { class: 'hint' }, 'Answers come only from your own records and cite them; Fleet101 says "I do not know" and names what can be asked when the records do not answer.'));
  makeForm(card, [{ name: 'question', label: 'Your question', type: 'textarea', required: true, placeholder: 'Which machines are currently out on hire?' }],
    'Ask', async (v, btn) => {
      state.lastChat = await api('POST', '/chat/ask', v, btn);
      await renderActive();
    });
  const reRow = el('div', { class: 'row-actions' });
  const reBtn = el('button', { type: 'button', class: 'btn secondary' }, 'Reindex my records');
  const reMsg = el('div', { class: 'msg' });
  reBtn.addEventListener('click', async () => {
    reBtn.disabled = true; setMsg(reMsg, '');
    try {
      const out = await api('POST', '/chat/reindex', null, reBtn);
      setMsg(reMsg, 'Reindexed ' + out.indexed_count + ' passage(s) from your own records.', false);
    } catch (err) { setMsg(reMsg, err.message, true); }
    finally { reBtn.disabled = false; }
  });
  reRow.appendChild(reBtn); reRow.appendChild(reMsg); card.appendChild(reRow);
  if (state.lastChat) {
    const c = state.lastChat;
    card.appendChild(el('div', { class: 'title' }, 'Answer — ' + (c.known ? badge('from the records / formulas', 'ok') : badge('not known', 'warn'))));
    card.appendChild(el('pre', { class: 'answer' }, esc(c.answer)));
    if (c.sources && c.sources.length) {
      const ul = el('ul', { class: 'sources' });
      for (const s of c.sources) {
        ul.appendChild(el('li', null, `${esc(s.record_type)} <strong>${esc(s.reference)}</strong> (id ${esc(s.record_id)}, score ${fmt(s.score)})`));
      }
      card.appendChild(ul);
    }
    card.appendChild(el('div', { class: 'hint' }, `searched by: ${fmt(c.searched_by)} · ${esc(c.search_note || '')}`));
  }
  panel.appendChild(card);
}

/* ------------------------------------------------------------------ history */

function historyRecordOptions(type) {
  if (type === 'machines') return machineOptions();
  if (type === 'bookings') return bookingOptions();
  if (type === 'contracts') return contractOptions();
  if (type === 'invoices') return invoiceOptions();
  return [];
}

function renderHistory(panel) {
  const card = panelCard('Record history and audit trail');
  const form = el('form', { class: 'form inline' });
  const typeLabel = el('label'); typeLabel.appendChild(document.createTextNode('Record type'));
  const typeSelect = document.createElement('select'); typeSelect.name = 'type';
  for (const [value, label] of [['machines', 'Machine'], ['bookings', 'Booking'], ['contracts', 'Contract'], ['invoices', 'Invoice']]) {
    const opt = document.createElement('option'); opt.value = value; opt.textContent = label; typeSelect.appendChild(opt);
  }
  typeLabel.appendChild(typeSelect);
  const recLabel = el('label'); recLabel.appendChild(document.createTextNode('Record (pick by name)'));
  const recSelect = document.createElement('select'); recSelect.name = 'record_id';
  recLabel.appendChild(recSelect);
  function fillRecords() {
    recSelect.innerHTML = '';
    const options = historyRecordOptions(typeSelect.value);
    if (!options.length) {
      const opt = document.createElement('option'); opt.value = ''; opt.textContent = '— none visible —'; recSelect.appendChild(opt);
      return;
    }
    for (const o of options) {
      const opt = document.createElement('option'); opt.value = o.value; opt.textContent = o.label; recSelect.appendChild(opt);
    }
  }
  typeSelect.addEventListener('change', fillRecords);
  fillRecords();
  const row = el('div', { class: 'row-actions' });
  const btn = el('button', { type: 'submit', class: 'btn' }, 'Load history');
  const msg = el('div', { class: 'msg' });
  row.appendChild(btn);
  form.appendChild(typeLabel); form.appendChild(recLabel); form.appendChild(row); form.appendChild(msg);
  const result = el('div');
  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    setMsg(msg, '');
    if (!recSelect.value) { setMsg(msg, 'No record of that type is visible to you.', true); return; }
    btn.disabled = true;
    try {
      const data = await api('GET', '/' + typeSelect.value + '/' + recSelect.value + '/history', null, btn);
      result.innerHTML = '';
      for (const entry of (data.history || [])) {
        result.appendChild(el('div', { class: 'record' },
          `<div class="title">${esc(entry.action || entry.kind || entry.source)} ${entry.version ? 'v' + esc(entry.version) : (entry.number ? '#' + esc(entry.number) : '')} — ${esc(entry.who || entry.changed_by || '')} ${esc(entry.when || entry.changed_at || '')}</div><div>${esc(JSON.stringify(entry))}</div>`));
      }
      if (!(data.history || []).length) result.appendChild(el('p', { class: 'hint' }, 'No history entries yet.'));
    } catch (err) { setMsg(msg, err.message, true); }
    finally { btn.disabled = false; }
  });
  card.appendChild(form);
  card.appendChild(result);
  panel.appendChild(card);

  if (state.me.role === 'owner') {
    const auditCard = panelCard('Audit chain');
    makeForm(auditCard, [], 'Verify audit chain', async (v, btn) => {
      const out = await api('GET', '/audit/verify', null, btn);
      auditCard.appendChild(el('p', null, `Verified: ${out.verified} · records walked: ${out.records_walked} · violations: ${(out.violations || []).length}`));
    });
    panel.appendChild(auditCard);
  }
}

/* ------------------------------------------------------------------ profile & renters */

function renderProfile(panel) {
  const me = state.me;
  const meCard = panelCard('My details');
  meCard.appendChild(el('p', null, `${esc(me.name)} — ${esc(me.email)} — ${esc(me.role)} — tenant ${esc(me.customer_id)} — user ${esc(me.user_id)}`));
  makeForm(meCard, [
    { name: 'name', label: 'Name', value: me.name, required: true },
    { name: 'phone', label: 'Phone', value: me.phone },
    { name: 'address', label: 'Address', value: me.address },
  ], 'Save my details', async (v, btn) => {
    await api('PATCH', '/auth/me', v, btn);
    await refreshAndRender();
  });
  makeForm(meCard, [
    { name: 'old_password', label: 'Present password', type: 'password', required: true },
    { name: 'new_password', label: 'New password (12–128 characters)', type: 'password', required: true, minLength: 12 },
  ], 'Change my password', async (v, btn) => {
    const out = await api('POST', '/auth/change-password', v, btn);
    return { __message: 'Password changed; other sessions ended: ' + out.ended_sessions };
  });
  panel.appendChild(meCard);
  if (state.me.role !== 'owner') return;

  const biz = state.data.profile || {};
  const bizCard = panelCard('Business profile (used on invoice PDFs and as the owner party name)');
  makeForm(bizCard, [
    { name: 'company_name', label: 'Company name', required: true },
    { name: 'abn', label: 'ABN', required: true },
    { name: 'address', label: 'Address', required: true },
    { name: 'email', label: 'Email', type: 'email', required: true },
    { name: 'phone', label: 'Phone', required: true },
  ], 'Save business profile', async (v, btn) => {
    await api('PUT', '/business-profile', v, btn);
    return { __message: 'Business profile saved.' };
  });
  panel.appendChild(bizCard);

  const rCard = panelCard('Renter accounts');
  makeForm(rCard, [
    { name: 'email', label: 'Email', type: 'email', required: true },
    { name: 'password', label: 'Password (12–128 characters)', type: 'password', required: true, minLength: 12 },
    { name: 'name', label: 'Name', required: true },
    { name: 'company_name', label: 'Company', required: true },
    { name: 'phone', label: 'Phone', required: true },
    { name: 'address', label: 'Address', required: true },
  ], 'Create renter account', async (v, btn) => {
    await api('POST', '/renters', v, btn);
    await refreshAndRender();
  });
  const renters = (state.data.renters && state.data.renters.renters) || [];
  if (!renters.length) rCard.appendChild(el('p', { class: 'hint' }, 'No renter accounts yet.'));
  for (const r of renters) {
    const rec = el('div', { class: 'record' });
    rec.appendChild(el('div', { class: 'title' }, `${esc(r.company_name || '')} — ${esc(r.name)} — ${esc(r.email)}`));
    rec.appendChild(el('div', null, `Phone ${esc(r.phone)} · address ${esc(r.address)} · id ${esc(r.id)}`));
    makeForm(rec, [
      { name: 'name', label: 'Name', value: r.name },
      { name: 'company_name', label: 'Company', value: r.company_name },
      { name: 'phone', label: 'Phone', value: r.phone },
      { name: 'address', label: 'Address', value: r.address },
    ], 'Change held details', async (v, btn) => {
      await api('PATCH', '/renters/' + r.id, v, btn);
      await refreshAndRender();
    }, 'inline');
    const closeRow = el('div', { class: 'row-actions' });
    const closeBtn = el('button', { type: 'button', class: 'btn danger' }, 'Close account (block hold; records kept)');
    const closeMsg = el('div', { class: 'msg' });
    closeBtn.addEventListener('click', async () => {
      if (!confirm('Close the account of ' + r.email + '? Their records are kept.')) return;
      closeBtn.disabled = true; setMsg(closeMsg, '');
      try { await api('POST', '/auth/close-account', { user_id: r.id }, closeBtn); await refreshAndRender(); }
      catch (err) { setMsg(closeMsg, err.message, true); }
      finally { closeBtn.disabled = false; }
    });
    closeRow.appendChild(closeBtn); closeRow.appendChild(closeMsg); rec.appendChild(closeRow);
    rCard.appendChild(rec);
  }
  panel.appendChild(rCard);
}

/* ------------------------------------------------------------------ boot */

async function boot() {
  wireAuth();
  await refreshSetup();
  if (state.token) {
    try {
      const me = await api('GET', '/auth/me');
      state.me = me;
      $('#auth-screen').classList.add('hidden');
      $('#app-screen').classList.remove('hidden');
      $('#signout-btn').classList.remove('hidden');
      await loadAll();
      renderTabs();
      await renderActive();
      return;
    } catch (e) {
      await doSignOutLocal();
      return;
    }
  }
  await doSignOutLocal();
  const params = new URLSearchParams(window.location.search);
  if (params.get('reset_token')) {
    const box = $('#reset-box');
    if (box) box.open = true;
    const input = $('#finish-reset-form [name="token"]');
    if (input) input.value = params.get('reset_token');
  }
}

document.addEventListener('DOMContentLoaded', boot);
