// Kenali icons and logo: simple shapes drawn for this app, as inline SVG. No outside files.
// The markup below is constant text written here, never data from the server. This is the only file that sets
// innerHTML (tests/test_ui_files.py checks that).

const NS = "http://www.w3.org/2000/svg";

const ICONS = {
  scan: '<path d="M4 9V6a2 2 0 0 1 2-2h3M15 4h3a2 2 0 0 1 2 2v3M20 15v3a2 2 0 0 1-2 2h-3M9 20H6a2 2 0 0 1-2-2v-3"/><circle cx="12" cy="12" r="3"/>',
  camera: '<rect x="3" y="7" width="18" height="12" rx="3"/><path d="M8.5 7l1.2-2h4.6l1.2 2"/><circle cx="12" cy="13" r="3.2"/>',
  gallery: '<rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="9" cy="10" r="1.8"/><path d="M4 18l5-5 4 4 3-3 4 4"/>',
  map: '<path d="M3.5 6.5l5.5-2 6 2 5.5-2v13l-5.5 2-6-2-5.5 2z"/><path d="M9 4.5v13M15 6.5v13"/>',
  flag: '<path d="M6 21V4M6 5h11l-2.5 4L17 13H6"/>',
  pin: '<path d="M12 21s-6.5-5.6-6.5-11a6.5 6.5 0 0 1 13 0c0 5.4-6.5 11-6.5 11z"/><circle cx="12" cy="10" r="2.4"/>',
  leaf: '<path d="M5 19C5 10 10.5 5 19.5 4.5 19.5 13.5 14.5 19 5 19z"/><path d="M5 19l8-8"/>',
  paw: '<g fill="currentColor" stroke="none"><circle cx="6.5" cy="10.5" r="1.9"/><circle cx="10.5" cy="6.5" r="1.9"/><circle cx="15.5" cy="6.5" r="1.9"/><circle cx="19" cy="10.5" r="1.9"/></g><path d="M8.5 18c0-3 2.4-5.4 4.5-5.4s4.5 2.4 4.5 5.4c0 1.6-1.5 2.1-2.8 1.6-.6-.2-1.1-.3-1.7-.3s-1.1.1-1.7.3c-1.3.5-2.8 0-2.8-1.6z"/>',
  history: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
  bell: '<path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 1.5h-15z"/><path d="M10 20.5a2 2 0 0 0 4 0"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5"/><circle cx="12" cy="7.8" r="0.7" fill="currentColor" stroke="none"/>',
  close: '<path d="M6 6l12 12M18 6L6 18"/>',
  chevron: '<path d="M6 9l6 6 6-6"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  warning: '<path d="M12 4l9 16H3z"/><path d="M12 10v4.5"/><circle cx="12" cy="17.3" r="0.7" fill="currentColor" stroke="none"/>',
  offline: '<path d="M3 3l18 18"/><path d="M5.5 10.5a10 10 0 0 1 4-2.3M18.5 10.5a10 10 0 0 0-3.2-2"/><path d="M8.5 13.8a5.5 5.5 0 0 1 2.4-1.2M15.5 13.8a5.5 5.5 0 0 0-1.3-1"/><circle cx="12" cy="17.5" r="1" fill="currentColor" stroke="none"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>',
  person: '<circle cx="12" cy="8" r="3.6"/><path d="M4.5 20c0-4 3.4-6.5 7.5-6.5s7.5 2.5 7.5 6.5"/>',
  lock: '<rect x="5" y="11" width="14" height="9" rx="2.5"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
  trash: '<path d="M4 7h16M9 7V4.5h6V7M6.5 7l1 13h9l1-13M10 11v5M14 11v5"/>',
  refresh: '<path d="M20 11a8 8 0 0 0-14-4.5L4 9M4 4v5h5M4 13a8 8 0 0 0 14 4.5L20 15M20 20v-5h-5"/>',
  external: '<path d="M14 4h6v6M20 4l-9 9"/><path d="M18 14v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4"/>',
  // reasons for an unconfirmed result
  gauge: '<path d="M4 16a8 8 0 0 1 16 0"/><path d="M12 16l3.5-4.5"/>',
  pair: '<path d="M3 17c0-4 3-6.5 8-7 0 4.4-3 7-8 7z"/><path d="M13 20c0-4 3-6.5 8-7 0 4.4-3 7-8 7z"/>',
  balance: '<path d="M12 4v16M7 20h10M5 8h14"/><path d="M5 8l-2.5 6a2.8 2.8 0 0 0 5 0zM19 8l-2.5 6a2.8 2.8 0 0 0 5 0z"/>',
  spread: '<g fill="currentColor" stroke="none"><circle cx="6" cy="8" r="1.7"/><circle cx="14" cy="6" r="1.7"/><circle cx="18" cy="13" r="1.7"/><circle cx="9" cy="14" r="1.7"/><circle cx="14" cy="18" r="1.7"/></g>',
  bulb: '<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.6 10.8c.7.6 1.1 1.3 1.1 2.2h5c0-.9.4-1.6 1.1-2.2A6 6 0 0 0 12 3z"/>',
  // conservation status, each with its own shape so colour is never the only clue
  "status-cr": '<path d="M8.3 3h7.4L21 8.3v7.4L15.7 21H8.3L3 15.7V8.3z"/><path d="M12 8v5"/><circle cx="12" cy="16" r="0.8" fill="currentColor" stroke="none"/>',
  "status-en": '<path d="M12 2.5l9.5 9.5-9.5 9.5L2.5 12z"/><path d="M12 8v5"/><circle cx="12" cy="15.8" r="0.8" fill="currentColor" stroke="none"/>',
  "status-vu": '<path d="M12 4l9 16H3z"/><path d="M12 10v4.5"/><circle cx="12" cy="17.3" r="0.7" fill="currentColor" stroke="none"/>',
  "status-nt": '<circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 1 0 18z" fill="currentColor"/>',
  "status-lc": '<circle cx="12" cy="12" r="9"/><path d="M8 15.5c0-4 2.6-6.6 7-7 0 4.4-2.6 7-7 7z"/><path d="M8 15.5l4-4"/>',
  "status-na": '<circle cx="12" cy="12" r="9"/><path d="M9.7 9.5a2.4 2.4 0 1 1 3.4 2.2c-.7.4-1.1.9-1.1 1.8"/><circle cx="12" cy="16.6" r="0.8" fill="currentColor" stroke="none"/>',
  "status-ex": '<circle cx="12" cy="12" r="9"/><path d="M8.5 8.5l7 7M15.5 8.5l-7 7"/>'
};

function svg(markup, className, size, viewBox) {
  const node = document.createElementNS(NS, "svg");
  node.setAttribute("viewBox", viewBox);
  node.setAttribute("aria-hidden", "true");
  node.setAttribute("focusable", "false");
  if (size) {
    node.setAttribute("width", String(size));
    node.setAttribute("height", String(size));
  }
  if (className) node.setAttribute("class", className);
  node.innerHTML = markup;
  return node;
}

export function icon(name, size = 24, className = "icon") {
  const node = svg(ICONS[name] || ICONS.info, className, size, "0 0 24 24");
  node.setAttribute("fill", "none");
  node.setAttribute("stroke", "currentColor");
  node.setAttribute("stroke-width", "1.9");
  node.setAttribute("stroke-linecap", "round");
  node.setAttribute("stroke-linejoin", "round");
  return node;
}

// The Kenali mark: a leaf with a small lens at its centre, a leaf that sees. Drawn on a 100 by 100 grid.
// The same outline is used to draw the app icons (see the PNG files in static/icons).
const LOGO = '<path d="M50 6C86 30 86 66 50 92C14 66 14 30 50 6Z" fill="currentColor"/>' +
  '<path d="M50 92V62" fill="none" stroke="var(--logo-cut, #14452F)" stroke-width="5" stroke-linecap="round"/>' +
  '<circle cx="50" cy="45" r="14" fill="var(--logo-cut, #14452F)"/>' +
  '<circle cx="50" cy="45" r="7" fill="currentColor"/>' +
  '<path d="M33 66L43 58M67 66L57 58" fill="none" stroke="var(--logo-cut, #14452F)" stroke-width="4" stroke-linecap="round"/>';

export function logo(size = 64, className = "logo") {
  const node = svg(LOGO, className, size, "0 0 100 100");
  node.setAttribute("role", "img");
  node.removeAttribute("aria-hidden");
  return node;
}
