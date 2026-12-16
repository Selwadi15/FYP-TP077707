// Kenali: starts the app, with the splash, header, tab bar and six screens. The last tab (id "contact") is "Sign in"
// until a contact signs in, then "Alerts". The path /contact opens it.
import { initAbout } from "./about.js";
import { initAccount } from "./account.js";
import { dropRetiredFlags } from "./found.js";
import { initGuide } from "./guide.js";
import { initHistory } from "./history.js";
import { icon, logo } from "./icons.js";
import { initMap } from "./map.js";
import { initScan } from "./scan.js";
import { STRINGS } from "./strings.js";
import { el, fill, prefersReducedMotion } from "./ui.js";
import { registerWorker } from "./update.js";

const TABS = [
  { id: "scan", icon: "scan" },
  { id: "species", icon: "paw" },
  { id: "map", icon: "map" },
  { id: "history", icon: "history" },
  { id: "about", icon: "info" },
  { id: "contact", icon: "person" },
];
// The bar shows five tabs with Scan in the middle. About is a screen too, but its button is in the header.
const BAR_ORDER = ["species", "map", "scan", "history", "contact"];
const labelOf = (id, signedIn) => (id === "contact" ? (signedIn ? STRINGS.tabs.alerts : STRINGS.tabs.signIn) : STRINGS.tabs[id]);
const titleOf = (id, signedIn) => (id === "contact" ? (signedIn ? STRINGS.titles.alerts : STRINGS.titles.signIn) : STRINGS.titles[id]);
const SPLASH_KEY = "kenali_splash_seen";
const UNREAD_MS = 60000;       // how often the Alerts badge is refreshed

// splash (once per browser session)
function runSplash() {
  const splash = document.getElementById("splash");
  const app = document.getElementById("app");
  if (!splash) return;
  if (sessionStorage.getItem(SPLASH_KEY)) { splash.remove(); return; }
  sessionStorage.setItem(SPLASH_KEY, "1");
  const reduced = prefersReducedMotion();
  const mark = logo(96, "logo splash-logo");
  mark.setAttribute("aria-label", STRINGS.app.logoLabel);
  const inner = el("div", "splash-inner");
  inner.appendChild(mark);
  inner.appendChild(el("p", "splash-name", STRINGS.app.name));
  inner.appendChild(el("p", "splash-tag", STRINGS.app.tagline));
  splash.appendChild(inner);
  splash.appendChild(el("p", "splash-skip", STRINGS.splash.skip));
  splash.setAttribute("aria-label", STRINGS.splash.label);
  splash.hidden = false;
  app.setAttribute("inert", "");
  let done = false;
  const finish = () => {
    if (done) return;
    done = true;
    app.removeAttribute("inert");
    splash.classList.add("is-leaving");
    window.setTimeout(() => splash.remove(), reduced ? 0 : 450);
  };
  splash.addEventListener("click", finish);
  window.addEventListener("keydown", finish, { once: true });
  window.setTimeout(finish, reduced ? 600 : 1200);       // about 1.2 seconds, or a short still splash when motion is reduced
}

// header and tab bar
function buildHeader() {
  const header = document.querySelector(".app-header");
  const mark = logo(36, "logo");
  mark.setAttribute("aria-hidden", "true");
  mark.removeAttribute("role");
  header.appendChild(mark);
  const text = el("div");
  text.appendChild(el("p", "app-name", STRINGS.app.name));
  text.appendChild(el("p", "app-tag", STRINGS.app.tagline));
  header.appendChild(text);
  const about = el("button", "header-btn", null, { type: "button", id: "about-button", "aria-label": STRINGS.nav.about });
  about.appendChild(icon("info", 24));
  header.appendChild(about);
  return about;
}

function buildTabs(onSelect) {
  const bar = document.getElementById("tabbar");
  bar.setAttribute("role", "tablist");
  bar.setAttribute("aria-label", STRINGS.nav.label);
  const buttons = {};
  BAR_ORDER.forEach((id) => {
    const t = TABS.find((x) => x.id === id);
    const b = el("button", t.id === "scan" ? "tab tab-scan" : "tab", null, {
      type: "button", role: "tab", id: "tab-" + t.id, "aria-controls": "screen-" + t.id, "aria-selected": "false", tabindex: "-1",
    });
    b.appendChild(icon(t.icon, t.id === "scan" ? 26 : 24));
    b.appendChild(el("span", "tab-label", labelOf(t.id, false)));
    if (t.id === "contact") b.appendChild(el("span", "tab-badge", "", { hidden: "", "aria-hidden": "true" }));
    b.addEventListener("click", () => onSelect(t.id, { focusPanel: true }));
    b.addEventListener("keydown", (e) => {
      const i = BAR_ORDER.indexOf(t.id);                 // arrow keys follow what is on screen
      let next = null;
      if (e.key === "ArrowRight") next = (i + 1) % BAR_ORDER.length;
      else if (e.key === "ArrowLeft") next = (i - 1 + BAR_ORDER.length) % BAR_ORDER.length;
      else if (e.key === "Home") next = 0;
      else if (e.key === "End") next = BAR_ORDER.length - 1;
      if (next === null) return;
      e.preventDefault();
      onSelect(BAR_ORDER[next], { focusPanel: false });
      document.getElementById("tab-" + BAR_ORDER[next]).focus();
    });
    buttons[id] = b;
    bar.appendChild(b);                                  // the tab key follows the same order
  });
  return { buttons };
}

// start
function start() {
  dropRetiredFlags();
  document.title = STRINGS.app.name + " - " + STRINGS.app.tagline;
  const aboutButton = buildHeader();

  let current = null;
  let signedIn = false;
  const { buttons } = buildTabs((id, opts) => select(id, opts));
  const screens = {};

  // The badge on the Alerts tab: the number of new alerts, only when there is at least one.
  function showUnread(n) {
    const b = buttons.contact;
    const badge = b.querySelector(".tab-badge");
    badge.hidden = n < 1;
    badge.textContent = n > 9 ? "9+" : String(n);
    if (n > 0) b.setAttribute("aria-label", labelOf("contact", true) + ", " + fill(STRINGS.account.unreadCount, { n }));
    else b.removeAttribute("aria-label");
  }

  // The last tab changes its label and its icon when a contact signs in or out.
  function onAccountChange(value) {
    signedIn = value;
    const b = buttons.contact;
    b.replaceChild(icon(value ? "bell" : "person", 24), b.firstChild);
    b.querySelector(".tab-label").textContent = labelOf("contact", value);
    if (!value) showUnread(0);
    if (current === "contact") document.title = titleOf("contact", value) + " - " + STRINGS.app.name;
  }

  screens.scan = initScan(document.getElementById("screen-scan"));
  screens.species = initGuide(document.getElementById("screen-species"));
  screens.map = initMap(document.getElementById("screen-map"), { isSignedIn: () => signedIn });
  screens.history = initHistory(document.getElementById("screen-history"));
  screens.about = initAbout(document.getElementById("screen-about"));
  screens.contact = initAccount(document.getElementById("screen-contact"), { onChange: onAccountChange, onUnread: showUnread });

  function select(id, { focusPanel = false } = {}) {
    if (id === current) { if (focusPanel) screens[id].heading.focus(); return; }
    if (current === "scan") screens.scan.onLeave();
    current = id;
    TABS.forEach((t) => {
      const on = t.id === id;
      const b = buttons[t.id];
      if (b) {
        b.setAttribute("aria-selected", String(on));
        b.tabIndex = on || (id === "about" && t.id === "scan") ? 0 : -1;     // on About the bar is still reachable with the tab key
      }
      const panel = document.getElementById("screen-" + t.id);
      panel.hidden = !on;
      panel.classList.remove("screen-enter");
      if (on) { void panel.offsetWidth; panel.classList.add("screen-enter"); }
    });
    if (id === "about") aboutButton.setAttribute("aria-current", "page"); else aboutButton.removeAttribute("aria-current");
    document.title = titleOf(id, signedIn) + " - " + STRINGS.app.name;
    // /contact is the sign-in page of the app; every other tab lives at the root address
    window.history.replaceState(null, "", (id === "contact" ? "/contact" : "/") + "#" + id);
    document.getElementById("screens").scrollTop = 0;
    if (screens[id].onShow) screens[id].onShow();
    if (focusPanel) screens[id].heading.focus();
  }

  const fromHash = location.hash.slice(1) === "alerts" ? "contact" : location.hash.slice(1);
  const wanted = location.pathname === "/contact" ? "contact" : fromHash;
  aboutButton.addEventListener("click", () => select("about", { focusPanel: true }));
  select(TABS.some((t) => t.id === wanted) ? wanted : "scan");
  window.addEventListener("hashchange", () => {
    const id = location.hash.slice(1);
    if (TABS.some((t) => t.id === id)) select(id);
  });
  // New alerts arrive while the app is open: ask for the count now and then, never for a place.
  const checkUnread = () => { if (signedIn && current !== "contact" && document.visibilityState === "visible") screens.contact.refreshUnread(); };
  window.setInterval(checkUnread, UNREAD_MS);
  document.addEventListener("visibilitychange", checkUnread);
  runSplash();
  registerWorker();
}

start();
