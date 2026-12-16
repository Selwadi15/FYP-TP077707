// The species guide: search, filters and a detail sheet. The data is GET /api/species/guide, and the service worker
// keeps a copy for offline use. Server text goes through textContent.
import { icon } from "./icons.js";
import { speciesSections } from "./result.js";
import { statusView } from "./status.js";
import { STRINGS } from "./strings.js";
import { announce, chip, clear, el, fill, openSheet, toast } from "./ui.js";

const G = STRINGS.guide;
let loaded = null;                                   // the species list, kept for this visit

export async function loadGuide() {
  if (loaded) return loaded;
  const resp = await fetch("/api/species/guide");
  if (!resp.ok) throw new Error("guide " + resp.status);
  const data = await resp.json();
  if (!data || !Array.isArray(data.species)) throw new Error("guide format");
  loaded = data.species;
  return loaded;
}

function groupWord(entry) {
  return G.groupOne[entry.group] || "";
}

// The photo and its credit line. A photo that fails to load is removed and the leaf shows instead (onFail).
function photoImage(photo, alt, className, onFail) {
  const img = el("img", className, null, { alt, loading: "lazy", decoding: "async" });
  img.addEventListener("error", onFail, { once: true });
  img.src = photo.image;
  return img;
}

function creditLine(photo) {
  const p = el("p", "photo-credit");
  const a = el("a", "photo-credit-link", photo.credit, { href: photo.credit_url, target: "_blank", rel: "noopener", "aria-label": G.creditLink });
  p.appendChild(a);
  return p;
}

// the detail sheet of one species: the photo (if there is one) in the same frame as the result photo, else a leaf
export function openSpecies(entry) {
  const view = statusView(entry.iucn_status);
  const name = entry.common_name || entry.scientific_name;
  const sheet = openSheet(name, (content, close) => {
    const photo = entry.photo;
    const leaf = () => {
      const hero = el("div", "guide-hero guide-hero-" + view.tone);
      hero.appendChild(icon("leaf", 56, "icon hero-leaf"));
      return hero;
    };
    let credit = null;
    if (photo) {
      const frame = el("div", "hero hero-own guide-photo");
      // the frame takes the shape of the photo (its size is in the guide data), so nothing jumps when the photo loads
      frame.style.setProperty("--ar", photo.width && photo.height ? `${photo.width} / ${photo.height}` : "4 / 3");
      const back = el("img", "hero-back", null, { alt: "", "aria-hidden": "true" });
      back.src = photo.image;
      const front = photoImage(photo, fill(G.photoAlt, { name }), "hero-photo", () => {
        frame.replaceWith(leaf());
        if (credit) credit.remove();
      });
      frame.append(back, front);
      content.appendChild(frame);
      credit = creditLine(photo);
      content.appendChild(credit);
    } else {
      content.appendChild(leaf());
    }

    const head = el("div", "result-head");
    head.appendChild(el("h2", "result-name", name, { tabindex: "-1" }));
    head.appendChild(el("p", "result-sci", entry.scientific_name));
    if (G.groups[entry.group]) head.appendChild(el("p", "result-sub", fill(G.groupLine, { group: G.groups[entry.group] })));
    content.appendChild(head);

    const status = el("div", "status-block status-" + view.tone);
    status.appendChild(chip(view));
    status.appendChild(el("p", "status-meaning", view.meaning));
    content.appendChild(status);

    content.appendChild(speciesSections({ species_info: entry }, view));

    const actions = el("div", "sheet-actions");
    const done = el("button", "btn btn-secondary btn-block", STRINGS.result.close, { type: "button" });
    done.addEventListener("click", () => close());
    actions.appendChild(done);
    content.appendChild(actions);
  });
  const heading = sheet.content.querySelector("h2");
  if (heading) heading.focus();
}

// For the history screen: open a species by its scientific name. Says so, in plain words, if the guide is not available.
export async function openSpeciesByName(scientificName) {
  try {
    const list = await loadGuide();
    const entry = list.find((s) => s.scientific_name === scientificName);
    if (entry) openSpecies(entry);
  } catch (e) {
    toast(G.error);
  }
}

// the screen
export function initGuide(root) {
  const heading = el("h2", "screen-title", G.heading, { tabindex: "-1" });
  const intro = el("p", "screen-intro", G.intro);

  const searchWrap = el("div", "search");
  searchWrap.appendChild(icon("search", 20, "icon search-icon"));
  const search = el("input", "search-input", null, {
    id: "guide-search", type: "search", placeholder: G.searchPlaceholder, "aria-label": G.searchLabel,
    autocomplete: "off", autocapitalize: "off", spellcheck: "false", enterkeyhint: "search",
  });
  searchWrap.appendChild(search);

  const filters = el("div", "filters");
  const statusRow = el("div", "chip-row", null, { role: "group", "aria-label": G.statusLabel });
  const groupRow = el("div", "chip-row", null, { role: "group", "aria-label": G.groupLabel });
  filters.appendChild(statusRow);
  filters.appendChild(groupRow);

  const count = el("p", "guide-count", "", { role: "status" });
  const list = el("ul", "species-list");
  const holder = el("div", "guide-holder");                // loading, error and empty states
  root.append(heading, intro, searchWrap, filters, count, holder, list);

  const state = { text: "", status: "all", groups: new Set() };
  const statusButtons = {};
  const groupButtons = {};

  function pill(label, pressed, onClick) {
    const b = el("button", "filter-chip", label, { type: "button", "aria-pressed": String(pressed) });
    b.addEventListener("click", onClick);
    return b;
  }
  ["all", "threatened", "other"].forEach((key) => {
    statusButtons[key] = pill(G.status[key], key === "all", () => { state.status = key; sync(); render(); });
    statusRow.appendChild(statusButtons[key]);
  });
  ["Mammals", "Birds", "Reptiles"].forEach((key) => {
    groupButtons[key] = pill(G.groups[key], false, () => {
      if (state.groups.has(key)) state.groups.delete(key); else state.groups.add(key);
      sync(); render();
    });
    groupRow.appendChild(groupButtons[key]);
  });

  function sync() {
    Object.entries(statusButtons).forEach(([k, b]) => b.setAttribute("aria-pressed", String(state.status === k)));
    Object.entries(groupButtons).forEach(([k, b]) => b.setAttribute("aria-pressed", String(state.groups.has(k))));
  }

  function matches(s) {
    if (state.status !== "all" && statusView(s.iucn_status).threatened !== (state.status === "threatened")) return false;
    if (state.groups.size && !state.groups.has(s.group)) return false;
    if (state.text) {
      const hay = ((s.common_name || "") + " " + s.scientific_name).toLowerCase();
      if (!hay.includes(state.text)) return false;
    }
    return true;
  }

  function card(s) {
    const view = statusView(s.iucn_status);
    const li = el("li");
    const b = el("button", "species-card", null, { type: "button", "aria-label": fill(G.open, { name: s.common_name || s.scientific_name }) });
    const tile = el("span", "species-tile species-tile-" + view.tone);
    tile.appendChild(icon("leaf", 24));                 // stays under the photo, so it shows if the photo does not load
    if (s.photo) {                                       // the small photo, fitted in the tile; the leaf stays if it fails
      tile.classList.add("species-tile-photo");
      const img = el("img", "species-thumb", null, { alt: "", loading: "lazy", decoding: "async" });
      img.addEventListener("error", () => { img.remove(); tile.classList.remove("species-tile-photo"); }, { once: true });
      img.src = s.photo.thumb;
      tile.appendChild(img);
    }
    const text = el("span", "species-text");
    text.appendChild(el("span", "species-name", s.common_name || s.scientific_name));
    text.appendChild(el("span", "species-sci", s.scientific_name));
    const meta = el("span", "species-meta");
    if (groupWord(s)) meta.appendChild(el("span", "species-group", groupWord(s)));
    meta.appendChild(chip(view));
    text.appendChild(meta);
    b.append(tile, text);
    b.addEventListener("click", () => openSpecies(s));
    li.appendChild(b);
    return li;
  }

  function showHolder(node) {
    clear(holder);
    if (node) holder.appendChild(node);
  }

  function render() {
    if (!loaded) return;
    const shown = loaded.filter(matches);
    clear(list);
    shown.forEach((s) => list.appendChild(card(s)));
    const text = shown.length === 1 ? G.countOne : fill(G.count, { n: shown.length });
    count.textContent = text;
    if (!shown.length) {
      const box = el("div", "card empty-card");
      box.appendChild(icon("search", 40, "icon soon-icon"));
      box.appendChild(el("h3", "empty-title", G.emptyTitle));
      box.appendChild(el("p", null, G.emptyText));
      const clearBtn = el("button", "btn btn-secondary", G.clearFilters, { type: "button" });
      clearBtn.addEventListener("click", () => {
        state.text = ""; state.status = "all"; state.groups.clear(); search.value = "";
        sync(); render(); search.focus();
      });
      box.appendChild(clearBtn);
      showHolder(box);
    } else {
      showHolder(null);
    }
    announce(text);
  }

  async function show() {
    if (loaded) { render(); return; }
    clear(list);
    count.textContent = "";
    const wait = el("div", "skeleton-stack", null, { "aria-hidden": "true" });
    for (let i = 0; i < 5; i += 1) wait.appendChild(el("div", "skeleton skeleton-row"));
    showHolder(wait);
    announce(G.loading);
    try {
      await loadGuide();
      render();
    } catch (e) {
      const box = el("div", "card empty-card");
      box.appendChild(icon("offline", 40, "icon soon-icon"));
      box.appendChild(el("p", "message-error", G.error));
      const retry = el("button", "btn btn-primary", G.retry, { type: "button" });
      retry.addEventListener("click", show);
      box.appendChild(retry);
      showHolder(box);
    }
  }

  let timer = null;
  search.addEventListener("input", () => {
    window.clearTimeout(timer);
    timer = window.setTimeout(() => { state.text = search.value.trim().toLowerCase(); render(); }, 120);
  });

  return { heading, onShow: show };
}
