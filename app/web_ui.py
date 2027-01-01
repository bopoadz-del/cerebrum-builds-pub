"""The product's one responsive page: every control, every list, refusals beside the button that was pressed."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter()

STYLE = """
:root { --line:#d8dde3; --ink:#1c2430; --mute:#5a6674; --ok:#1b6b3a; --bad:#a3231f; --accent:#1f5fa8; }
* { box-sizing: border-box; }
html, body { margin:0; padding:0; }
body { font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; color:var(--ink); background:#f4f6f8; }
header { background:#10243b; color:#fff; padding:10px 14px; display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
header h1 { font-size:1.1rem; margin:0 8px 0 0; }
header .who { font-size:.85rem; opacity:.9; }
main { padding:10px; max-width:1100px; margin:0 auto; }
section { background:#fff; border:1px solid var(--line); border-radius:8px; padding:10px 12px; margin:10px 0; }
h2 { font-size:1rem; margin:2px 0 8px; }
h3 { font-size:.9rem; margin:10px 0 6px; color:var(--mute); text-transform:uppercase; letter-spacing:.03em; }
label { display:block; font-size:.8rem; color:var(--mute); margin:6px 0 2px; }
input, select, textarea { width:100%; max-width:100%; padding:7px 8px; font-size:.95rem; border:1px solid var(--line); border-radius:6px; background:#fff; color:var(--ink); }
textarea { min-height:60px; }
button { padding:8px 12px; font-size:.9rem; border:1px solid var(--accent); background:var(--accent); color:#fff; border-radius:6px; cursor:pointer; margin:4px 4px 0 0; }
button.ghost { background:#fff; color:var(--accent); }
button.danger { border-color:var(--bad); background:var(--bad); }
.row { display:flex; flex-wrap:wrap; gap:8px; }
.row > div { flex:1 1 170px; min-width:0; }
.card { border:1px solid var(--line); border-radius:8px; padding:8px 10px; margin:8px 0; background:#fbfcfd; overflow-wrap:anywhere; }
.card h4 { margin:0 0 4px; font-size:.95rem; }
.pill { display:inline-block; font-size:.75rem; padding:1px 8px; border-radius:10px; background:#e7eef6; color:#23425f; margin-left:6px; }
.pill.closed { background:#e8e8e8; color:#444; }
.pill.owed { background:#fbe6e4; color:#8d1c17; }
.msg { font-size:.85rem; margin:4px 0 0; min-height:1.1em; }
.msg.ok { color:var(--ok); }
.msg.bad { color:var(--bad); }
.muted { color:var(--mute); font-size:.82rem; }
.grid2 { display:grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap:8px; }
img.thumb { max-width:120px; max-height:120px; display:block; margin:4px 0; border:1px solid var(--line); border-radius:4px; }
nav.tabs { display:flex; flex-wrap:wrap; gap:6px; margin:8px 0; }
nav.tabs a { text-decoration:none; font-size:.85rem; padding:6px 10px; border:1px solid var(--line); border-radius:14px; color:var(--accent); background:#fff; }
.hide { display:none !important; }
@media (max-width: 640px) {
  main { padding:6px; }
  button { width:auto; max-width:100%; }
  .row > div { flex:1 1 100%; }
}
"""

SCRIPT = r"""
const S = { token: sessionStorage.getItem('hd_token') || null, me: null, customers: [], tools: [], bookings: [], staff: [], docs: {} };

function $(id){ return document.getElementById(id); }
function esc(v){ return (v===null||v===undefined) ? '' : String(v).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
function msg(el, text, ok){ if(!el) return; el.textContent = text || ''; el.className = 'msg ' + (ok ? 'ok' : 'bad'); }

function fileLink(path, label){ return '<a href="#" data-file="' + esc(path) + '">' + label + '</a>'; }

function fileRefusal(link, text){
  const holder = link.closest('.card') || link.closest('section');
  const el = holder ? holder.querySelector('.msg') : null;
  if (el) { msg(el, text, false); } else { link.textContent = text; }
}

// A file or document is fetched with the sign-in the page holds; a kind that cannot run is opened, anything else
// is saved. No plain link to a signed-in route is used, so a person never meets a 401.
async function openFile(link){
  const path = link.dataset.file;
  const headers = {};
  if (S.token) headers['Authorization'] = 'Bearer ' + S.token;
  let res;
  try { res = await fetch(path, { headers, credentials: 'same-origin' }); }
  catch (e) { fileRefusal(link, 'the product did not answer'); return; }
  if (!res.ok) { fileRefusal(link, 'request refused (' + res.status + ')'); return; }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const disposition = res.headers.get('content-disposition') || '';
  if (disposition.indexOf('attachment') === 0) {
    let name = 'file';
    const m = disposition.match(/filename\*=UTF-8''([^;]+)/i);
    if (m) { try { name = decodeURIComponent(m[1]); } catch (e) {} }
    const a = document.createElement('a');
    a.href = url; a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
  } else {
    const opened = window.open(url, '_blank', 'noopener');
    if (!opened) {
      const a = document.createElement('a');
      a.href = url; a.target = '_blank'; a.rel = 'noopener';
      document.body.appendChild(a); a.click(); a.remove();
    }
  }
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

async function call(method, path, body, isForm){
  const headers = {};
  if (S.token) headers['Authorization'] = 'Bearer ' + S.token;
  let payload = undefined;
  if (isForm) { payload = body; }
  else if (body !== undefined) { headers['Content-Type'] = 'application/json'; payload = JSON.stringify(body); }
  let res;
  try { res = await fetch(path, { method, headers, body: payload, credentials: 'same-origin' }); }
  catch (e) { return { ok:false, status:0, data:{ detail:'the product did not answer' } }; }
  let data = {};
  const ct = res.headers.get('content-type') || '';
  if (ct.includes('application/json')) { try { data = await res.json(); } catch(e) { data = {}; } }
  else { try { data = { detail: await res.text() }; } catch(e) { data = {}; } }
  if (!res.ok) {
    const d = data && data.detail !== undefined ? data.detail : ('request refused (' + res.status + ')');
    const text = Array.isArray(d) ? d.map(x => (x.loc ? x.loc[x.loc.length-1] + ': ' : '') + (x.msg || '')).join('; ') : String(d);
    return { ok:false, status:res.status, data:{ detail:text, field:data.field } };
  }
  return { ok:true, status:res.status, data };
}

function field(card, name){ const el = card.querySelector('[name="'+name+'"]'); return el ? el.value : ''; }
function formOf(card, names){ const f = new FormData(); for (const n of names) { const el = card.querySelector('[name="'+n+'"]'); if (el) { if (el.type === 'file') { if (el.files && el.files[0]) f.append(n, el.files[0]); } else { f.append(n, el.value); } } } return f; }

function clearView(){
  ['customers','tools','bookings','staff','notifications','audit','chat','report','today','free','shops'].forEach(id => { const el = $(id); if (el) el.innerHTML = ''; });
  ['sec-app','nav','card-today','card-customers','card-tools','card-bookings','card-report','card-staff','card-notify','card-audit','card-chat','card-shops'].forEach(id => { const el = $(id); if (el) el.classList.add('hide'); });
}

function showSignIn(){
  clearView();
  $('sec-signin').classList.remove('hide');
  $('sec-boot').classList.remove('hide');
  $('btn-signout').classList.add('hide');
  $('btn-refresh-hdr').classList.add('hide');
  $('signin-info').textContent = '';
}

function showApp(){
  $('sec-signin').classList.add('hide');
  $('sec-boot').classList.add('hide');
  ['sec-app','nav','card-today','card-bookings','card-report','card-chat'].forEach(id => $(id).classList.remove('hide'));
  const role = S.me.role;
  $('signin-info').textContent = S.me.name + ' (' + role + ') at ' + S.me.shop_name;
  $('btn-signout').classList.remove('hide');
  $('btn-refresh-hdr').classList.remove('hide');
  if (role === 'counter' || role === 'manager') { $('card-customers').classList.remove('hide'); }
  if (role === 'manager') { $('card-staff').classList.remove('hide'); $('card-notify').classList.remove('hide'); $('card-audit').classList.remove('hide'); $('card-shops').classList.remove('hide'); }
  if (role === 'workshop') { $('card-customers').classList.add('hide'); }
  $('card-tools').classList.remove('hide');
  $('btn-add-customer').classList.toggle('hide', !(role === 'counter' || role === 'manager'));
  $('btn-add-tool').classList.toggle('hide', role !== 'manager');
  $('btn-book').classList.toggle('hide', !(role === 'counter' || role === 'manager'));
}

function role(){ return S.me ? S.me.role : ''; }
function isManager(){ return role() === 'manager'; }
function canCounter(){ return role() === 'counter' || role() === 'manager'; }
function canWorkshop(){ return role() === 'workshop' || role() === 'manager'; }

async function refresh(){
  if (!S.token) return;
  const me = await call('GET', '/api/me');
  if (!me.ok) { S.token = null; sessionStorage.removeItem('hd_token'); showSignIn(); return; }
  S.me = me.data;
  showApp();
  await loadCustomers(); await loadTools(); await loadBookings(); await loadToday(); await loadStaff(); await loadNotifications(); await loadShops();
}

async function loadShops(){
  const r = await call('GET', '/api/shops');
  if (!r.ok) return;
  $('shops').innerHTML = r.data.shops.map(s => '<div class="card"><h4>' + esc(s.name) + '</h4><div class="muted">your role: ' + esc(s.role) + '</div>' + (s.shop_id === S.me.shop_id ? '<span class="pill">current</span>' : '<button data-act="switch-shop" data-id="' + esc(s.shop_id) + '">Switch shop</button>') + '</div>').join('');
}

async function loadCustomers(){
  if (role() === 'workshop') { return; }
  const r = await call('GET', '/api/customers');
  if (!r.ok) return;
  S.customers = r.data.customers;
  $('customers').innerHTML = S.customers.map(c => {
    const photo = c.id_photo_file_id ? fileLink('/api/files/' + c.id_photo_file_id, 'ID photo') : '<span class="muted">no ID photo</span>';
    return '<div class="card" data-customer="' + esc(c.customer_id) + '">' +
      '<h4>' + esc(c.name) + '<span class="pill' + (c.state === "active" ? "" : " closed") + '">' + esc(c.state) + '</span>' +
      (c.shortfall_state === 'owed' ? '<span class="pill owed">owes ' + esc(c.shortfall_owed) + '</span>' : '') + '</h4>' +
      '<div class="muted">Phone: ' + esc(c.phone) + (c.email ? ' · E-mail: ' + esc(c.email) : '') + '</div>' +
      '<div class="muted">' + photo + '</div>' +
      (c.state === 'active' ? (
        '<div class="row"><div><label>Name</label><input name="name" value="' + esc(c.name) + '"></div>' +
        '<div><label>Phone</label><input name="phone" value="' + esc(c.phone) + '"></div>' +
        '<div><label>E-mail</label><input name="email" value="' + esc(c.email || '') + '"></div>' +
        '<div><label>Reason</label><input name="reason" placeholder="why it is being put right"></div></div>' +
        '<button data-act="save-customer">Edit customer</button>' +
        '<div class="row"><div><label>New ID photo</label><input type="file" name="id_photo" accept="image/*,.pdf"></div></div>' +
        '<button data-act="replace-photo">Replace ID photo</button>' +
        (isManager() ? '<button class="danger" data-act="remove-customer" data-id="' + esc(c.customer_id) + '">Remove customer</button>' : '') +
        '<p class="msg"></p>') : '<p class="msg"></p>') +
      '</div>';
  }).join('') || '<p class="muted">No customers yet.</p>';
  const pick = $('book_customer');
  if (pick) pick.innerHTML = pickerCustomers();
}

function toolPhotoHtml(t){
  if (!t.photo_file_id) return '<span class="muted">no photo</span>';
  return fileLink('/api/files/' + t.photo_file_id, 'Tool photo');
}

async function loadTools(){
  const r = await call('GET', '/api/tools');
  if (!r.ok) return;
  S.tools = r.data.tools;
  $('tools').innerHTML = S.tools.map(t => {
    const pills = '<span class="pill' + (t.state === 'available' ? '' : ' closed') + '">' + esc(t.state) + '</span>';
    let controls = '';
    if (isManager() && t.state !== 'removed') {
      controls += '<div class="row"><div><label>Number</label><input name="number" value="' + esc(t.number) + '"></div>' +
        '<div><label>Daily price</label><input name="daily_price" value="' + esc(t.daily_price) + '"></div>' +
        '<div><label>Deposit</label><input name="deposit" value="' + esc(t.deposit) + '"></div>' +
        '<div><label>Reason</label><input name="reason" placeholder="why the price is changed"></div></div>' +
        '<button data-act="edit-tool">Edit price and deposit</button>' +
        '<div class="row"><div><label>Tool photo</label><input type="file" name="photo" accept="image/*"></div></div>' +
        '<button data-act="tool-photo">Replace photo</button>' +
        '<button class="danger" data-act="remove-tool">Remove tool</button>';
    }
    if (canWorkshop() && t.state !== 'removed' && t.state !== 'out_of_use') {
      if (t.state === 'available') {
        controls += '<div class="row"><div><label>Repair reason</label><input name="repair_reason" placeholder="what is wrong"></div>' +
          '<div><label>Repair start day</label><input type="date" name="started_on"></div></div>' +
          '<button data-act="open-repair">Open repair</button>';
      }
      if (t.state === 'in_repair') {
        controls += '<div class="row"><div><label>Repair outcome</label><select name="outcome">' +
          '<option value="return_to_service">return_to_service</option>' + (isManager() ? '<option value="out_of_use">out_of_use</option>' : '') + '</select></div>' +
          '<div><label>Repair closed day</label><input type="date" name="closed_on"></div>' +
          '<div><label>Repair note</label><input name="repair_note"></div></div>' +
          '<button data-act="close-repair">Close repair</button>';
      }
    }
    return '<div class="card" data-tool="' + esc(t.tool_id) + '" data-number="' + esc(t.number) + '">' +
      '<h4>Tool ' + esc(t.number) + pills + '</h4>' +
      '<div class="muted">Daily price ' + esc(t.daily_price) + ' · Deposit ' + esc(t.deposit) + '</div>' +
      '<div class="muted">' + toolPhotoHtml(t) + '</div>' +
      '<div class="repairs" data-repairs="' + esc(t.tool_id) + '"></div>' + controls + '<p class="msg"></p></div>';
  }).join('') || '<p class="muted">No tools yet.</p>';
  const pick = $('book_tool');
  if (pick) pick.innerHTML = pickerTools();
  for (const t of S.tools) {
    const rr = await call('GET', '/api/tools/' + t.tool_id + '/repairs');
    const holder = document.querySelector('[data-repairs="' + t.tool_id + '"]');
    if (holder && rr.ok && rr.data.repairs.length) {
      holder.innerHTML = '<div class="muted">Repairs: ' + rr.data.repairs.map(x => esc(x.started_on) + ' ' + esc(x.state) + ' — ' + esc(x.reason)).join(' · ') + '</div>';
    } else if (holder) { holder.innerHTML = ''; }
  }
}

function pickerCustomers(){
  return '<option value="">Pick a customer</option>' + S.customers.filter(c => c.state === 'active').map(c => '<option value="' + esc(c.customer_id) + '">' + esc(c.name) + '</option>').join('');
}
function pickerTools(){
  return '<option value="">Pick a tool</option>' + S.tools.filter(t => ['available','on_hire'].includes(t.state)).map(t => '<option value="' + esc(t.tool_id) + '">' + esc(t.number) + '</option>').join('');
}

function chargesHtml(b, charges){
  if (!charges || !charges.length) return '<div class="muted">No damage charges.</div>';
  return charges.map(c => {
    let btns = '';
    if (isManager() && ['pending_approval','reapproval_required'].includes(c.state)) {
      btns += '<div class="row"><div><label>Approved cost</label><input name="approved_cost" value="' + esc(c.cost) + '"></div>' +
              '<div><label>Reject reason</label><input name="reject_reason"></div></div>' +
              '<button data-act="approve-damage" data-id="' + esc(c.damage_charge_id) + '">Approve damage</button>' +
              '<button class="danger" data-act="reject-damage" data-id="' + esc(c.damage_charge_id) + '">Reject damage</button>';
    }
    if (isManager() && !['withdrawn','charged'].includes(c.state) && b.state !== 'closed') {
      btns += '<div class="row"><div><label>Withdraw reason</label><input name="withdraw_reason"></div></div>' +
              '<button class="danger" data-act="withdraw-damage" data-id="' + esc(c.damage_charge_id) + '">Withdraw damage</button>';
    }
    if (canWorkshop() && c.state !== 'withdrawn') {
      btns += '<div class="row"><div><label>Damage description</label><input name="damage_description" value="' + esc(c.description) + '"></div>' +
              '<div><label>Damage cost</label><input name="damage_cost" value="' + esc(c.cost) + '"></div>' +
              '<div><label>Damage photo</label><input type="file" name="damage_photo" accept="image/*"></div></div>' +
              '<button data-act="revise-damage" data-id="' + esc(c.damage_charge_id) + '">Revise damage</button>';
    }
    if (canWorkshop() && !['withdrawn','rejected'].includes(c.state)) {
      btns += '<div class="row"><div><label>Old cost</label><input name="old_cost" value="' + esc(c.cost) + '"></div>' +
              '<div><label>New cost</label><input name="new_cost"></div>' +
              '<div><label>Cost reason</label><input name="cost_reason"></div></div>' +
              '<button data-act="correct-cost" data-id="' + esc(c.damage_charge_id) + '">Correct cost</button>';
    }
    return '<div class="card" data-charge="' + esc(c.damage_charge_id) + '"><h4>Damage: ' + esc(c.description) +
      '<span class="pill' + (['approved','charged'].includes(c.state) ? '' : ' closed') + '">' + esc(c.state) + '</span></h4>' +
      '<div class="muted">Cost ' + esc(c.cost) + (c.approved_cost ? ' · approved ' + esc(c.approved_cost) : '') +
      (c.photo_file_id ? ' · ' + fileLink('/api/files/' + c.photo_file_id, 'Damage photo') : '') + '</div>' +
      btns + '<p class="msg"></p></div>';
  }).join('');
}

function bookingCard(b){
  const pills = '<span class="pill' + (['closed','cancelled'].includes(b.state) ? ' closed' : '') + '">' + esc(b.state) + '</span>' +
    '<span class="pill">deposit ' + esc(b.deposit_state) + '</span>' +
    (b.shortfall_state === 'owed' ? '<span class="pill owed">shortfall ' + esc(b.shortfall_owed) + '</span>' : '');
  let controls = '';
  const open = ['booked','handed_out','returned'].includes(b.state);
  if (canCounter() && b.state === 'booked') {
    controls += (b.deposit_state === 'pending' ? '<div class="row"><div><label>Deposit amount</label><input name="amount" value="' + esc(b.deposit) + '"></div></div>' +
      '<button data-act="deposit">Take deposit</button>' : '') +
      (b.deposit_state === 'held' ? '<div class="row"><div><label>Condition at hand out</label><input name="condition" placeholder="condition of the tool"></div>' +
        '<div><label>Hand out photo</label><input type="file" name="photo" accept="image/*"></div></div>' +
        '<button data-act="handout">Hand out</button>' : '') +
      '<div class="row"><div><label>Amend from day</label><input type="date" name="amend_from" value="' + esc(b.from_date) + '"></div>' +
      '<div><label>Amend to day</label><input type="date" name="amend_to" value="' + esc(b.to_date) + '"></div>' +
      '<div><label>Amend reason</label><input name="amend_reason"></div></div>' +
      '<button class="ghost" data-act="amend">Amend booking</button>' +
      '<button class="danger" data-act="cancel" data-id="' + esc(b.booking_id) + '">Cancel booking</button>';
  }
  if (canCounter() && b.state === 'handed_out') {
    controls += '<div class="row"><div><label>Returned on</label><input type="date" name="returned_on"></div>' +
      '<div><label>Condition at return</label><input name="return_condition" placeholder="condition when it came back"></div>' +
      '<div><label>Return photo</label><input type="file" name="return_photo" accept="image/*"></div></div>' +
      '<button data-act="return">Return tool</button>' +
      '<div class="row"><div><label>Amend from day</label><input type="date" name="amend_from" value="' + esc(b.from_date) + '"></div>' +
      '<div><label>Amend to day</label><input type="date" name="amend_to" value="' + esc(b.to_date) + '"></div>' +
      '<div><label>Amend reason</label><input name="amend_reason"></div></div>' +
      '<button class="ghost" data-act="amend">Amend booking</button>';
  }
  if (canCounter() && b.state === 'returned') {
    controls += '<div class="row"><div><label>Amend from day</label><input type="date" name="amend_from" value="' + esc(b.from_date) + '"></div>' +
      '<div><label>Amend to day</label><input type="date" name="amend_to" value="' + esc(b.to_date) + '"></div>' +
      '<div><label>Amend reason</label><input name="amend_reason"></div></div>' +
      '<button class="ghost" data-act="amend">Amend booking</button>';
  }
  if (canWorkshop() && b.state === 'returned') {
    controls += '<div class="row"><div><label>Write damage description</label><input name="damage_new_description" placeholder="what is wrong"></div>' +
      '<div><label>Write damage cost</label><input name="damage_new_cost"></div>' +
      '<div><label>Write damage photo</label><input type="file" name="damage_new_photo" accept="image/*"></div></div>' +
      '<button data-act="write-damage" data-id="' + esc(b.booking_id) + '">Write damage</button>';
  }
  if (isManager() && b.state === 'returned' && b.late_fee_state === 'assessed') {
    controls += '<div class="row"><div><label>Waiver reason</label><input name="waiver_reason" placeholder="why the late fee is waived"></div></div>' +
      '<button data-act="waive">Waive late fee</button>';
  }
  if (canCounter() && b.state === 'returned') {
    controls += '<button data-act="settle" data-id="' + esc(b.booking_id) + '">Settle deposit</button>';
  }
  if (isManager() && b.state === 'closed' && b.shortfall_state === 'owed') {
    controls += '<div class="row"><div><label>Shortfall action</label><select name="shortfall_action"><option value="paid">paid</option><option value="written_off">written_off</option></select></div>' +
      '<div><label>Shortfall reason</label><input name="shortfall_reason"></div></div>' +
      '<button data-act="shortfall" data-id="' + esc(b.booking_id) + '">Record shortfall</button>';
  }
  if ((isManager() || canCounter()) && b.state === 'closed') {
    controls += '<div class="row"><div><label>Correct field</label><select name="corr_field">' +
      '<option value="daily_price">daily_price</option><option value="from_date">from_date</option><option value="to_date">to_date</option>' +
      '<option value="late_fee_amount">late_fee_amount</option><option value="deposit_amount">deposit_amount</option></select></div>' +
      '<div><label>Correct old value</label><input name="corr_old"></div>' +
      '<div><label>Correct new value</label><input name="corr_new"></div>' +
      '<div><label>Correct reason</label><input name="corr_reason"></div></div>' +
      '<button data-act="correct-hire" data-id="' + esc(b.booking_id) + '">Correct closed hire</button>' +
      '<button class="ghost" data-act="issue-document" data-id="' + esc(b.booking_id) + '" data-type="corrected_return_receipt">Issue corrected document</button>';
  }
  if ((canCounter() || canWorkshop()) && ['handed_out','returned','closed'].includes(b.state)) {
    controls += '<div class="row"><div><label>Condition stage</label><select name="cond_stage"><option value="hand_out">hand_out</option><option value="return">return</option></select></div>' +
      '<div><label>Correct condition text</label><input name="cond_text"></div>' +
      '<div><label>Correct condition photo</label><input type="file" name="cond_photo" accept="image/*"></div>' +
      '<div><label>Correct condition reason</label><input name="cond_reason"></div></div>' +
      '<button class="ghost" data-act="correct-condition" data-id="' + esc(b.booking_id) + '">Correct condition</button>';
  }
  if (canCounter() && b.state === 'handed_out') {
    controls += '<button class="ghost" data-act="issue-document" data-id="' + esc(b.booking_id) + '" data-type="return_receipt">Issue return receipt</button>';
  }
  return '<div class="card" data-booking="' + esc(b.booking_id) + '">' +
    '<h4>Booking ' + esc(b.booking_id.slice(0,8)) + ' · ' + esc(b.customer_name) + ' · tool ' + esc(b.tool_number) + pills + '</h4>' +
    '<div class="muted">' + esc(b.from_date) + ' to ' + esc(b.to_date) + ' · daily price ' + esc(b.daily_price) + ' · deposit ' + esc(b.deposit) +
    ' · hire charge ' + esc(b.hire_charge) + ' (GST ' + esc(b.hire_gst) + ')</div>' +
    '<div class="muted">handed out: ' + esc(b.handed_out_at || 'not yet') + ' · condition: ' + esc(b.hand_out_condition || '') + '</div>' +
    (b.hand_out_photo_ids.length ? '<div class="muted">hand out photos: ' + b.hand_out_photo_ids.map(id => fileLink('/api/files/' + id, esc(id))).join(' ') + '</div>' : '') +
    '<div class="muted">returned on: ' + esc(b.returned_on || 'not yet') + ' · condition: ' + esc(b.return_condition || '') + ' · late days ' + esc(b.late_days) + ' · late fee ' + esc(b.late_fee_amount) + ' (' + esc(b.late_fee_state) + ')' + (b.waiver_reason ? ' waived: ' + esc(b.waiver_reason) : '') + '</div>' +
    (b.return_photo_ids.length ? '<div class="muted">return photos: ' + b.return_photo_ids.map(id => fileLink('/api/files/' + id, esc(id))).join(' ') + '</div>' : '') +
    '<div class="muted">damage ' + esc(b.damage_total) + ' · deposit applied ' + esc(b.deposit_applied) + ' · deposit returned ' + esc(b.deposit_returned) +
    ' · shortfall ' + esc(b.shortfall_owed) + ' (' + esc(b.shortfall_state) + ') · total GST ' + esc(b.total_gst) + '</div>' +
    '<div class="muted">documents: ' + (b.agreement_document_id ? fileLink('/api/documents/' + b.agreement_document_id, 'agreement') : 'no agreement') +
    ' · ' + (b.receipt_document_id ? fileLink('/api/documents/' + b.receipt_document_id, 'return receipt') : 'no receipt') + '</div>' +
    '<div class="charges" data-charges="' + esc(b.booking_id) + '"></div>' +
    '<div class="corrections" data-corrections="' + esc(b.booking_id) + '"></div>' + controls + '<p class="msg" data-own="1"></p></div>';
}

async function loadBookings(){
  const r = await call('GET', '/api/bookings');
  if (!r.ok) return;
  S.bookings = r.data.bookings;
  $('bookings').innerHTML = S.bookings.slice().reverse().map(bookingCard).join('') || '<p class="muted">No bookings yet.</p>';
  for (const b of S.bookings) {
    const r2 = await call('GET', '/api/bookings/' + b.booking_id + '/damage-charges');
    const holder = document.querySelector('[data-charges="' + b.booking_id + '"]');
    if (holder && r2.ok) holder.innerHTML = chargesHtml(b, r2.data.damage_charges);
    const r3 = await call('GET', '/api/bookings/' + b.booking_id + '/corrections');
    const cHolder = document.querySelector('[data-corrections="' + b.booking_id + '"]');
    if (cHolder && r3.ok && r3.data.corrections.length) {
      cHolder.innerHTML = '<div class="muted">Corrections: ' + r3.data.corrections.map(c => esc(c.field_name) + ' ' + esc(c.old_value) + ' → ' + esc(c.new_value) + ' (' + esc(c.reason) + ')').join(' · ') + '</div>';
    } else if (cHolder) { cHolder.innerHTML = ''; }
  }
}

async function loadToday(){
  const r = await call('GET', '/api/operations/today');
  if (!r.ok) return;
  const d = r.data;
  function list(title, items, extra){
    if (!items.length) return '<h3>' + title + '</h3><div class="muted">Nothing.</div>';
    return '<h3>' + title + '</h3>' + items.map(i => '<div class="card"><h4>' + esc(i.tool_number) + ' · ' + esc(i.customer_name) + '</h4>' +
      '<div class="muted">' + esc(i.from_date) + ' to ' + esc(i.to_date) + ' · ' + esc(i.state) + (extra ? ' · ' + esc(extra(i)) : '') + '</div></div>').join('');
  }
  $('today').innerHTML = '<div class="muted">Today in the shop: ' + esc(d.today || '') + '</div>' +
    list('Hand outs due', d.handouts_due) + list('Returns due', d.returns_due) +
    list('Waiting on a decision', d.waiting_decisions, i => i.waiting_on + ' charge(s) waiting') +
    list('Late hires', d.late_hires, i => i.days_late + ' day(s) late, booked to ' + i.booked_to);
}

async function loadStaff(){
  if (!isManager()) return;
  const r = await call('GET', '/api/staff');
  if (!r.ok) return;
  S.staff = r.data.staff;
  $('staff').innerHTML = S.staff.map(s => '<div class="card" data-staff="' + esc(s.staff_id) + '"><h4>' + esc(s.name) +
    '<span class="pill' + (s.state === 'active' ? '' : ' closed') + '">' + esc(s.role) + ' · ' + esc(s.state) + '</span></h4>' +
    '<div class="muted">' + esc(s.email) + '</div>' +
    (s.state === 'active' ? '<div class="row"><div><label>New role</label><select name="role"><option value="counter">counter</option><option value="workshop">workshop</option><option value="manager">manager</option></select></div>' +
      '<div><label>Close reason</label><input name="close_reason" placeholder="why the account is closed"></div></div>' +
      '<button data-act="change-role" data-id="' + esc(s.staff_id) + '">Change role</button>' +
      '<button class="danger" data-act="close-staff" data-id="' + esc(s.staff_id) + '">Close account</button>' : '') +
    '<p class="msg"></p></div>').join('') || '<p class="muted">No staff yet.</p>';
  const pick = $('notify_staff');
  if (pick) pick.innerHTML = '<option value="">Pick a staff member</option>' + S.staff.filter(s => s.state === 'active').map(s => '<option value="' + esc(s.staff_id) + '">' + esc(s.name) + '</option>').join('');
}

async function loadNotifications(){
  if (!isManager()) return;
  const r = await call('GET', '/api/notifications');
  if (!r.ok) return;
  $('notifications').innerHTML = r.data.notifications.map(n => '<div class="card"><h4>' + esc(n.kind) + ' to ' + esc(n.recipient) +
    '<span class="pill' + (n.state === 'sent' ? '' : ' closed') + '">' + esc(n.state) + '</span></h4>' +
    '<div class="muted">' + esc(n.subject) + ' · ' + esc(n.created_at || '') + (n.sent_at ? ' · sent ' + esc(n.sent_at) : '') + (n.error ? ' · ' + esc(n.error) : '') + '</div></div>').join('') || '<p class="muted">No notices yet.</p>';
}

function actionError(el, r){ msg(el, r.data && r.data.detail ? r.data.detail : 'refused', false); }

document.addEventListener('click', async (ev) => {
  const fileAt = ev.target.closest('[data-file]');
  if (fileAt) { ev.preventDefault(); await openFile(fileAt); return; }
  const btn = ev.target.closest('[data-act]');
  if (!btn) return;
  const act = btn.dataset.act;
  const card = btn.closest('.card') || btn.closest('section');
  const msgEl = card ? (card.querySelector('[data-own="1"]') || card.querySelector('.msg')) : null;
  let r;
  if (act === 'switch-shop') {
    r = await call('POST', '/api/shops/select', { shop_id: btn.dataset.id });
    if (r.ok) await refresh(); else actionError(msgEl, r);
    return;
  }
  if (act === 'save-customer') {
    const id = card.dataset.customer;
    r = await call('PATCH', '/api/customers/' + id, { name: field(card,'name'), phone: field(card,'phone'), email: field(card,'email'), reason: field(card,'reason') });
    if (r.ok) { await loadCustomers(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'replace-photo') {
    const id = card.dataset.customer;
    r = await call('POST', '/api/customers/' + id + '/id-photo', formOf(card, ['id_photo']), true);
    if (r.ok) { await loadCustomers(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'remove-customer') {
    r = await call('DELETE', '/api/customers/' + btn.dataset.id);
    if (r.ok) { await loadCustomers(); await loadBookings(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'edit-tool') {
    const id = card.dataset.tool;
    r = await call('PATCH', '/api/tools/' + id, { number: field(card,'number'), daily_price: field(card,'daily_price'), deposit: field(card,'deposit'), reason: field(card,'reason') });
    if (r.ok) { await loadTools(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'tool-photo') {
    const id = card.dataset.tool;
    r = await call('POST', '/api/tools/' + id + '/photo', formOf(card, ['photo']), true);
    if (r.ok) { await loadTools(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'remove-tool') {
    r = await call('DELETE', '/api/tools/' + card.dataset.tool);
    if (r.ok) { await loadTools(); await loadBookings(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'open-repair') {
    r = await call('POST', '/api/tools/' + card.dataset.tool + '/repairs', { reason: field(card,'repair_reason'), started_on: field(card,'started_on') });
    if (r.ok) { await loadTools(); await loadBookings(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'close-repair') {
    const id = card.dataset.tool;
    const tr = await call('GET', '/api/tools/' + id);
    if (!tr.ok || !tr.data.open_repair_id) { actionError(msgEl, { data:{ detail:'this tool has no open repair' } }); return; }
    r = await call('POST', '/api/repairs/' + tr.data.open_repair_id + '/close', { outcome: field(card,'outcome'), closed_on: field(card,'closed_on'), note: field(card,'repair_note') });
    if (r.ok) { await loadTools(); await loadBookings(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'deposit') {
    r = await call('POST', '/api/bookings/' + card.dataset.booking + '/deposit', { amount: field(card,'amount') });
    if (r.ok) { await loadBookings(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'handout') {
    r = await call('POST', '/api/bookings/' + card.dataset.booking + '/hand-out', formOf(card, ['condition','photo']), true);
    if (r.ok) { await loadBookings(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'cancel') {
    r = await call('POST', '/api/bookings/' + btn.dataset.id + '/cancel');
    if (r.ok) { await loadBookings(); await loadTools(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'amend') {
    r = await call('POST', '/api/bookings/' + card.dataset.booking + '/amend', { from_date: field(card,'amend_from'), to_date: field(card,'amend_to'), reason: field(card,'amend_reason') });
    if (r.ok) { await loadBookings(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'return') {
    r = await call('POST', '/api/bookings/' + card.dataset.booking + '/return', formOf(card, ['returned_on','return_condition','return_photo']), true);
    if (r.ok) { await loadBookings(); await loadTools(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'waive') {
    r = await call('POST', '/api/bookings/' + card.dataset.booking + '/late-fee/waive', { reason: field(card,'waiver_reason') });
    if (r.ok) { await loadBookings(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'write-damage') {
    const f = new FormData();
    f.append('description', field(card,'damage_new_description'));
    f.append('cost', field(card,'damage_new_cost'));
    const fileEl = card.querySelector('[name="damage_new_photo"]');
    if (fileEl && fileEl.files[0]) f.append('photo', fileEl.files[0]);
    r = await call('POST', '/api/bookings/' + btn.dataset.id + '/damage-charges', f, true);
    if (r.ok) { await loadBookings(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'approve-damage' || act === 'reject-damage' || act === 'withdraw-damage' || act === 'revise-damage' || act === 'correct-cost') {
    const id = btn.dataset.id;
    const chargeCard = btn.closest('[data-charge]') || card;
    if (act === 'approve-damage') r = await call('POST', '/api/damage-charges/' + id + '/approve', { approved_cost: field(chargeCard,'approved_cost') });
    if (act === 'reject-damage') r = await call('POST', '/api/damage-charges/' + id + '/reject', { reason: field(chargeCard,'reject_reason') });
    if (act === 'withdraw-damage') r = await call('POST', '/api/damage-charges/' + id + '/withdraw', { reason: field(chargeCard,'withdraw_reason') });
    if (act === 'revise-damage') {
      const f = new FormData();
      f.append('description', field(chargeCard,'damage_description'));
      f.append('cost', field(chargeCard,'damage_cost'));
      const pf = chargeCard.querySelector('[name="damage_photo"]');
      if (pf && pf.files[0]) f.append('photo', pf.files[0]);
      r = await call('POST', '/api/damage-charges/' + id + '/revise', f, true);
    }
    if (act === 'correct-cost') r = await call('POST', '/api/damage-charges/' + id + '/correct-cost', { old_cost: field(chargeCard,'old_cost'), new_cost: field(chargeCard,'new_cost'), reason: field(chargeCard,'cost_reason') });
    if (r.ok) { await loadBookings(); } else actionError(chargeCard.querySelector('.msg') || msgEl, r);
    return;
  }
  if (act === 'settle') {
    r = await call('POST', '/api/bookings/' + btn.dataset.id + '/settle');
    if (r.ok) { await loadBookings(); await loadTools(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'shortfall') {
    r = await call('POST', '/api/bookings/' + btn.dataset.id + '/shortfall', { action: field(card,'shortfall_action'), reason: field(card,'shortfall_reason') });
    if (r.ok) { await loadBookings(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'correct-hire') {
    r = await call('POST', '/api/bookings/' + btn.dataset.id + '/corrections', { field_name: field(card,'corr_field'), old_value: field(card,'corr_old'), new_value: field(card,'corr_new'), reason: field(card,'corr_reason') });
    if (r.ok) { await loadBookings(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'issue-document') {
    r = await call('POST', '/api/bookings/' + btn.dataset.id + '/documents', { document_type: btn.dataset.type });
    if (r.ok) { await loadBookings(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'correct-condition') {
    const f = new FormData();
    f.append('stage', field(card,'cond_stage'));
    f.append('condition', field(card,'cond_text'));
    f.append('reason', field(card,'cond_reason'));
    const pf = card.querySelector('[name="cond_photo"]');
    if (pf && pf.files[0]) f.append('photo', pf.files[0]);
    r = await call('PATCH', '/api/bookings/' + btn.dataset.id + '/condition', f, true);
    if (r.ok) { await loadBookings(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'change-role') {
    r = await call('POST', '/api/staff/' + btn.dataset.id + '/role', { role: field(card,'role') });
    if (r.ok) { await loadStaff(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'close-staff') {
    r = await call('POST', '/api/staff/' + btn.dataset.id + '/close', { reason: field(card,'close_reason') });
    if (r.ok) { await loadStaff(); } else actionError(msgEl, r);
    return;
  }
});

async function doAction(act){
  const msgEl = $('msg-' + act);
  let r;
  if (act === 'signin') {
    r = await call('POST', '/api/auth/login', { email: $('signin_email').value, password: $('signin_password').value, device: 'browser' });
    if (!r.ok) { actionError(msgEl, r); return; }
    S.token = r.data.access_token; sessionStorage.setItem('hd_token', S.token);
    msg(msgEl, 'Signed in.', true);
    await refresh();
    return;
  }
  if (act === 'open-shop-bootstrap') {
    r = await call('POST', '/api/install/bootstrap', { shop_name: $('boot_shop').value, admin_name: $('boot_name').value, email: $('boot_email').value, password: $('boot_password').value, setup_code: $('boot_code').value });
    if (!r.ok) { actionError(msgEl, r); return; }
    msg(msgEl, 'Shop opened. Sign in with your e-mail and password.', true);
    $('signin_email').value = $('boot_email').value;
    return;
  }
  if (act === 'reset-password') {
    r = await call('POST', '/api/auth/reset', { token: $('reset_token').value, new_password: $('reset_password').value });
    if (!r.ok) { actionError(msgEl, r); return; }
    msg(msgEl, 'Password changed. Sign in with it.', true);
    return;
  }
  if (act === 'forgot') {
    r = await call('POST', '/api/auth/forgot', { email: $('signin_email').value });
    if (!r.ok) { actionError(msgEl, r); return; }
    msg(msgEl, r.data.message, true);
    return;
  }
  if (act === 'signout') {
    await call('POST', '/api/auth/logout');
    S.token = null; sessionStorage.removeItem('hd_token'); S.me = null;
    showSignIn();
    return;
  }
  if (act === 'add-customer') {
    const f = new FormData();
    f.append('name', $('cust_name').value); f.append('phone', $('cust_phone').value); f.append('email', $('cust_email').value);
    const pf = $('cust_photo'); if (pf.files[0]) f.append('id_photo', pf.files[0]);
    r = await call('POST', '/api/customers', f, true);
    if (r.ok) { $('cust_name').value=''; $('cust_phone').value=''; $('cust_email').value=''; await loadCustomers(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'add-tool') {
    r = await call('POST', '/api/tools', { number: $('tool_number').value, daily_price: $('tool_price').value, deposit: $('tool_deposit').value });
    if (r.ok) { $('tool_number').value=''; $('tool_price').value=''; $('tool_deposit').value=''; await loadTools(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'book') {
    r = await call('POST', '/api/bookings', { customer_id: $('book_customer').value, tool_id: $('book_tool').value, from_date: $('book_from').value, to_date: $('book_to').value });
    if (r.ok) { await loadBookings(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'add-staff') {
    r = await call('POST', '/api/staff', { name: $('staff_name').value, email: $('staff_email').value, password: $('staff_password').value, role: $('staff_role').value });
    if (r.ok) { $('staff_name').value=''; $('staff_email').value=''; $('staff_password').value=''; await loadStaff(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'open-shop') {
    r = await call('POST', '/api/shops', { name: $('shop_name').value });
    if (r.ok) { $('shop_name').value=''; await refresh(); } else actionError(msgEl, r);
    return;
  }
  if (act === 'run-report') {
    r = await call('GET', '/api/reports/monthly?within_month=' + encodeURIComponent($('report_month').value));
    if (!r.ok) { actionError(msgEl, r); return; }
    $('report').innerHTML = '<div class="card"><h4>Monthly report ' + esc(r.data.month) + '</h4>' +
      '<div class="muted">' + esc(r.data.row_count) + ' hire(s)</div>' +
      '<div>' + fileLink('/api/files/' + r.data.xlsx_file_id, 'Download XLSX') + ' · ' +
      fileLink('/api/files/' + r.data.csv_file_id, 'Download CSV') + '</div></div>';
    msg(msgEl, 'Report ready.', true);
    return;
  }
  if (act === 'find-free') {
    r = await call('GET', '/api/tools/free?from_date=' + encodeURIComponent($('free_from').value) + '&to_date=' + encodeURIComponent($('free_to').value));
    if (!r.ok) { actionError(msgEl, r); return; }
    $('free').innerHTML = r.data.tools.map(t => '<div class="card"><h4>Tool ' + esc(t.number) + '</h4><div class="muted">' + esc(t.daily_price) + ' a day · deposit ' + esc(t.deposit) + '</div></div>').join('') || '<p class="muted">No tool is free on every day of that range.</p>';
    msg(msgEl, r.data.tools.length + ' tool(s) free.', true);
    return;
  }
  if (act === 'send-message') {
    r = await call('POST', '/api/notifications/send', { staff_id: $('notify_staff').value, kind: $('notify_kind').value });
    if (r.ok) { await loadNotifications(); msg(msgEl, 'Notice is ' + r.data.status + '.', true); } else actionError(msgEl, r);
    return;
  }
  if (act === 'load-audit') {
    r = await call('GET', '/api/audit');
    if (!r.ok) { actionError(msgEl, r); return; }
    $('audit').innerHTML = r.data.events.map(e => '<div class="card"><h4>' + esc(e.action) + '</h4><div class="muted">' + esc(e.happened_at || '') + ' · by ' + esc(e.principal_id) + ' · ' + esc(e.resource_type || '') + ' ' + esc(e.resource_id || '') + ' · #' + esc(e.number) + '</div></div>').join('') || '<p class="muted">The trail is empty.</p>';
    msg(msgEl, r.data.count + ' of ' + r.data.total + ' entries.', true);
    return;
  }
  if (act === 'verify-audit') {
    r = await call('GET', '/api/audit/verify');
    if (r.ok) msg(msgEl, 'Verified: ' + r.data.verified + ' (' + r.data.records_walked + ' entries walked, ' + r.data.violations.length + ' violations)', true);
    else actionError(msgEl, r);
    return;
  }
  if (act === 'ask') {
    r = await call('POST', '/api/chat', { question: $('chat_question').value });
    if (!r.ok) { actionError(msgEl, r); return; }
    const cites = (r.data.citations || []).map(c => '<li>' + esc(c.label || c.id) + '</li>').join('');
    const sugg = (r.data.suggestions || []).map(s => '<li>' + esc(s) + '</li>').join('');
    $('chat').innerHTML = '<div class="card"><h4>' + (r.data.known ? 'Answer' : 'I do not know') + '</h4><div>' + esc(r.data.answer) + '</div>' +
      (cites ? '<div class="muted">Sources:</div><ul>' + cites + '</ul>' : '') +
      (sugg ? '<div class="muted">You can ask:</div><ul>' + sugg + '</ul>' : '') + '</div>';
    msg(msgEl, r.data.known ? 'Answered from the records.' : 'No answer in the records.', r.data.known);
    return;
  }
  if (act === 'refresh') { await refresh(); msg(msgEl, 'Reloaded.', true); return; }
}

window.addEventListener('DOMContentLoaded', async () => {
  if (S.token) { await refresh(); } else { showSignIn(); }
});
"""

HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>HireDesk</title>
<style>__STYLE__</style>
</head>
<body>
<header>
  <h1>HireDesk</h1>
  <span class="who" id="signin-info"></span>
  <span style="flex:1"></span>
  <button class="ghost hide" id="btn-refresh-hdr" data-act="refresh" onclick="doAction('refresh')">Reload</button>
  <button class="ghost hide" id="btn-signout" onclick="doAction('signout')">Sign out</button>
</header>
<main>
  <section id="sec-signin">
    <h2>Sign in</h2>
    <div class="row">
      <div><label for="signin_email">Sign-in e-mail</label><input id="signin_email" name="signin_email" type="email" autocomplete="username"></div>
      <div><label for="signin_password">Sign-in password</label><input id="signin_password" name="signin_password" type="password" autocomplete="current-password"></div>
    </div>
    <button onclick="doAction('signin')">Sign in</button>
    <button class="ghost" onclick="doAction('forgot')">Forgot password</button>
    <p class="msg" id="msg-forgot"></p>
    <p class="msg" id="msg-signin"></p>
    <h3>Reset password</h3>
    <div class="row">
      <div><label for="reset_token">Reset token</label><input id="reset_token" name="reset_token"></div>
      <div><label for="reset_password">Reset new password</label><input id="reset_password" name="reset_password" type="password"></div>
    </div>
    <button class="ghost" onclick="doAction('reset-password')">Reset password</button>
    <p class="msg" id="msg-reset-password"></p>
  </section>

  <section id="sec-boot">
    <h2>Open a shop</h2>
    <p class="muted">The first shop of the installation is opened with the e-mail and setup code the operator set.</p>
    <div class="row">
      <div><label for="boot_shop">Shop name</label><input id="boot_shop" name="boot_shop"></div>
      <div><label for="boot_name">Your name</label><input id="boot_name" name="boot_name"></div>
      <div><label for="boot_email">Your e-mail</label><input id="boot_email" name="boot_email" type="email"></div>
      <div><label for="boot_password">Password</label><input id="boot_password" name="boot_password" type="password"></div>
      <div><label for="boot_code">Setup code</label><input id="boot_code" name="boot_code"></div>
    </div>
    <button onclick="doAction('open-shop-bootstrap')">Open shop</button>
    <p class="msg" id="msg-open-shop-bootstrap"></p>
  </section>

  <nav class="tabs hide" id="nav">
    <a href="#card-today">Today</a><a href="#card-customers">Customers</a><a href="#card-tools">Tools</a>
    <a href="#card-bookings">Bookings</a><a href="#card-report">Monthly report</a><a href="#card-chat">Ask</a>
    <a href="#card-staff">Staff</a><a href="#card-notify">Notifications</a><a href="#card-audit">Audit</a><a href="#card-shops">Shops</a>
  </nav>

  <div id="sec-app" class="hide">
    <section id="card-today">
      <h2>Today</h2>
      <button class="ghost" onclick="doAction('refresh')">Reload</button>
      <div id="today"></div>
      <h3>Free tools for given dates</h3>
      <div class="row">
        <div><label for="free_from">Free from day</label><input id="free_from" name="free_from" type="date"></div>
        <div><label for="free_to">Free to day</label><input id="free_to" name="free_to" type="date"></div>
      </div>
      <button onclick="doAction('find-free')">Find free tools</button>
      <p class="msg" id="msg-find-free"></p>
      <div id="free"></div>
    </section>

    <section id="card-customers" class="hide">
      <h2>Customers</h2>
      <div id="add-customer">
        <h3>Add customer</h3>
        <div class="row">
          <div><label for="cust_name">Customer name</label><input id="cust_name" name="cust_name"></div>
          <div><label for="cust_phone">Customer phone</label><input id="cust_phone" name="cust_phone"></div>
          <div><label for="cust_email">Customer e-mail</label><input id="cust_email" name="cust_email" type="email"></div>
          <div><label for="cust_photo">ID photo</label><input id="cust_photo" name="id_photo" type="file" accept="image/*,.pdf"></div>
        </div>
        <button id="btn-add-customer" onclick="doAction('add-customer')">Add customer</button>
        <p class="msg" id="msg-add-customer"></p>
      </div>
      <div id="customers"></div>
    </section>

    <section id="card-tools" class="hide">
      <h2>Tools</h2>
      <div id="add-tool">
        <h3>Add tool</h3>
        <div class="row">
          <div><label for="tool_number">Tool number</label><input id="tool_number" name="tool_number"></div>
          <div><label for="tool_price">Daily price</label><input id="tool_price" name="tool_price" placeholder="45.00"></div>
          <div><label for="tool_deposit">Deposit</label><input id="tool_deposit" name="tool_deposit" placeholder="100.00"></div>
        </div>
        <button id="btn-add-tool" onclick="doAction('add-tool')">Add tool</button>
        <p class="msg" id="msg-add-tool"></p>
      </div>
      <div id="tools"></div>
    </section>

    <section id="card-bookings" class="hide">
      <h2>Bookings</h2>
      <p class="muted">Money is recorded, not moved: HireDesk keeps the figures of each deposit, late fee and damage charge. Cash is taken and given back at the counter.</p>
      <div id="book-panel">
        <h3>Book tool</h3>
        <div class="row">
          <div><label for="book_customer">Customer</label><select id="book_customer" name="book_customer"></select></div>
          <div><label for="book_tool">Tool</label><select id="book_tool" name="book_tool"></select></div>
          <div><label for="book_from">Book from day</label><input id="book_from" name="book_from" type="date"></div>
          <div><label for="book_to">Book to day</label><input id="book_to" name="book_to" type="date"></div>
        </div>
        <button id="btn-book" onclick="doAction('book')">Book tool</button>
        <p class="msg" id="msg-book"></p>
      </div>
      <div id="bookings"></div>
    </section>

    <section id="card-report" class="hide">
      <h2>Monthly report</h2>
      <p class="muted">Money is recorded, not moved: the report lists the figures kept on the shop's hires; it takes and pays nothing.</p>
      <div class="row"><div><label for="report_month">Month of</label><input id="report_month" name="report_month" type="date"></div></div>
      <button onclick="doAction('run-report')">Run monthly report</button>
      <p class="msg" id="msg-run-report"></p>
      <div id="report"></div>
    </section>

    <section id="card-chat" class="hide">
      <h2>Ask the shop assistant</h2>
      <label for="chat_question">Question</label>
      <input id="chat_question" name="chat_question" placeholder="Where is tool HD-001 and who has it?">
      <button onclick="doAction('ask')">Ask</button>
      <p class="msg" id="msg-ask"></p>
      <div id="chat"></div>
    </section>

    <section id="card-staff" class="hide">
      <h2>Staff</h2>
      <h3>Add staff</h3>
      <div class="row">
        <div><label for="staff_name">Staff name</label><input id="staff_name" name="staff_name"></div>
        <div><label for="staff_email">Staff e-mail</label><input id="staff_email" name="staff_email" type="email"></div>
        <div><label for="staff_password">Staff password</label><input id="staff_password" name="staff_password" type="password"></div>
        <div><label for="staff_role">Staff role</label><select id="staff_role" name="staff_role"><option value="counter">counter</option><option value="workshop">workshop</option><option value="manager">manager</option></select></div>
      </div>
      <button onclick="doAction('add-staff')">Add staff</button>
      <p class="msg" id="msg-add-staff"></p>
      <div id="staff"></div>
    </section>

    <section id="card-notify" class="hide">
      <h2>Notifications</h2>
      <div class="row">
        <div><label for="notify_staff">Staff member</label><select id="notify_staff" name="notify_staff"></select></div>
        <div><label for="notify_kind">Message kind</label><select id="notify_kind" name="notify_kind"><option value="test_message">test_message</option><option value="account_notice">account_notice</option><option value="damage_approval_reminder">damage_approval_reminder</option></select></div>
      </div>
      <button onclick="doAction('send-message')">Send message</button>
      <p class="msg" id="msg-send-message"></p>
      <div id="notifications"></div>
    </section>

    <section id="card-audit" class="hide">
      <h2>Audit trail</h2>
      <button onclick="doAction('load-audit')">Show audit</button>
      <button class="ghost" onclick="doAction('verify-audit')">Verify audit</button>
      <p class="msg" id="msg-load-audit"></p>
      <p class="msg" id="msg-verify-audit"></p>
      <div id="audit"></div>
    </section>

    <section id="card-shops" class="hide">
      <h2>Shops</h2>
      <div class="row"><div><label for="shop_name">New shop name</label><input id="shop_name" name="shop_name"></div></div>
      <button onclick="doAction('open-shop')">Open another shop</button>
      <p class="msg" id="msg-open-shop"></p>
      <div id="shops"></div>
    </section>
  </div>
</main>
<script>__SCRIPT__</script>
</body>
</html>
"""


@router.get("/", response_class=HTMLResponse)
async def get_page():
    return HTMLResponse(HTML.replace("__STYLE__", STYLE).replace("__SCRIPT__", SCRIPT))
