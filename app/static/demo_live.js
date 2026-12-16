// Presenter page: polls /demo/live/data every 2 seconds. The server answers only the laptop itself (see app/demo.py).
// The script holds no data and no secret. All text is set with textContent.
(function () {
  "use strict";

  const REFRESH_MS = 2000;
  const $ = (id) => document.getElementById(id);

  function cell(row, text, className) {
    const td = document.createElement("td");
    td.textContent = text === null || text === undefined ? "" : String(text);
    if (className) td.className = className;
    row.appendChild(td);
  }

  // a small coloured word, the same badges as /admin
  function badge(row, text, kind) {
    const td = document.createElement("td");
    const span = document.createElement("span");
    span.className = "badge " + kind;
    span.textContent = text === null || text === undefined ? "" : String(text);
    td.appendChild(span);
    row.appendChild(td);
  }
  const BADGE = { confirmed: "approved", unconfirmed: "pending", approved: "approved", pending: "pending", rejected: "rejected", deactivated: "deactivated" };

  const time = (iso) => (iso ? new Date(iso).toLocaleTimeString() : "");
  const point = (p) => (p ? p.lat.toFixed(5) + ", " + p.lon.toFixed(5) : "none");
  const yesNo = (v) => (v ? "yes" : "no");

  function renderScans(scans) {
    const body = $("scans");
    body.replaceChildren();
    scans.forEach((s) => {
      const tr = document.createElement("tr");
      cell(tr, s.id);
      cell(tr, time(s.created_at));
      cell(tr, s.common_name ? s.common_name + " (" + s.species + ")" : s.species);
      badge(tr, s.status, BADGE[s.status] || "");
      cell(tr, s.confidence === null ? "" : Math.round(s.confidence * 100) + "%");
      cell(tr, yesNo(s.alerted), s.alerted ? "yes" : "");
      cell(tr, s.duplicate_of === null ? "" : s.duplicate_of);
      cell(tr, yesNo(s.gps_approved));
      cell(tr, point(s.masked));
      cell(tr, point(s.exact), "exact");
      body.appendChild(tr);
    });
  }

  function renderAlerts(alerts) {
    const body = $("alerts");
    body.replaceChildren();
    alerts.forEach((a) => {
      const tr = document.createElement("tr");
      cell(tr, a.id);
      cell(tr, a.scan_id);
      cell(tr, time(a.created_at));
      cell(tr, a.contact_id);
      cell(tr, a.acknowledged_at ? time(a.acknowledged_at) : "no");
      body.appendChild(tr);
    });
  }

  // one small table: `fields` turns a row into the cells
  function renderRows(id, rows, fields) {
    const body = $(id);
    body.replaceChildren();
    rows.forEach((r) => {
      const tr = document.createElement("tr");
      fields(r).forEach((v) => (v && v.badge ? badge(tr, v.text, v.badge) : cell(tr, v)));
      body.appendChild(tr);
    });
  }

  async function refresh() {
    try {
      const resp = await fetch("/demo/live/data", { cache: "no-store" });
      const data = await resp.json();
      if (!resp.ok) {
        $("status").textContent = "Cannot read the database: " + (data.error || resp.status);
      } else {
        renderScans(data.scans);
        renderAlerts(data.alerts);
        renderRows("users", data.users, (u) => [u.id, u.role, u.name, u.organisation_type, { text: u.status, badge: BADGE[u.status] || "" }, time(u.created_at)]);
        renderRows("corrections", data.corrections, (c) => [c.id, c.scan_id, time(c.created_at), c.user_id, c.suggested]);
        renderRows("audit", data.audit, (a) => [a.id, time(a.time), a.actor, a.action, a.target]);
        $("status").textContent = "Updated " + new Date(data.generated_at).toLocaleTimeString() + ", every 2 seconds.";
      }
    } catch (e) {
      $("status").textContent = "The server could not be reached.";
    }
    setTimeout(refresh, REFRESH_MS);                       // the next request starts after this one is done
  }

  refresh();
})();
