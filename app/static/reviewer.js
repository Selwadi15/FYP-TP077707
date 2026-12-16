// The reviewer page. Plain DOM, no build step. All text from the server goes through textContent.
// It is not part of the Kenali app shell (app/shell.py), so the service worker never caches it.
// Read only: it lists confirmed scans with the masked place. There is no exact place on this page.
import { apiFetch, loadSession, setCsrf } from "./js/api.js";

const main = document.getElementById("main");
const who = document.getElementById("who");
const live = document.getElementById("live");
const T = {
  failed: "That did not work. Please try again.",
  badDate: "Check the dates, they must look like 2026-12-31.",
  notReviewer: "This page is for reviewers.",
  unreachable: "The server cannot be reached.",
  empty: "No confirmed scans match.",
  alertState: { alerted: "alert sent", duplicate: "duplicate of an earlier alert", none: "no alert" },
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

async function call(url) {
  let resp;
  try { resp = await apiFetch(url); } catch (e) { return { ok: false, status: 0, data: null }; }
  let data = null;
  try { data = await resp.json(); } catch (e) { /* not JSON */ }
  return { ok: resp.ok, status: resp.status, data };
}

function field(id, label, control) {
  const wrap = el("div", null, null, "field");
  wrap.append(el("label", label, { for: id }), control);
  return wrap;
}

function table(heads, rows) {
  const t = el("table");
  const hr = el("tr");
  heads.forEach((h) => hr.appendChild(el("th", h, { scope: "col" })));
  t.appendChild(el("thead")).appendChild(hr);
  const body = el("tbody");
  rows.forEach((cells) => {
    const tr = el("tr");
    cells.forEach((c) => tr.appendChild(el("td", c === null || c === undefined ? "" : String(c))));
    body.appendChild(tr);
  });
  t.appendChild(body);
  const wrap = el("div", null, null, "scroll");
  wrap.appendChild(t);
  return wrap;
}

async function show(user) {
  who.textContent = user.name + " (" + user.email + ") ";
  const out = el("button", "Sign out", { type: "button" }, "btn small plain");
  out.addEventListener("click", async () => {
    const r = await apiFetch("/api/auth/logout", { method: "POST" }).then((x) => x.json()).catch(() => null);
    if (r) setCsrf(r.csrf);
    window.location.assign("/");
  });
  who.appendChild(out);

  clear(main);
  main.appendChild(el("h2", "Confirmed scans", { tabindex: "-1" }));
  main.appendChild(el("p", "Read only. Places are the masked grid squares, never the exact place. Newest first.", null, "note"));

  const species = el("select", null, { id: "f-species" });
  species.appendChild(el("option", "All species", { value: "" }));
  const f = await call("/api/reviewer/filters");
  if (f.ok) f.data.species.forEach((s) => species.appendChild(el("option", s.common_name || s.scientific_name, { value: s.scientific_name })));
  const from = el("input", null, { id: "f-from", type: "date" });
  const to = el("input", null, { id: "f-to", type: "date" });
  const alerted = el("input", null, { id: "f-alerted", type: "checkbox" });
  const apply = el("button", "Apply", { type: "button" }, "btn");
  const filters = el("div", null, null, "filters");
  const alertedField = field("f-alerted", "Alerted only", alerted);
  alertedField.classList.add("check");                 // the box sits left of its label
  filters.append(field("f-species", "Species", species), field("f-from", "From", from), field("f-to", "To", to), alertedField, apply);
  const area = el("div");
  const pager = el("div", null, null, "pager");
  main.append(filters, area, pager);

  let page = 1;
  async function load() {
    const q = new URLSearchParams({ page: String(page) });
    if (species.value) q.set("species", species.value);
    if (from.value) q.set("from", from.value);
    if (to.value) q.set("to", to.value);
    if (alerted.checked) q.set("alerted", "1");
    const r = await call("/api/reviewer/scans?" + q.toString());
    clear(area);
    clear(pager);
    if (!r.ok) { area.appendChild(el("p", r.status === 400 ? T.badDate : T.failed, null, "error")); return; }
    if (!r.data.rows.length) { area.appendChild(el("p", T.empty, null, "note")); return; }
    area.appendChild(table(["Time", "Species", "Confidence", "Masked place", "Alert"],
      r.data.rows.map((s) => [when(s.created_at), s.common_name ? s.common_name + " (" + s.species + ")" : (s.species || "unknown"),
        Math.round(s.confidence * 100) + "%", s.masked ? s.masked.lat.toFixed(2) + ", " + s.masked.lon.toFixed(2) : "not shared",
        T.alertState[s.alert_state] || s.alert_state])));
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
  await load();
}

async function start() {
  const user = await loadSession();
  if (user === undefined) { main.replaceChildren(el("p", T.unreachable, null, "error")); return; }
  if (!user || user.must_change_password) { window.location.assign("/contact"); return; }
  if (user.role !== "reviewer" || user.status !== "approved") { main.replaceChildren(el("p", T.notReviewer, null, "error")); return; }
  show(user);
}

start();
