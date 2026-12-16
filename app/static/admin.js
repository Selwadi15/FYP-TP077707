// The admin page. Plain DOM, no build step. All text from the server goes through textContent.
// It is not part of the Kenali app shell (app/shell.py), so the service worker never caches it.
import { apiFetch, loadSession, setCsrf, validEmail } from "./js/api.js";

const main = document.getElementById("main");
const tabsBar = document.getElementById("tabs");
const who = document.getElementById("who");
const live = document.getElementById("live");
const T = {
  tabs: { accounts: "Accounts", scans: "Scans", alerts: "Alerts", audit: "Audit log", model: "Model" },
  sessionEnded: "Your session has ended. Please sign in again.",
  failed: "That did not work. Please try again.",
};

function el(tag, text, attrs, cls) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = text;
  if (cls) node.className = cls;
  if (attrs) Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, v));
  return node;
}
const clear = (node) => { while (node.firstChild) node.removeChild(node.firstChild); };
const when = (iso) => (iso ? new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "");
const say = (text) => { live.textContent = text; };
let myId = null;                                  // the id of the signed in admin, so the page does not offer changes to it

async function call(url, options) {
  let resp;
  try { resp = await apiFetch(url, options); } catch (e) { return { ok: false, status: 0, data: null }; }
  let data = null;
  try { data = await resp.json(); } catch (e) { /* not JSON */ }
  if (resp.status === 401) { start(T.sessionEnded); }
  return { ok: resp.ok, status: resp.status, data };
}

// A password box with a button that shows or hides what is typed.
function passwordBox(input) {
  const row = el("div", null, null, "password-row");
  const toggle = el("button", "Show password", { type: "button", "aria-pressed": "false", "aria-controls": input.id }, "btn small plain");
  toggle.addEventListener("click", () => {
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    toggle.textContent = show ? "Hide password" : "Show password";
    toggle.setAttribute("aria-pressed", String(show));
  });
  row.append(input, toggle);
  return row;
}

function field(id, label, control) {
  const wrap = el("div", null, null, "field");
  wrap.append(el("label", label, { for: id }), control);
  return wrap;
}

// sign in
function showSignIn(note) {
  tabsBar.hidden = true;
  who.textContent = "";
  clear(main);
  const form = el("form", null, null, "card");
  form.appendChild(el("h2", "Sign in"));
  const email = el("input", null, { id: "email", type: "email", required: "", autocomplete: "username" });
  const password = el("input", null, { id: "password", type: "password", required: "", autocomplete: "current-password" });
  const msg = el("p", note || "", { role: "status" }, note ? "error" : "note");
  const go = el("button", "Sign in", { type: "submit" }, "btn");
  form.append(field("email", "Email", email), field("password", "Password", passwordBox(password)), go, msg);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!validEmail(email.value)) { msg.className = "error"; msg.textContent = "Please enter an email like name@example.org."; return; }
    go.disabled = true;
    const r = await call("/api/auth/login", { json: { email: email.value, password: password.value } });
    go.disabled = false;
    if (r.ok && r.data && r.data.user) { setCsrf(r.data.csrf); route(r.data.user); return; }
    msg.className = "error";
    msg.textContent = r.status === 401 ? "Wrong email or password." : r.status === 429 ? "Too many attempts. Please wait a few minutes." : T.failed;
    if (r.status === 403) loadSession();
  });
  main.appendChild(form);
  email.focus();
}

function showChangePassword() {
  tabsBar.hidden = true;
  clear(main);
  const form = el("form", null, null, "card");
  form.appendChild(el("h2", "Choose a new password"));
  const current = el("input", null, { id: "cur", type: "password", required: "", autocomplete: "current-password" });
  const next = el("input", null, { id: "new", type: "password", required: "", minlength: "10", autocomplete: "new-password" });
  const msg = el("p", "At least 10 characters.", { role: "status" }, "note");
  const go = el("button", "Save new password", { type: "submit" }, "btn");
  form.append(field("cur", "Current password", passwordBox(current)), field("new", "New password", passwordBox(next)), go, msg);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const r = await call("/api/auth/password", { json: { current_password: current.value, new_password: next.value } });
    if (r.ok) { start(); return; }
    msg.className = "error";
    msg.textContent = "The current password is wrong, or the new one is too short or the same.";
  });
  main.appendChild(form);
}

// the sections
let current = "accounts";

function showApp(user) {
  who.textContent = user.name + " (" + user.email + ") ";
  const out = el("button", "Sign out", { type: "button" }, "btn small plain");
  out.addEventListener("click", async () => {
    const r = await call("/api/auth/logout", { method: "POST" });
    if (r.data) setCsrf(r.data.csrf);
    window.location.assign("/");                 // the session is gone, so the app opens signed out
  });
  who.appendChild(out);
  clear(tabsBar);
  Object.entries(T.tabs).forEach(([key, label]) => {
    const b = el("button", label, { type: "button" });
    b.addEventListener("click", () => { current = key; draw(); });
    b.dataset.key = key;
    tabsBar.appendChild(b);
  });
  tabsBar.hidden = false;
  draw();
}

function draw() {
  tabsBar.querySelectorAll("button").forEach((b) => {
    if (b.dataset.key === current) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
  });
  clear(main);
  const title = el("h2", T.tabs[current], { tabindex: "-1" });
  main.appendChild(title);
  ({ accounts: showAccounts, scans: showScans, alerts: showAlerts, audit: showAudit, model: showModel })[current]();
  say(T.tabs[current]);
}

function table(heads, rows) {
  const t = el("table");
  const hr = el("tr");
  heads.forEach((h) => hr.appendChild(el("th", h, { scope: "col" })));
  t.appendChild(el("thead")).appendChild(hr);
  const body = el("tbody");
  rows.forEach((cells) => {
    const tr = el("tr");
    cells.forEach((c) => {
      const td = el("td");
      if (c instanceof Node) td.appendChild(c); else td.textContent = c === null || c === undefined ? "" : String(c);
      tr.appendChild(td);
    });
    body.appendChild(tr);
  });
  t.appendChild(body);
  const wrap = el("div", null, null, "scroll");
  wrap.appendChild(t);
  return wrap;
}

function badge(status) { return el("span", status, null, "badge " + status); }

// accounts: pending first, with approve, reject, deactivate, reactivate, reset password and change role
async function showAccounts() {
  const box = el("div");
  const filter = el("select", null, { id: "status", "aria-label": "Status" });
  [["", "All"], ["pending", "Pending"], ["approved", "Approved"], ["rejected", "Rejected"], ["deactivated", "Deactivated"]]
    .forEach(([v, l]) => filter.appendChild(el("option", l, { value: v })));
  const filters = el("div", null, null, "filters");
  filters.appendChild(field("status", "Show", filter));
  const area = el("div");
  const note = el("div", null, { role: "status" });
  box.append(filters, note, area);
  main.appendChild(box);

  async function load() {
    const q = filter.value ? "?status=" + filter.value : "";
    const r = await call("/api/admin/users" + q);
    clear(area);
    if (!r.ok) { area.appendChild(el("p", T.failed, null, "error")); return; }
    if (!r.data.rows.length) { area.appendChild(el("p", "No accounts.", null, "note")); return; }
    area.appendChild(table(["Name", "Email", "Role", "Organisation", "Status", "Created", "Actions"],
      r.data.rows.map((u) => [u.name, u.email, u.role + (u.organisation_type ? " (" + u.organisation_type + ")" : ""),
        u.organisation, badge(u.status), when(u.created_at), actions(u)])));
  }

  function act(label, url, cls, after) {
    const b = el("button", label, { type: "button" }, "btn small " + (cls || ""));
    b.addEventListener("click", async () => {
      b.disabled = true;
      const r = await call(url, { method: "POST" });
      note.className = r.ok ? "note" : "error";
      note.textContent = r.ok ? (after ? after(r.data) : "Done.") : T.failed;
      say(note.textContent);
      if (r.ok) await load(); else b.disabled = false;
    });
    return b;
  }

  function actions(u) {
    const cell = el("div", null, null, "actions");
    const base = "/api/admin/users/" + u.id + "/";
    if (u.role === "admin") {
      cell.appendChild(el("span", "Admin account", null, "note"));
      if (u.id !== myId) cell.appendChild(adminControl(u, base, false));
      return cell;
    }
    if (u.status === "pending" || u.status === "rejected") cell.appendChild(act("Approve", base + "approve", "", (d) => "Approved. " + d.alerts_given + " earlier alerts given."));
    if (u.status === "pending") cell.appendChild(act("Reject", base + "reject", "danger"));
    if (u.status === "approved") cell.appendChild(act("Deactivate", base + "deactivate", "danger"));
    if (u.status === "deactivated") cell.appendChild(act("Reactivate", base + "reactivate"));
    const reset = el("button", "Reset password", { type: "button" }, "btn small plain");
    reset.addEventListener("click", async () => {
      if (!window.confirm("Set a temporary password for " + u.email + "? Their old password stops working.")) return;
      const r = await call(base + "reset-password", { method: "POST" });
      clear(note);
      note.className = r.ok ? "card" : "error";
      if (r.ok) {
        note.append(el("p", "Temporary password for " + u.email + ". It is shown only now. Give it to the person; they must change it when they sign in."),
          el("p", r.data.temporary_password, null, "temp"));
      } else {
        note.textContent = T.failed;
      }
    });
    cell.appendChild(reset);
    cell.appendChild(roleControl(u, base));
    if (u.status === "approved") cell.appendChild(adminControl(u, base, true));
    return cell;
  }

  // Make admin / Remove admin. The admin has to type the email of the account before the button works.
  function adminControl(u, base, makeAdmin) {
    const wrap = el("span", null, null, "role-change");
    const open = el("button", makeAdmin ? "Make admin" : "Remove admin", { type: "button" }, "btn small " + (makeAdmin ? "plain" : "danger"));
    open.addEventListener("click", () => {
      open.hidden = true;
      const box = el("div", null, null, "admin-confirm");
      const typed = el("input", null, { type: "text", autocomplete: "off", "aria-label": "Type " + u.email + " to confirm" });
      typed.placeholder = u.email;
      const go = el("button", makeAdmin ? "Confirm make admin" : "Confirm remove admin", { type: "button" }, "btn small " + (makeAdmin ? "" : "danger"));
      const cancel = el("button", "Cancel", { type: "button" }, "btn small plain");
      go.disabled = true;
      typed.addEventListener("input", () => { go.disabled = typed.value.trim().toLowerCase() !== u.email.toLowerCase(); });
      cancel.addEventListener("click", () => { box.remove(); open.hidden = false; });
      go.addEventListener("click", async () => {
        go.disabled = true;
        const r = await call(base + "admin", { json: { make_admin: makeAdmin, confirm_email: typed.value } });
        note.className = r.ok ? "note" : "error";
        note.textContent = r.ok ? (makeAdmin ? u.email + " is now an admin." : u.email + " is no longer an admin.") : T.failed;
        say(note.textContent);
        if (r.ok) await load(); else go.disabled = false;
      });
      box.append(el("span", "Type " + u.email + " to confirm."), typed, go, cancel);
      wrap.appendChild(box);
      typed.focus();
    });
    wrap.appendChild(open);
    return wrap;
  }

  // Change role: visitor (hiker), contact or reviewer. A contact needs an organisation type. The admin role is not offered.
  function roleControl(u, base) {
    const wrap = el("span", null, null, "role-change");
    const role = el("select", null, { "aria-label": "New role for " + u.email });
    [["hiker", "Visitor"], ["contact", "Contact"], ["reviewer", "Reviewer"]].forEach(([v, l]) => {
      const o = el("option", l, { value: v });
      if (v === u.role) o.selected = true;
      role.appendChild(o);
    });
    const type = el("select", null, { "aria-label": "Organisation type for " + u.email });
    [["", "Type"], ["scientist", "Scientist"], ["ngo", "NGO"], ["vet", "Vet"], ["ranger", "Ranger"]]
      .forEach(([v, l]) => type.appendChild(el("option", l, { value: v })));
    type.value = u.organisation_type || "";
    const sync = () => { type.hidden = role.value === "hiker"; };
    role.addEventListener("change", sync);
    sync();
    const go = el("button", "Change role", { type: "button" }, "btn small plain");
    go.addEventListener("click", async () => {
      const body = { role: role.value };
      if (role.value !== "hiker" && type.value) body.organisation_type = type.value;
      if (role.value === "contact" && !type.value) { note.className = "error"; note.textContent = "Choose an organisation type for a contact."; return; }
      if (role.value === u.role && (role.value === "hiker" || type.value === (u.organisation_type || ""))) { note.className = "note"; note.textContent = "That is already the role."; return; }
      const extra = role.value === "contact" && u.role !== "contact" ? " The account will be pending until you approve it." : "";
      if (!window.confirm("Change the role of " + u.email + " from " + u.role + " to " + role.value + "?" + extra)) return;
      go.disabled = true;
      const r = await call(base + "role", { json: body });
      note.className = r.ok ? "note" : "error";
      note.textContent = r.ok ? "Role changed to " + r.data.role + (r.data.status === "pending" ? ". The account is pending: approve it to give alerts." : ".") : T.failed;
      say(note.textContent);
      if (r.ok) await load(); else go.disabled = false;
    });
    wrap.append(role, type, go);
    return wrap;
  }

  filter.value = "";
  filter.addEventListener("change", load);
  await load();
}

// scans, alerts and the audit log share a filter bar and a pager
function listing(kind, columns, makeRow, fields) {
  const filters = el("div", null, null, "filters");
  const controls = {};
  fields.forEach((f) => {
    const c = f.options ? el("select", null, { id: "f-" + f.name }) : el("input", null, { id: "f-" + f.name, type: f.type || "text" });
    if (f.options) f.options.forEach(([v, l]) => c.appendChild(el("option", l, { value: v })));
    controls[f.name] = c;
    filters.appendChild(field("f-" + f.name, f.label, c));
  });
  const apply = el("button", "Apply", { type: "button" }, "btn");
  filters.appendChild(apply);
  const area = el("div");
  const pager = el("div", null, null, "pager");
  main.append(filters, area, pager);
  let page = 1;

  async function load() {
    const q = new URLSearchParams({ page: String(page) });
    Object.entries(controls).forEach(([k, c]) => { if (c.value) q.set(k, c.value); });
    const r = await call("/api/admin/" + kind + "?" + q.toString());
    clear(area);
    clear(pager);
    if (!r.ok) { area.appendChild(el("p", r.status === 400 ? "Check the dates, they must look like 2026-12-31." : T.failed, null, "error")); return; }
    if (!r.data.rows.length) { area.appendChild(el("p", "Nothing found.", null, "note")); return; }
    area.appendChild(table(columns, r.data.rows.map(makeRow)));
    const prev = el("button", "Previous", { type: "button" }, "btn small plain");
    const next = el("button", "Next", { type: "button" }, "btn small plain");
    prev.disabled = page <= 1;
    next.disabled = !r.data.more;
    prev.addEventListener("click", () => { page -= 1; load(); });
    next.addEventListener("click", () => { page += 1; load(); });
    pager.append(prev, el("span", "Page " + page, null, "note"), next);
    say(r.data.rows.length + " rows");
  }
  apply.addEventListener("click", () => { page = 1; load(); });
  return { load, controls };
}

let filterValues = null;                       // species and audit actions, read once
async function filters() {
  if (!filterValues) {
    const r = await call("/api/admin/filters");
    filterValues = r.ok ? r.data : { species: [], actions: [] };
  }
  return filterValues;
}

const speciesOptions = (f) => [["", "All species"]].concat(f.species.map((s) => [s.scientific_name, (s.common_name || s.scientific_name)]));
const dateFields = [{ name: "from", label: "From", type: "date" }, { name: "to", label: "To", type: "date" }];

// a button that fetches the exact place of one scan; every call is written to the audit log
function exactButton(scanId, gpsApproved, alerts) {
  if (!gpsApproved || !alerts) return el("span", gpsApproved ? "" : "not shared", null, "note");
  const holder = el("span");
  const b = el("button", "Show exact", { type: "button" }, "btn small plain");
  b.addEventListener("click", async () => {
    b.disabled = true;
    const r = await call("/api/admin/locations", { json: { scan_ids: [scanId] } });
    const p = r.ok && r.data.locations[String(scanId)];
    clear(holder);
    holder.appendChild(p ? el("span", p.lat.toFixed(5) + ", " + p.lon.toFixed(5), null, "num") : el("span", r.ok ? "none" : T.failed, null, "note"));
  });
  holder.appendChild(b);
  return holder;
}

async function showScans() {
  const f = await filters();
  const l = listing("scans", ["Scan", "Time", "Species", "Status", "Confidence", "Alerts", "Duplicate of", "Masked place", "Exact place"],
    (s) => [s.id, when(s.created_at), (s.common_name || s.species || "unknown"), s.status, Math.round(s.confidence * 100) + "%", s.alerts,
      s.duplicate_of || "", s.masked ? s.masked.lat.toFixed(2) + ", " + s.masked.lon.toFixed(2) : "none", exactButton(s.id, s.gps_approved, s.alerts)],
    [{ name: "species", label: "Species", options: speciesOptions(f) },
      { name: "status", label: "Status", options: [["", "All"], ["confirmed", "Confirmed"], ["unconfirmed", "Unconfirmed"]] }, ...dateFields]);
  await l.load();
}

async function showAlerts() {
  const f = await filters();
  const l = listing("alerts", ["Alert", "Time", "Species", "Contact", "Confidence", "Seen", "Exact place"],
    (a) => [a.id, when(a.created_at), (a.common_name || a.species || "unknown"), a.contact + (a.organisation ? ", " + a.organisation : ""),
      Math.round(a.confidence * 100) + "%", a.acknowledged_at ? when(a.acknowledged_at) : "new", exactButton(a.scan_id, a.gps_approved, 1)],
    [{ name: "species", label: "Species", options: speciesOptions(f) },
      { name: "status", label: "Status", options: [["", "All"], ["new", "New"], ["seen", "Seen"]] }, ...dateFields]);
  await l.load();
}

async function showAudit() {
  const f = await filters();
  const l = listing("audit", ["Time", "Who", "Action", "About", "Detail"],
    (a) => [when(a.time), a.actor || "nobody signed in", a.action, a.target, a.detail],
    [{ name: "action", label: "Action", options: [["", "All"]].concat(f.actions.map((x) => [x, x])) }]);
  await l.load();
}

async function showModel() {
  const r = await call("/api/admin/model");
  if (!r.ok) { main.appendChild(el("p", T.failed, null, "error")); return; }
  const m = r.data;
  const list = el("dl");
  [["Model", m.model_version], ["Architecture", m.architecture], ["Species the model knows", m.species_count],
    ["Temperature (calibration)", m.temperature], ["Confidence threshold", m.threshold], ["Fitted from run", m.source_run],
    ["Splits file", m.splits_file], ["Statuses that send an alert", m.alert_statuses.join(", ")],
    ["Public map grid (degrees)", m.mask_degrees], ["Duplicate window (minutes)", m.duplicate_window_minutes],
    ["Duplicate radius (km)", m.duplicate_radius_km], ["Hours of alerts given on approval", m.backfill_hours]]
    .forEach(([k, v]) => { list.append(el("dt", k), el("dd", v === null || v === undefined ? "" : String(v))); });
  main.append(el("p", "Read only. The model is exported with its temperature and threshold; the other values are settings of the app.", null, "note"), list);
}

// start
function route(user) {
  if (!user) { showSignIn(); return; }
  if (user.must_change_password) { showChangePassword(); return; }
  if (user.role !== "admin") { showSignIn("This page is for the admin."); return; }
  showApp(user);
}

async function start(note) {
  filterValues = null;
  const user = await loadSession();
  if (user === undefined) { showSignIn("The server cannot be reached."); return; }
  if (user && user.role !== "admin" && !user.must_change_password) { showSignIn("This page is for the admin."); return; }
  if (!user) { showSignIn(note); return; }
  myId = user.id;
  route(user);
}

start();
