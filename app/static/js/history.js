// History: the last photos you identified, kept on this device only (IndexedDB). An entry has the time, species,
// status, confidence, a 96 px copy of the photo and, if the browser allows, a 640 px copy. Both are redrawn through a
// canvas, so they have no EXIF. No location is stored and nothing is sent. "Clear history" removes it all.
import { apiFetch, loadSession } from "./api.js";
import { foundHere, forgetFound, rememberFound } from "./found.js";
import { icon } from "./icons.js";
import { loadGuide, openSpeciesByName } from "./guide.js";
import { HISTORY_MAX, historyAdd, historyAll, historyClear } from "./queue.js";
import { confidenceLevel, REASON_ICON } from "./result.js";
import { codeOf, statusView } from "./status.js";
import { STRINGS } from "./strings.js";
import { chip, clear, disclosure, el, fill, openSheet, pct, toast } from "./ui.js";

const H = STRINGS.history;
const U = STRINGS.unsure;
const THUMB = 96;
const PHOTO_PX = 640;                          // long side of the larger copy
const MIN_FREE_BYTES = 8 * 1024 * 1024;        // below this much free space the larger copy is not even tried
const listeners = new Set();

async function bitmapOf(blob) {
  return createImageBitmap(blob, { imageOrientation: "from-image" });
}

function toJpeg(canvas, quality) {
  return new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", quality));
}

// A square 96 px copy of the middle of the photo. Redrawing the photo in a canvas drops every metadata block.
export async function makeThumbnail(blob) {
  try {
    const bmp = await bitmapOf(blob);
    const side = Math.min(bmp.width, bmp.height);
    const canvas = document.createElement("canvas");
    canvas.width = THUMB;
    canvas.height = THUMB;
    canvas.getContext("2d").drawImage(bmp, (bmp.width - side) / 2, (bmp.height - side) / 2, side, side, 0, 0, THUMB, THUMB);
    if (bmp.close) bmp.close();
    return await toJpeg(canvas, 0.8);
  } catch (e) {
    return null;
  }
}

// The whole photo, at most 640 px on the long side (never enlarged), as JPEG. Returns {blob, w, h} or null.
export async function makePhotoCopy(blob) {
  try {
    const bmp = await bitmapOf(blob);
    const scale = Math.min(1, PHOTO_PX / Math.max(bmp.width, bmp.height));
    const w = Math.max(1, Math.round(bmp.width * scale));
    const h = Math.max(1, Math.round(bmp.height * scale));
    const canvas = document.createElement("canvas");
    canvas.width = w;
    canvas.height = h;
    canvas.getContext("2d").drawImage(bmp, 0, 0, w, h);
    if (bmp.close) bmp.close();
    const out = await toJpeg(canvas, 0.8);
    return out ? { blob: out, w, h } : null;
  } catch (e) {
    return null;
  }
}

async function roomForPhoto() {
  try {
    if (!navigator.storage || !navigator.storage.estimate) return true;
    const { usage, quota } = await navigator.storage.estimate();
    if (!quota) return true;
    return quota - (usage || 0) > MIN_FREE_BYTES;
  } catch (e) {
    return true;
  }
}

// Save in three steps: the whole entry, then the entry without the larger photo (if the browser refuses, for example when
// the storage is full), then nothing. An entry saved without the larger photo shows the "not kept" note.
export async function saveEntry(entry) {
  try {
    await historyAdd(entry);
    return "full";
  } catch (e) {
    if (!entry.photo) return "none";
  }
  const { photo, photo_w, photo_h, ...small } = entry;
  try {
    await historyAdd(small);
    return "thumb";
  } catch (e) {
    return "none";
  }
}

// Called after every answer from the server. Never throws: the history is a convenience, not part of identifying.
export async function recordHistory(data, photoBlob) {
  try {
    const top = data.top_k[0];
    const confirmed = data.status === "confirmed";
    if (confirmed) rememberFound(top.species, top.common_name);          // the count of species found, kept on this device
    const entry = {
      v: 2,
      created: Date.now(),
      status: confirmed ? "confirmed" : "unconfirmed",
      species: top.species,
      common_name: top.common_name || null,
      status_code: confirmed ? codeOf(data) : null,
      probability: top.probability,
      threshold: data.threshold,
      thumb: photoBlob ? await makeThumbnail(photoBlob) : null,
    };
    if (!confirmed) {
      entry.reasons = (data.reasons || []).map((r) => ({ code: r.code, text: r.text }));
      entry.tip = data.tip || null;
    }
    if (photoBlob && await roomForPhoto()) {
      const copy = await makePhotoCopy(photoBlob);
      if (copy) { entry.photo = copy.blob; entry.photo_w = copy.w; entry.photo_h = copy.h; }
    }
    await saveEntry(entry);
    listeners.forEach((fn) => fn());
  } catch (e) {
    /* IndexedDB is not available: the app works without a history */
  }
}

function dateText(ms) {
  return new Date(ms).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

// the sheet of one entry
async function openEntry(e) {
  const confirmed = e.status === "confirmed";
  const name = e.common_name || e.species;
  const view = confirmed ? statusView(e.status_code) : null;
  let speciesPhoto = null;                                   // the guide photo, only for a confirmed entry
  if (confirmed && e.photo) {
    try {
      const entry = (await loadGuide()).find((s) => s.scientific_name === e.species);
      speciesPhoto = entry && entry.photo ? entry.photo : null;
    } catch (err) {
      speciesPhoto = null;
    }
  }
  const urls = [];
  const own = (blob) => { const u = URL.createObjectURL(blob); urls.push(u); return u; };

  openSheet(confirmed ? name : H.notSure, (content, close) => {
    // the picture
    const frame = el("div", "hero hero-own");
    const back = el("img", "hero-back", null, { alt: "", "aria-hidden": "true" });
    const front = el("img", "hero-photo", null, { alt: H.yourPhotoAlt });
    const credit = el("p", "photo-credit");
    credit.hidden = true;

    function setImage(src, ratio, alt) {
      frame.style.setProperty("--ar", ratio);
      back.src = src;
      front.src = src;
      front.alt = alt;
    }
    function showYours() {
      setImage(own(e.photo), `${e.photo_w} / ${e.photo_h}`, H.yourPhotoAlt);
      credit.hidden = true;
    }
    function showSpecies() {
      const p = speciesPhoto;
      setImage(p.image, p.width && p.height ? `${p.width} / ${p.height}` : "4 / 3", fill(H.speciesPhotoAlt, { name }));
      clear(credit);
      credit.appendChild(el("a", "photo-credit-link", p.credit, { href: p.credit_url, target: "_blank", rel: "noopener" }));
      credit.hidden = false;
    }

    if (e.photo) {
      frame.append(back, front);
      showYours();
      content.appendChild(frame);
      content.appendChild(credit);
      if (speciesPhoto) {
        const sw = el("div", "photo-toggle", null, { role: "group", "aria-label": H.sheetPhotoSwitch });
        const a = el("button", "photo-toggle-btn", H.yourPhoto, { type: "button", "aria-pressed": "true" });
        const b = el("button", "photo-toggle-btn", H.speciesPhoto, { type: "button", "aria-pressed": "false" });
        a.addEventListener("click", () => { a.setAttribute("aria-pressed", "true"); b.setAttribute("aria-pressed", "false"); showYours(); });
        b.addEventListener("click", () => { b.setAttribute("aria-pressed", "true"); a.setAttribute("aria-pressed", "false"); showSpecies(); });
        sw.append(a, b);
        content.appendChild(sw);
      }
    } else {                                                 // an older entry, or one the browser would not store in full
      const box = el("div", "history-small");
      if (e.thumb) {
        const img = el("img", "history-small-img", null, { alt: "", width: String(THUMB), height: String(THUMB) });
        img.src = own(e.thumb);
        box.appendChild(img);
      } else {
        const none = el("span", "history-small-img history-thumb-empty");
        none.appendChild(icon("leaf", 40));
        box.appendChild(none);
      }
      box.appendChild(el("p", "info-small", H.notKept));
      content.appendChild(box);
    }

    // the words
    const head = el("div", "result-head");
    head.appendChild(el("h2", "result-name", confirmed ? name : H.notSure, { tabindex: "-1" }));
    if (confirmed) head.appendChild(el("p", "result-sci", e.species));
    else head.appendChild(el("p", "result-sub", fill(H.closest, { name })));
    content.appendChild(head);

    const level = confidenceLevel(e.probability, e.threshold);
    content.appendChild(el("p", "history-conf history-conf-" + level.tone + " history-sheet-conf", fill(H.line, { word: level.word, pct: pct(e.probability) })));
    content.appendChild(el("p", "info-small history-sheet-date", fill(H.dateLine, { date: dateText(e.created) })));

    if (confirmed) {
      const status = el("div", "status-block status-" + view.tone);
      status.appendChild(chip(view));
      status.appendChild(el("p", "status-meaning", view.meaning));
      content.appendChild(status);
    } else {
      content.appendChild(el("p", "info-small history-sheet-date", H.noAlertSent));
      const reasons = e.reasons && e.reasons.length ? e.reasons : null;
      if (reasons) {
        content.appendChild(el("h3", "block-title", U.whyTitle));
        const why = el("div", "card-stack");
        reasons.forEach((r) => {
          const card = el("div", "mini-card");
          card.appendChild(icon(REASON_ICON[r.code] || "info", 22, "icon mini-icon"));
          card.appendChild(el("p", null, r.text));
          why.appendChild(card);
        });
        content.appendChild(why);
        if (e.tip) {
          content.appendChild(el("h3", "block-title", U.tipTitle));
          const tip = el("div", "mini-card mini-card-tip");
          tip.appendChild(icon("bulb", 22, "icon mini-icon"));
          tip.appendChild(el("p", null, e.tip));
          content.appendChild(tip);
        }
      } else {
        content.appendChild(el("p", "info-text", H.unconfirmedNote));
      }
    }

    const actions = el("div", "sheet-actions");
    if (confirmed) {
      const more = el("button", "btn btn-primary btn-block", H.openSpecies, { type: "button" });
      more.addEventListener("click", () => openSpeciesByName(e.species));
      actions.appendChild(more);
    }
    const done = el("button", "btn btn-secondary btn-block", STRINGS.result.close, { type: "button" });
    done.addEventListener("click", () => close());
    actions.appendChild(done);
    content.appendChild(actions);
  }, { onClose: () => urls.forEach((u) => URL.revokeObjectURL(u)) });
}

export function initHistory(root) {
  const heading = el("h2", "screen-title", H.heading, { tabindex: "-1" });

  const note = el("div", "card note-card");
  note.appendChild(icon("lock", 22, "icon note-icon-accent"));
  const noteText = el("div");
  noteText.appendChild(el("p", "note-strong", H.deviceNote));
  noteText.appendChild(el("p", "info-small", fill(H.keepNote, { n: HISTORY_MAX })));
  note.appendChild(noteText);

  const found = el("div", "card found-card");
  const holder = el("div");
  const list = el("ul", "history-list");
  const clearRow = el("div", "clear-row");
  root.append(heading, note, found, holder, list, clearRow);

  let urls = [];

  function row(e) {
    const confirmed = e.status === "confirmed";
    const open = el("button", "history-item", null, { type: "button" });
    let thumb;
    if (e.thumb) {
      const url = URL.createObjectURL(e.thumb);
      urls.push(url);
      thumb = el("img", "history-thumb", null, { alt: "", width: String(THUMB), height: String(THUMB) });
      thumb.src = url;
    } else {
      thumb = el("span", "history-thumb history-thumb-empty");
      thumb.appendChild(icon("leaf", 28));
    }
    const text = el("span", "history-text");
    const name = e.common_name || e.species;
    text.appendChild(el("span", "history-name", confirmed ? name : H.notSure));
    if (confirmed) text.appendChild(el("span", "species-sci", e.species));
    else text.appendChild(el("span", "info-small", fill(H.closest, { name })));
    const level = confidenceLevel(e.probability, e.threshold);
    text.appendChild(el("span", "history-conf history-conf-" + level.tone, fill(H.line, { word: level.word, pct: pct(e.probability) })));
    if (confirmed) {
      const meta = el("span", "species-meta");
      meta.appendChild(chip(statusView(e.status_code)));
      text.appendChild(meta);
    }
    text.appendChild(el("span", "info-small", dateText(e.created)));
    open.append(thumb, text);
    open.setAttribute("aria-label", H.openEntry + ": " + (confirmed ? name : H.notSure));
    open.addEventListener("click", () => openEntry(e));
    const li = el("li");
    li.appendChild(open);
    return li;
  }

  function showClear(count) {
    clear(clearRow);
    if (!count) return;
    const ask = el("div", "clear-ask");
    ask.hidden = true;
    const btn = el("button", "btn btn-secondary", H.clear, { type: "button" });
    btn.prepend(icon("trash", 18, "icon btn-icon"));
    ask.appendChild(el("p", "note-strong", H.clearAsk));
    const yes = el("button", "btn btn-primary btn-small", H.clearYes, { type: "button" });
    const no = el("button", "btn btn-ghost btn-small", H.clearNo, { type: "button" });
    const row2 = el("div", "clear-buttons");
    row2.append(yes, no);
    ask.appendChild(row2);
    btn.addEventListener("click", () => { btn.hidden = true; ask.hidden = false; yes.focus(); });
    no.addEventListener("click", () => { ask.hidden = true; btn.hidden = false; btn.focus(); });
    yes.addEventListener("click", async () => {
      try { await historyClear(); } catch (e) { /* nothing to clear */ }
      forgetFound();
      toast(H.cleared);
      refresh();
      heading.focus();
    });
    clearRow.append(btn, ask);
  }

  // "Species you've found": from the account when signed in, otherwise from this device
  let foundRun = 0;
  async function renderFound() {
    const mine = ++foundRun;
    const user = await loadSession();
    let rows = null;
    let fromAccount = false;
    if (user) {
      try {
        const resp = await apiFetch("/api/me/species");
        if (resp.ok) { rows = (await resp.json()).species; fromAccount = true; }
      } catch (e) { /* falls back to this device */ }
    }
    if (!rows) rows = foundHere();
    let total = null;
    try { total = (await loadGuide()).length; } catch (e) { /* the guide is not available offline the first time */ }
    if (mine !== foundRun) return;
    clear(found);
    found.appendChild(el("h3", "about-title", H.foundTitle));
    if (!rows.length) {
      found.appendChild(el("p", null, H.foundNone));
    } else {
      found.appendChild(el("p", "found-number", total ? fill(H.foundOf, { n: rows.length, total }) : fill(H.foundOne, { n: rows.length })));
      const names = el("ul", "found-list");
      rows.forEach((r) => names.appendChild(el("li", null, r.common_name ? r.common_name + " (" + r.scientific_name + ")" : r.scientific_name)));
      found.appendChild(disclosure(H.foundShow, names, false));
    }
    found.appendChild(el("p", "info-small", fromAccount ? H.foundAccount : H.foundDevice));
  }

  async function refresh() {
    renderFound();
    urls.forEach((u) => URL.revokeObjectURL(u));
    urls = [];
    clear(list);
    clear(holder);
    let items = [];
    try {
      items = await historyAll();
    } catch (e) {
      holder.appendChild(el("p", "message-error", H.unavailable));
      showClear(0);
      return;
    }
    items.sort((a, b) => b.created - a.created);
    if (!items.length) {
      const box = el("div", "card empty-card");
      box.appendChild(icon("history", 40, "icon soon-icon"));
      box.appendChild(el("h3", "empty-title", H.emptyTitle));
      box.appendChild(el("p", null, H.emptyText));
      holder.appendChild(box);
    }
    items.forEach((e) => list.appendChild(row(e)));
    showClear(items.length);
  }

  listeners.add(refresh);
  return { heading, onShow: refresh };
}
