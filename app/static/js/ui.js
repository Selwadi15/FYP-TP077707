// Small building blocks shared by the screens. Text is always set with textContent, never as HTML.
import { icon } from "./icons.js";

export const prefersReducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export function el(tag, className, text, attrs) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = text;     // textContent only: never parsed as HTML
  if (attrs) Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, v));
  return node;
}

export function clear(node) {
  node.replaceChildren();
  return node;
}

export const fill = (template, values) => template.replace(/\{(\w+)\}/g, (m, k) => (k in values ? String(values[k]) : m));
export const pct = (p) => Math.round(p * 100) + "%";

// live announcements for screen readers
export function announce(text) {
  const live = document.getElementById("announcer");
  if (!live) return;
  live.textContent = "";
  window.setTimeout(() => { live.textContent = text; }, 30);
}

// toast
let toastTimer = null;
export function toast(text, { actionLabel, onAction, ms = 4000 } = {}) {
  const box = document.getElementById("toast");
  if (!box) return;
  clear(box);
  box.appendChild(el("span", "toast-text", text));
  if (actionLabel) {
    const b = el("button", "btn btn-ghost btn-small", actionLabel, { type: "button" });
    b.addEventListener("click", () => { box.hidden = true; if (onAction) onAction(); });
    box.appendChild(b);
  }
  box.hidden = false;
  box.classList.remove("toast-in");
  void box.offsetWidth;                                                  // restart the animation
  box.classList.add("toast-in");
  window.clearTimeout(toastTimer);
  if (!actionLabel) toastTimer = window.setTimeout(() => { box.hidden = true; }, ms);
}

// a collapsible section (native details element, so keyboard and screen readers work)
export function disclosure(title, body, open = false) {
  const d = el("details", "disc");
  if (open) d.open = true;
  const s = el("summary", "disc-summary");
  s.appendChild(el("span", "disc-title", title));
  s.appendChild(icon("chevron", 20, "icon disc-chevron"));
  d.appendChild(s);
  const inner = el("div", "disc-body");
  inner.appendChild(body);
  d.appendChild(inner);
  return d;
}

// confidence ring: a circular gauge with the number inside and the words under it
const RING_R = 44;
const RING_C = 2 * Math.PI * RING_R;

export function ring(probability, word, tone, ariaLabel) {
  const wrap = el("div", "ring ring-" + tone, null, { role: "img", "aria-label": ariaLabel });
  const NS = "http://www.w3.org/2000/svg";
  const s = document.createElementNS(NS, "svg");
  s.setAttribute("viewBox", "0 0 100 100");
  s.setAttribute("aria-hidden", "true");
  const track = document.createElementNS(NS, "circle");
  const arc = document.createElementNS(NS, "circle");
  for (const c of [track, arc]) {
    c.setAttribute("cx", "50");
    c.setAttribute("cy", "50");
    c.setAttribute("r", String(RING_R));
    c.setAttribute("fill", "none");
    c.setAttribute("stroke-width", "9");
  }
  track.setAttribute("class", "ring-track");
  arc.setAttribute("class", "ring-arc");
  arc.setAttribute("stroke-linecap", "round");
  arc.setAttribute("transform", "rotate(-90 50 50)");
  arc.setAttribute("stroke-dasharray", String(RING_C));
  arc.setAttribute("stroke-dashoffset", String(RING_C));
  s.appendChild(track);
  s.appendChild(arc);
  wrap.appendChild(s);
  wrap.appendChild(el("span", "ring-number", pct(probability)));
  // fill the ring on the next frame so that the change is animated (no animation when motion is reduced)
  window.requestAnimationFrame(() => window.requestAnimationFrame(() => {
    arc.setAttribute("stroke-dashoffset", String(RING_C * (1 - Math.max(0, Math.min(1, probability)))));
  }));
  const out = el("div", "ring-block");
  out.appendChild(wrap);
  out.appendChild(el("p", "ring-word ring-word-" + tone, word));
  return out;
}

// status chip: icon, full words and colour together
export function chip(view) {
  const c = el("span", "chip chip-" + view.tone);
  c.appendChild(icon(view.icon, 18, "icon chip-icon"));
  c.appendChild(el("span", "chip-text", view.name));
  return c;
}

// bottom sheet (a dialog that slides up inside the app column)
let sheetState = null;

export function openSheet(label, build, { onClose } = {}) {
  closeSheet(true);
  const root = document.getElementById("sheet-root");
  const opener = document.activeElement;
  const backdrop = el("div", "sheet-backdrop");
  const sheet = el("div", "sheet", null, { role: "dialog", "aria-modal": "true", "aria-label": label, tabindex: "-1" });
  const top = el("div", "sheet-top");
  const closeBtn = el("button", "icon-btn", null, { type: "button", "aria-label": "Close" });
  closeBtn.appendChild(icon("close", 22));
  top.appendChild(closeBtn);
  sheet.appendChild(top);
  const content = el("div", "sheet-content");
  sheet.appendChild(content);
  build(content, close);
  backdrop.appendChild(sheet);
  root.appendChild(backdrop);
  document.getElementById("app").setAttribute("data-sheet-open", "true");
  document.querySelectorAll("#screens, #tabbar, .app-header").forEach((n) => n.setAttribute("inert", ""));
  window.requestAnimationFrame(() => backdrop.classList.add("sheet-open"));

  function close(immediate) {
    if (!sheetState || sheetState.backdrop !== backdrop) return;
    sheetState = null;
    document.removeEventListener("keydown", onKey, true);
    document.querySelectorAll("#screens, #tabbar, .app-header").forEach((n) => n.removeAttribute("inert"));
    document.getElementById("app").removeAttribute("data-sheet-open");
    const done = () => {
      backdrop.remove();
      if (opener && opener.focus && !immediate) opener.focus();      // first back to where the person was ...
      if (onClose) onClose();                                          // ... then the caller may move the focus elsewhere
    };
    if (immediate === true || prefersReducedMotion()) { done(); return; }
    backdrop.classList.remove("sheet-open");
    window.setTimeout(done, 260);
  }

  function onKey(e) {
    if (e.key === "Escape") { e.preventDefault(); close(); return; }
    if (e.key !== "Tab") return;
    const items = [...sheet.querySelectorAll("a[href], button:not([disabled]), summary, input, [tabindex]:not([tabindex='-1'])")]
      .filter((n) => n.offsetParent !== null);
    if (!items.length) return;
    const first = items[0], last = items[items.length - 1];
    if (e.shiftKey && (document.activeElement === first || document.activeElement === sheet)) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }

  closeBtn.addEventListener("click", () => close());
  backdrop.addEventListener("click", (e) => { if (e.target === backdrop) close(); });
  document.addEventListener("keydown", onKey, true);
  sheetState = { backdrop, close };
  sheet.focus();
  return { close, content };
}

export function closeSheet(immediate) {
  if (sheetState) sheetState.close(immediate === true);
}
