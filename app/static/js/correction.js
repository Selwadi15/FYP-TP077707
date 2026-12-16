// "This is wrong": a small form inside the result. The person picks the species they think is right and it is saved with
// the scan (POST /api/scans/<id>/correction). It changes nothing else. The server's error text is never shown.
import { apiFetch } from "./api.js";
import { loadGuide } from "./guide.js";
import { icon } from "./icons.js";
import { STRINGS } from "./strings.js";
import { announce, clear, el } from "./ui.js";

const C = STRINGS.correction;

// data: the answer of /api/predict. Returns null when the scan was not saved (no scan number or token to send back).
export function correctionPanel(data) {
  if (data.scan_id === null || data.scan_id === undefined || !data.correction_token) return null;
  const shown = data.top_k[0].species;
  const box = el("div", "correction");
  const open = el("button", "btn btn-ghost btn-block", C.button, { type: "button", "aria-expanded": "false" });
  open.prepend(icon("flag", 20, "icon btn-icon"));
  const form = el("form", "correction-form");
  form.hidden = true;
  box.append(open, form);

  open.addEventListener("click", async () => {
    open.hidden = true;
    clear(form);
    form.hidden = false;
    form.noValidate = true;                      // the page shows its own message
    form.appendChild(el("h3", "block-title", C.title));
    form.appendChild(el("p", "info-small", C.help));
    const select = el("select", "input", null, { id: "correction-species", required: "" });
    select.appendChild(el("option", null, C.pick, { value: "" }));
    const field = el("div", "field");
    field.append(el("label", "field-label", C.label, { for: "correction-species" }), select);
    const msg = el("p", "message", "", { role: "status" });
    const save = el("button", "btn btn-secondary btn-block", C.save, { type: "submit" });
    const cancel = el("button", "btn btn-ghost btn-block", C.cancel, { type: "button" });
    form.append(field, save, cancel, msg);
    cancel.addEventListener("click", () => { form.hidden = true; open.hidden = false; open.focus(); });
    const say = (text, bad) => { msg.textContent = text; msg.className = "message" + (bad ? " message-error" : ""); announce(text); };
    try {
      const list = await loadGuide();
      list.filter((s) => s.scientific_name !== shown)
        .sort((a, b) => (a.common_name || a.scientific_name).localeCompare(b.common_name || b.scientific_name))
        .forEach((s) => select.appendChild(el("option", null, (s.common_name || s.scientific_name) + " (" + s.scientific_name + ")", { value: s.scientific_name })));
    } catch (e) {
      say(C.noList, true);
    }
    select.focus();

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!select.value) { say(C.needSpecies, true); return; }
      save.disabled = true;
      say(C.saving, false);
      let resp = null;
      let body = null;
      try {
        resp = await apiFetch("/api/scans/" + data.scan_id + "/correction", { json: { species: select.value, token: data.correction_token } });
        body = await resp.json();
      } catch (err) { /* handled below */ }
      if (resp && resp.ok) {
        clear(box);
        box.appendChild(el("p", "note-strong correction-done", C.saved, { role: "status" }));
        announce(C.saved);
        return;
      }
      save.disabled = false;
      const code = body && body.code;
      if (resp && resp.status === 429) say(C.tooMany, true);
      else if (code === "same") say(C.same, true);
      else if (code === "too_old") say(C.tooOld, true);
      else if (code === "limit") say(C.limit, true);
      else if (resp && resp.status === 503) say(C.unavailable, true);
      else say(C.failed, true);
    });
  });
  return box;
}
