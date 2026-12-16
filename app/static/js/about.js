// The About screen: how Kenali works, what the confidence and the status words mean, the privacy promise.
// All wording is in strings.js. The status words come from status.js, the same source as the result screen.
import { statusView } from "./status.js";
import { STRINGS } from "./strings.js";
import { chip, el, fill } from "./ui.js";
import { logo } from "./icons.js";
import { loadGuide } from "./guide.js";

const A = STRINGS.about;

function section(title, ...nodes) {
  const box = el("section", "card about-card");
  box.appendChild(el("h3", "about-title", title));
  nodes.forEach((n) => box.appendChild(n));
  return box;
}

function list(items, ordered) {
  const ul = el(ordered ? "ol" : "ul", "about-list");
  items.forEach((t) => ul.appendChild(el("li", null, t)));
  return ul;
}

// The full list of photo credits, built from the guide data when the list is first opened.
function creditsList() {
  const box = el("details", "about-credits");
  box.appendChild(el("summary", "about-credits-summary", A.creditsAll));
  const body = el("div", "about-credits-body");
  box.appendChild(body);
  let done = false;
  async function fillList() {
    body.replaceChildren(el("p", "info-small", A.creditsLoading));
    try {
      const withPhoto = (await loadGuide()).filter((s) => s.photo);
      if (!withPhoto.length) { body.replaceChildren(el("p", "info-small", A.creditsNone)); done = true; return; }
      const ul = el("ul", "about-list credits-list");
      withPhoto.forEach((s) => {
        const li = el("li");
        li.appendChild(document.createTextNode(fill(A.creditsItem, { name: s.common_name || s.scientific_name, credit: s.photo.credit }) + " "));
        li.appendChild(el("a", "photo-credit-link", "(observation)", { href: s.photo.credit_url, target: "_blank", rel: "noopener" }));
        ul.appendChild(li);
      });
      body.replaceChildren(ul);
      done = true;
    } catch (e) {
      body.replaceChildren(el("p", "message-error", A.creditsError));
    }
  }
  box.addEventListener("toggle", () => { if (box.open && !done) fillList(); });
  return box;
}

export function initAbout(root) {
  const heading = el("h2", "screen-title", A.heading, { tabindex: "-1" });
  const top = el("div", "about-top");
  const mark = logo(56, "logo about-logo");
  mark.setAttribute("aria-hidden", "true");
  mark.removeAttribute("role");
  top.appendChild(mark);
  const words = el("div");
  words.appendChild(el("p", "about-name", STRINGS.app.name));
  words.appendChild(el("p", "info-small", STRINGS.app.tagline));
  top.appendChild(words);

  const conf = el("dl", "about-defs");
  A.confidenceWords.forEach((w) => {
    conf.appendChild(el("dt", null, w.word));
    conf.appendChild(el("dd", null, w.text));
  });

  const status = el("div", "about-status");
  ["CR", "EN", "VU", "NT", "LC"].forEach((code) => {
    const view = statusView(code);
    const row = el("div", "about-status-row");
    row.appendChild(chip(view));
    row.appendChild(el("p", "info-small", view.meaning));
    status.appendChild(row);
  });

  root.append(
    heading,
    top,
    el("p", "screen-intro", A.intro),
    section(A.howTitle, list(A.how, true)),
    section(A.confidenceTitle, el("p", null, A.confidenceText), conf),
    section(A.statusTitle, el("p", "info-small", A.statusText), status),
    section(A.privacyTitle, list(A.privacy, false)),
    section(A.limitsTitle, el("p", null, A.limitsText)),
    section(A.creditsTitle, el("p", null, A.creditsText), creditsList()),
    section(A.projectTitle, el("p", null, A.projectText)),
  );
  return { heading };
}
