// The last tab: "Sign in" when signed out, "Alerts" when signed in. The email is only a login name. The session is a
// cookie the page cannot read, and the CSRF token goes in a header (api.js). Server error text is never shown.
import { apiFetch, loadSession, setCsrf, validEmail } from "./api.js";
import { icon } from "./icons.js";
import { statusView } from "./status.js";
import { STRINGS } from "./strings.js";
import { announce, chip, clear, el, fill, pct } from "./ui.js";

const A = STRINGS.account;

const when = (iso) => new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });

function field(id, label, control, hint) {
  const wrap = el("div", "field");
  wrap.appendChild(el("label", "field-label", label, { for: id }));
  wrap.appendChild(control);
  if (hint) wrap.appendChild(el("p", "info-small", hint));
  return wrap;
}

// A password box with a button that shows or hides what is typed.
function passwordBox(input) {
  const row = el("div", "password-row");
  const toggle = el("button", "btn btn-ghost btn-small", A.showPassword, { type: "button", "aria-pressed": "false", "aria-controls": input.id });
  toggle.addEventListener("click", () => {
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    toggle.textContent = show ? A.hidePassword : A.showPassword;
    toggle.setAttribute("aria-pressed", String(show));
  });
  row.append(input, toggle);
  return row;
}

function input(id, attrs) {
  return el("input", "input", null, { id, ...attrs });
}

export function initAccount(root, { onChange, onUnread = () => {} }) {
  const heading = el("h2", "screen-title", STRINGS.titles.signIn, { tabindex: "-1" });
  const body = el("div", "account-body");
  root.append(heading, body);

  let signedIn = false;
  let user = null;
  let lastLoad = 0;
  let unread = 0;
  let listOld = false;          // the badge counts more than the list on screen shows

  // The number of new alerts goes to the tab badge. Only a signed in approved contact ever has one.
  function setUnread(n) {
    unread = Math.max(0, n);
    onUnread(unread);
  }

  function setSignedIn(value) {
    signedIn = value;
    if (!value) setUnread(0);
    heading.textContent = value ? STRINGS.titles.alerts : STRINGS.titles.signIn;
    onChange(value);
  }

  function message(node, text, isError) {
    node.textContent = text || "";
    node.className = "message" + (isError ? " message-error" : "");
  }

  function waiting() {
    clear(body);
    const wait = el("div", "skeleton-stack", null, { "aria-hidden": "true" });
    for (let i = 0; i < 3; i += 1) wait.appendChild(el("div", "skeleton skeleton-row"));
    body.appendChild(wait);
  }

  // Asks the server who is signed in and shows the right screen. note: a sentence for the signed out screen.
  async function start(note, noteIsError) {
    const u = await loadSession();
    if (u === undefined) { setSignedIn(false); showSignedOut(STRINGS.errors.server, true); return; }
    show(u, note, noteIsError);
  }

  function show(u, note, noteIsError) {
    user = u;
    if (!u) { setSignedIn(false); showSignedOut(note, noteIsError); return; }
    setSignedIn(true);
    if (u.must_change_password) { setUnread(0); showChange(); }
    else if (u.role === "contact" && u.status === "approved") loadAlerts();
    else { setUnread(0); showSimple(u); }
  }

  // signed out
  // A first screen with two buttons. Each opens its own form, with a Back link to the first screen.
  function showSignedOut(note, noteIsError) {
    clear(body);

    const intro = el("div", "card account-intro");
    intro.appendChild(icon("person", 32, "icon soon-icon"));
    intro.appendChild(el("h3", "about-title", A.signedOutTitle));
    intro.appendChild(el("p", null, A.signedOutText));
    intro.appendChild(el("p", "info-small", A.noAccount));
    body.appendChild(intro);

    const panel = el("div", "account-panel");
    body.appendChild(panel);

    function backLink() {
      const back = el("button", "link-toggle back-link", A.back, { type: "button" });
      back.addEventListener("click", () => showChoice(null).focus());
      return back;
    }

    // the other form, one tap away, for a person who opened the wrong one
    function otherFormLink(label, open) {
      const link = el("button", "link-toggle back-link", label, { type: "button" });
      link.addEventListener("click", open);
      return link;
    }

    // returns the Log in button, so Back can put the focus there
    function showChoice(first) {
      clear(panel);
      const card = el("div", "card form-card choice-card");
      card.appendChild(el("h3", "about-title", A.choiceTitle));
      const logIn = el("button", "btn btn-primary btn-block btn-lg", A.logInButton, { type: "button" });
      const create = el("button", "btn btn-secondary btn-block btn-lg", A.createButton, { type: "button" });
      logIn.addEventListener("click", showLogin);
      create.addEventListener("click", showRegister);
      const msg = el("p", "message", "", { role: "status" });
      card.append(logIn, create, msg);
      if (first && first.note) message(msg, first.note, first.isError);
      panel.appendChild(card);
      return logIn;
    }

    function showLogin() {
      clear(panel);
      const signIn = el("form", "card form-card", null, { "aria-labelledby": "login-title" });
      signIn.append(backLink(), otherFormLink(A.orCreate, showRegister), el("h3", "about-title", A.signInTitle, { id: "login-title" }));
      signIn.appendChild(el("p", "info-small", A.signInHelp));
      const email = input("login-email", { type: "email", required: "", maxlength: "254", autocomplete: "username", autocapitalize: "off", spellcheck: "false" });
      const password = input("login-password", { type: "password", required: "", maxlength: "200", autocomplete: "current-password" });
      signIn.append(field("login-email", A.emailLabel, email), field("login-password", A.passwordLabel, passwordBox(password)));
      const go = el("button", "btn btn-primary btn-block", A.logInButton, { type: "submit" });
      signIn.appendChild(go);
      const msg = el("p", "message", "", { role: "status" });
      signIn.appendChild(msg);
      signIn.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (!validEmail(email.value)) { message(msg, A.emailInvalid, true); email.focus(); return; }
        go.disabled = true;
        message(msg, A.checking, false);
        let resp = null;
        let data = null;
        try {
          resp = await apiFetch("/api/auth/login", { json: { email: email.value, password: password.value } });
          data = await resp.json();
        } catch (err) { /* handled below */ }
        go.disabled = false;
        if (!resp) { message(msg, STRINGS.errors.server, true); return; }
        if (resp.ok && data && data.user) {
          password.value = "";
          setCsrf(data.csrf);
          show(data.user);
          heading.focus();
          return;
        }
        if (resp.status === 401) message(msg, A.invalid, true);
        else if (resp.status === 429) message(msg, A.tooMany, true);
        else if (resp.status === 403 && data && data.code === "inactive") message(msg, A.inactive, true);
        else if (resp.status === 503) message(msg, A.unavailable, true);
        else { message(msg, STRINGS.errors.other, true); loadSession(); }      // a stale token: ask for a new one
      });
      panel.appendChild(signIn);
      email.focus();
    }

    function showRegister() {
      clear(panel);
      const reg = el("form", "card form-card", null, { "aria-labelledby": "register-title" });
      reg.append(backLink(), otherFormLink(A.orLogIn, showLogin), el("h3", "about-title", A.registerTitle, { id: "register-title" }));
      reg.appendChild(el("p", "info-small", A.registerHelp));
      const name = input("name", { required: "", maxlength: "120", autocomplete: "name" });
      const org = input("organisation", { required: "", maxlength: "160", autocomplete: "organization" });
      const role = el("select", "input", null, { id: "role", required: "" });
      Object.entries(A.roles).forEach(([value, label]) => role.appendChild(el("option", null, label, { value })));
      const regEmail = input("email", { type: "email", required: "", maxlength: "254", autocomplete: "off", autocapitalize: "off" });
      const regPassword = input("reg-password", { type: "password", required: "", minlength: "10", maxlength: "200", autocomplete: "new-password" });
      reg.append(field("name", A.name, name), field("organisation", A.organisation, org), field("role", A.role, role),
        field("email", A.email, regEmail), field("reg-password", A.password, passwordBox(regPassword), A.passwordHint));
      const send = el("button", "btn btn-secondary btn-block", A.createButton, { type: "submit" });
      reg.appendChild(send);
      const regMsg = el("p", "message", "", { role: "status" });
      reg.appendChild(regMsg);
      reg.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (!validEmail(regEmail.value)) { message(regMsg, A.emailInvalid, true); regEmail.focus(); return; }
        send.disabled = true;
        message(regMsg, A.sending, false);
        let resp = null;
        try {
          resp = await apiFetch("/api/contacts/register", {
            json: { name: name.value, organisation: org.value, role: role.value, email: regEmail.value, password: regPassword.value },
          });
        } catch (err) {
          message(regMsg, STRINGS.errors.server, true);
        }
        if (resp) {
          if (resp.ok) { message(regMsg, A.registered, false); reg.reset(); }
          else if (resp.status === 400) message(regMsg, A.registerInvalid, true);
          else if (resp.status === 429) message(regMsg, A.registerTooMany, true);
          else if (resp.status === 503) message(regMsg, A.registerUnavailable, true);
          else message(regMsg, STRINGS.errors.other, true);
        }
        send.disabled = false;
      });
      panel.appendChild(reg);
      name.focus();
    }

    showChoice(note ? { note, isError: noteIsError } : null);
  }

  // signed in
  function bar(extra) {
    const box = el("div", "card account-bar");
    box.appendChild(el("p", "note-strong", fill(A.signedInAs, { name: user.name, org: user.organisation || user.email })));
    if (user.verified) {
      const badge = el("p", "verified-badge");
      badge.appendChild(icon("check", 18, "icon btn-icon"));
      badge.appendChild(el("span", null, A.verifiedBadge));
      box.appendChild(badge);
    }
    const row = el("div", "clear-buttons");
    if (extra) row.appendChild(extra);
    const out = el("button", "btn btn-secondary btn-small", A.signOut, { type: "button" });
    out.addEventListener("click", signOut);
    row.appendChild(out);
    box.appendChild(row);
    return box;
  }

  // Not an approved contact: a pending contact, a visitor, a reviewer or the admin. The text depends on the role.
  function showSimple(u) {
    clear(body);
    body.appendChild(bar());
    const box = el("div", "card empty-card");
    box.appendChild(icon("bell", 40, "icon soon-icon"));
    if (u.role === "contact") {
      box.appendChild(el("h3", "empty-title", A.pendingTitle));
      box.appendChild(el("p", null, A.pendingText));
    } else if (u.role === "reviewer") {
      box.appendChild(el("p", null, A.reviewerText));
    } else if (u.role === "admin") {
      box.appendChild(el("p", null, A.adminText));
    } else {
      box.appendChild(el("p", null, A.visitorText));
    }
    if (u.role === "reviewer" && u.status === "approved") box.appendChild(el("a", "btn btn-primary", A.openReviewer, { href: "/reviewer" }));
    if (u.role === "admin") box.appendChild(el("a", "btn btn-primary", A.openAdmin, { href: "/admin" }));
    body.appendChild(box);
  }

  function showChange() {
    clear(body);
    const form = el("form", "card form-card");
    form.appendChild(el("h3", "about-title", A.changeTitle));
    form.appendChild(el("p", "info-small", A.changeText));
    const current = input("current-password", { type: "password", required: "", maxlength: "200", autocomplete: "current-password" });
    const next = input("new-password", { type: "password", required: "", minlength: "10", maxlength: "200", autocomplete: "new-password" });
    form.append(field("current-password", A.currentLabel, passwordBox(current)), field("new-password", A.newLabel, passwordBox(next), A.passwordHint));
    const save = el("button", "btn btn-primary btn-block", A.changeButton, { type: "submit" });
    form.appendChild(save);
    const msg = el("p", "message", "", { role: "status" });
    form.appendChild(msg);
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      save.disabled = true;
      message(msg, A.saving, false);
      let resp = null;
      try { resp = await apiFetch("/api/auth/password", { json: { current_password: current.value, new_password: next.value } }); }
      catch (err) { /* handled below */ }
      save.disabled = false;
      if (resp && resp.ok) { start(); return; }
      if (resp && resp.status === 401) { start(A.sessionEnded, true); return; }
      message(msg, resp ? A.changeFailed : STRINGS.errors.server, true);
    });
    body.appendChild(form);
    const out = el("button", "btn btn-ghost btn-block", A.signOut, { type: "button" });
    out.addEventListener("click", signOut);
    body.appendChild(out);
  }

  function alertCard(a) {
    const view = statusView(a.iucn_status);
    const card = el("article", "card alert-card" + (a.acknowledged_at ? "" : " alert-new"));
    const top = el("div", "alert-top");
    top.appendChild(el("h3", "alert-name", a.common_name || a.species || A.unknownSpecies));
    const badge = el("span", "badge-new", A.newBadge);
    if (a.acknowledged_at) badge.hidden = true;
    top.appendChild(badge);
    card.appendChild(top);
    if (a.common_name && a.species) card.appendChild(el("p", "species-sci", a.species));
    const meta = el("div", "species-meta");
    meta.appendChild(chip(view));
    card.appendChild(meta);
    card.appendChild(el("p", "alert-line", fill(A.confidence, { pct: pct(a.confidence) })));
    card.appendChild(el("p", "info-small", when(a.created_at)));
    const place = el("p", a.location ? "alert-place" : "info-small");
    if (a.location) {
      place.appendChild(icon("pin", 18, "icon alert-pin"));
      place.appendChild(el("span", null, fill(A.exact, { lat: a.location.lat.toFixed(6), lon: a.location.lon.toFixed(6) })));
    } else {
      place.textContent = A.noLocation;
    }
    card.appendChild(place);

    const foot = el("div", "alert-foot");
    if (a.acknowledged_at) {
      foot.appendChild(el("p", "info-small", fill(A.seen, { when: when(a.acknowledged_at) })));
    } else {
      const btn = el("button", "btn btn-secondary btn-small", A.markSeen, { type: "button" });
      const err = el("p", "message message-error", "", { role: "status" });
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        btn.textContent = A.saving;
        message(err, "", false);
        let resp = null;
        try { resp = await apiFetch("/api/contact/alerts/" + a.id + "/acknowledge", { method: "POST" }); }
        catch (e) { /* handled below */ }
        if (resp && resp.status === 401) { start(A.sessionEnded, true); return; }
        if (resp && resp.ok) {
          badge.hidden = true;
          setUnread(unread - 1);
          card.classList.remove("alert-new");
          clear(foot);
          foot.appendChild(el("p", "info-small", fill(A.seen, { when: when(new Date().toISOString()) })));
          announce(fill(A.seen, { when: when(new Date().toISOString()) }));
        } else {
          btn.disabled = false;
          btn.textContent = A.markSeen;
          message(err, A.seenFailed, true);
        }
      });
      foot.append(btn, err);
    }
    card.appendChild(foot);
    return card;
  }

  function showAlerts(data) {
    clear(body);
    const refresh = el("button", "btn btn-ghost btn-small", A.refresh, { type: "button" });
    refresh.prepend(icon("refresh", 18, "icon btn-icon"));
    refresh.addEventListener("click", () => { loadAlerts().then(() => heading.focus()); });
    body.appendChild(bar(refresh));

    const n = data.alerts.length;
    body.appendChild(el("p", "guide-count", n === 1 ? A.countOne : fill(A.count, { n }), { role: "status" }));
    if (!n) {
      const box = el("div", "card empty-card");
      box.appendChild(icon("bell", 40, "icon soon-icon"));
      box.appendChild(el("h3", "empty-title", A.emptyTitle));
      box.appendChild(el("p", null, A.emptyText));
      body.appendChild(box);
    } else {
      const list = el("div", "alert-list");
      data.alerts.forEach((a) => list.appendChild(alertCard(a)));
      body.appendChild(list);
    }
    body.appendChild(el("p", "info-small", A.exactNote));
  }

  function showLoadError() {
    clear(body);
    const box = el("div", "card empty-card");
    box.appendChild(icon("offline", 40, "icon soon-icon"));
    box.appendChild(el("p", "message-error", A.loadFailed));
    const retry = el("button", "btn btn-primary", A.retry, { type: "button" });
    retry.addEventListener("click", () => loadAlerts());
    box.appendChild(retry);
    const out = el("button", "btn btn-ghost", A.signOut, { type: "button" });
    out.addEventListener("click", signOut);
    box.appendChild(out);
    body.appendChild(box);
  }

  async function signOut() {
    try {
      const resp = await apiFetch("/api/auth/logout", { method: "POST" });
      const data = await resp.json();
      setCsrf(data.csrf);
    } catch (e) { /* the session cookie ends by itself */ }
    show(null, A.signedOutNow, false);
    announce(A.signedOutNow);
  }

  // The alerts of the signed in contact.
  async function loadAlerts() {
    let resp = null;
    try {
      resp = await apiFetch("/api/contact/alerts");
    } catch (e) {
      showLoadError();
      return false;
    }
    if (resp.status === 401) { start(A.sessionEnded, true); return false; }
    if (resp.status === 403) { start(); return false; }               // pending, or a password change is due
    let data = null;
    try { data = await resp.json(); } catch (e) { /* not JSON */ }
    if (!resp.ok || !data || !data.contact || !Array.isArray(data.alerts)) { showLoadError(); return false; }
    lastLoad = Date.now();
    listOld = false;
    setUnread(data.alerts.filter((a) => !a.acknowledged_at).length);
    showAlerts(data);
    return true;
  }

  // Asks only for the count, so it opens no exact place and writes no audit row.
  async function refreshUnread() {
    if (!signedIn || !user || !user.verified) return;
    let resp = null;
    try { resp = await apiFetch("/api/contact/unread"); } catch (e) { return; }
    if (resp.status === 401 || resp.status === 403) { setUnread(0); return; }
    let data = null;
    try { data = await resp.json(); } catch (e) { return; }
    if (resp.ok && data && Number.isInteger(data.unread)) {
      if (data.unread > unread) listOld = true;
      setUnread(data.unread);
    }
  }

  // ------------------------------------------------------------------ start
  waiting();
  start();

  // opening the tab again after half a minute asks the server for new alerts
  return { heading, isSignedIn: () => signedIn, refreshUnread, onShow: () => { if (signedIn && user && user.verified && (listOld || Date.now() - lastLoad > 30000)) loadAlerts(); } };
}
