// The result of an identification, as a sheet over the app: confirmed (name, ring, status, species text) or not
// confirmed (why, a tip, possible matches). Server text goes through textContent.
import { correctionPanel } from "./correction.js";
import { icon } from "./icons.js";
import { codeLine, statusView } from "./status.js";
import { STRINGS } from "./strings.js";
import { chip, clear, disclosure, el, fill, openSheet, pct, ring } from "./ui.js";

const VERY_CONFIDENT = 0.85;                        // from here on: "Very confident". Below the server threshold: "Not sure".
export const REASON_ICON = { low_confidence: "gauge", look_alike_pair: "pair", close_call: "balance", spread_out: "spread" };

export function confidenceLevel(probability, threshold) {
  const C = STRINGS.confidence;
  if (probability >= VERY_CONFIDENT) return { word: C.very, tone: "high" };
  if (probability >= threshold) return { word: C.fair, tone: "mid" };
  return { word: C.unsure, tone: "low" };
}

// Common names that start with a proper name keep their capital letter ("a Bornean orangutan"), the others do not ("a gaur").
const PROPER_FIRST_WORDS = ["Oriental", "Asian", "Bornean", "North", "Lar", "Horsfield's", "Philippine", "Storm's", "Wallace's"];

// "Likely a gaur, high confidence". A confirmed result is at least fairly confident, so the words are high or medium.
export function plainLine(data, level) {
  const R = STRINGS.result;
  const top = data.top_k[0];
  let name = top.species;                                          // no common name: the scientific name, as it is
  if (data.common_name) {
    const first = data.common_name.split(" ")[0];
    const text = PROPER_FIRST_WORDS.includes(first) ? data.common_name : data.common_name.charAt(0).toLowerCase() + data.common_name.slice(1);
    name = (/^[aeiou]/i.test(text) ? "an " : "a ") + text;
  }
  return fill(R.likely, { name, level: level.tone === "high" ? R.levelHigh : R.levelMedium });
}

function hero(photoUrl) {
  const box = el("div", "hero");
  if (!photoUrl) {
    box.classList.add("hero-empty");
    box.appendChild(icon("leaf", 56, "icon hero-leaf"));
    return box;
  }
  const back = el("img", "hero-back", null, { alt: "", "aria-hidden": "true" });
  back.src = photoUrl;
  const front = el("img", "hero-photo", null, { alt: STRINGS.result.heroAlt });
  front.src = photoUrl;
  box.appendChild(back);
  box.appendChild(front);
  return box;
}

function textBlock(text) {
  return el("p", "info-text", text);
}

// Also used by the species guide (js/guide.js), which passes {species_info} and no model version.
export function speciesSections(data, view) {
  const R = STRINGS.result;
  const info = data.species_info || {};
  const sections = [];
  if (info.description) sections.push([R.sections.about, textBlock(info.description)]);
  if (info.habitat) sections.push([R.sections.habitat, textBlock(info.habitat)]);
  if (info.diet) sections.push([R.sections.diet, textBlock(info.diet)]);
  if (info.look_alike) {
    const la = info.look_alike;
    const box = el("div");
    const who = la.common_name ? la.common_name + " (" + la.scientific_name + ")" : la.scientific_name;
    if (who) box.appendChild(textBlock(fill(R.tellApartWho, { who })));
    if (la.note) box.appendChild(textBlock(la.note));
    sections.push([R.sections.tellApart, box]);
  }
  const links = el("div", "link-row");
  [["iucn_redlist", R.links.iucn], ["inaturalist", R.links.inaturalist]].forEach(([key, label]) => {
    const url = info.links && info.links[key];
    if (url && url.startsWith("https://")) {                       // links are built by the server from the scientific name
      const a = el("a", "link-btn", label, { target: "_blank", rel: "noopener noreferrer" });
      a.href = url;
      a.appendChild(icon("external", 16, "icon link-icon"));
      links.appendChild(a);
    }
  });
  if (links.childNodes.length) sections.push([R.sections.learn, links]);

  const details = el("div");
  const line = codeLine(view);
  if (line) details.appendChild(el("p", "info-small", line));
  if (data.model_version) details.appendChild(el("p", "info-small", fill(R.model, { v: data.model_version })));
  if (data.location_used) details.appendChild(el("p", "info-small", R.locationUsed));
  sections.push([R.sections.details, details]);

  const wrap = el("div", "sections");
  sections.forEach(([title, body], i) => wrap.appendChild(disclosure(title, body, i === 0 && title !== R.sections.details)));
  return wrap;
}

function buildConfirmed(content, data, ctx) {
  const R = STRINGS.result;
  const top = data.top_k[0];
  const view = statusView(data.iucn_status);
  const level = confidenceLevel(top.probability, data.threshold);

  content.appendChild(hero(ctx.photoUrl));
  const head = el("div", "result-head");
  head.appendChild(el("h2", "result-name", data.common_name || top.species, { tabindex: "-1" }));
  head.appendChild(el("p", "result-plain", plainLine(data, level)));
  head.appendChild(el("p", "result-sci", top.species));
  content.appendChild(head);

  content.appendChild(ring(top.probability, level.word, level.tone,
    fill(STRINGS.confidence.ring, { pct: Math.round(top.probability * 100), word: level.word })));

  const status = el("div", "status-block status-" + view.tone);
  status.appendChild(el("p", "status-label", R.statusLabel));       // the words come first, the colour and icon only add to them
  status.appendChild(chip(view));
  status.appendChild(el("p", "status-meaning", view.meaning));
  content.appendChild(status);

  if (data.alert_triggered) {
    // The wording does not claim that anyone was alerted, and it is the same for a first report and a repeat report.
    const note = data.scan_id !== null && data.scan_id !== undefined ? R.threatenedNote : R.threatenedNoSave;
    const box = el("div", "note note-caution");
    box.appendChild(icon("bell", 20, "icon note-icon"));
    box.appendChild(el("p", null, note));
    content.appendChild(box);
  }

  content.appendChild(speciesSections(data, view));
  const wrong = correctionPanel(data);
  if (wrong) content.appendChild(wrong);
  content.appendChild(actions(ctx, null));
}

function buildUnconfirmed(content, data, ctx) {
  const U = STRINGS.unsure;
  const top = data.top_k[0];

  content.appendChild(hero(ctx.photoUrl));
  const head = el("div", "result-head");
  head.appendChild(el("h2", "result-name", U.title, { tabindex: "-1" }));
  head.appendChild(el("p", "result-sub", U.noAlert));
  content.appendChild(head);

  // what to do next, with the retake button where it is seen first
  const next = el("div", "card unsure-next");
  next.appendChild(el("p", "unsure-message", U.message));
  const retakeNow = el("button", "btn btn-primary btn-block", U.retake, { type: "button" });
  retakeNow.prepend(icon("camera", 20, "icon btn-icon"));
  retakeNow.addEventListener("click", () => ctx.close(false, "retake"));
  next.appendChild(retakeNow);
  content.appendChild(next);

  content.appendChild(el("h3", "block-title", U.whyTitle));
  const why = el("div", "card-stack");
  const reasons = data.reasons && data.reasons.length
    ? data.reasons
    : [{ code: "low_confidence", text: fill(U.fallbackWhy, { pct: pct(top.probability), need: pct(data.threshold) }) }];
  reasons.forEach((r) => {
    const card = el("div", "mini-card");
    card.appendChild(icon(REASON_ICON[r.code] || "info", 22, "icon mini-icon"));
    card.appendChild(el("p", null, r.text));
    why.appendChild(card);
  });
  content.appendChild(why);

  content.appendChild(el("h3", "block-title", U.tipTitle));
  const tip = el("div", "mini-card mini-card-tip");
  tip.appendChild(icon("bulb", 22, "icon mini-icon"));
  tip.appendChild(el("p", null, data.tip || U.fallbackTip));
  content.appendChild(tip);

  content.appendChild(el("h3", "block-title", U.matchesTitle));
  content.appendChild(el("p", "info-small", U.notConfirmed));
  const list = el("ul", "matches");
  data.top_k.forEach((t) => {
    const li = el("li", "match");
    const label = el("div", "match-label");
    label.appendChild(el("span", "match-name", t.common_name || t.species));
    label.appendChild(el("span", "match-pct", pct(t.probability)));
    li.appendChild(label);
    if (t.common_name) li.appendChild(el("span", "match-sci", t.species));
    const bar = el("div", "bar", null, { "aria-hidden": "true" });
    const barFill = el("div", "bar-fill");
    barFill.style.width = Math.max(2, Math.round(t.probability * 100)) + "%";
    bar.appendChild(barFill);
    li.appendChild(bar);
    list.appendChild(li);
  });
  content.appendChild(list);

  const wrong = correctionPanel(data);
  if (wrong) content.appendChild(wrong);
  content.appendChild(actions(ctx, U));
}

function actions(ctx, unsure) {
  const box = el("div", "sheet-actions");
  if (unsure) {
    const retake = el("button", "btn btn-primary btn-block", unsure.retake, { type: "button" });
    retake.prepend(icon("camera", 20, "icon btn-icon"));
    retake.addEventListener("click", () => ctx.close(false, "retake"));
    const other = el("button", "btn btn-secondary btn-block", unsure.chooseOther, { type: "button" });
    other.prepend(icon("gallery", 20, "icon btn-icon"));
    other.addEventListener("click", () => ctx.close(false, "gallery"));
    box.appendChild(retake);
    box.appendChild(other);
  } else {
    const again = el("button", "btn btn-primary btn-block", STRINGS.result.scanAnother, { type: "button" });
    again.prepend(icon("camera", 20, "icon btn-icon"));
    again.addEventListener("click", () => ctx.close(false, "again"));
    box.appendChild(again);
  }
  return box;
}

// data: the response of /api/predict. photoUrl: an object URL of the photo (the caller revokes it in onClose).
// onFinish(action): called when the sheet closes, with "again", "retake", "gallery" or "dismiss".
export function showResult(data, { photoUrl, onFinish }) {
  const confirmed = data.status === "confirmed";
  const name = confirmed ? (data.common_name || data.top_k[0].species) : STRINGS.unsure.title;
  let action = "dismiss";
  const sheet = openSheet(name, (content, close) => {
    const ctx = { photoUrl, close: (immediate, why) => { action = why; close(immediate); } };
    clear(content);
    if (confirmed) buildConfirmed(content, data, ctx);
    else buildUnconfirmed(content, data, ctx);
  }, { onClose: () => onFinish && onFinish(action) });
  const heading = sheet.content.querySelector("h2");
  if (heading) heading.focus();
  return sheet;
}
