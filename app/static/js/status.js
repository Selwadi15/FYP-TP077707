// Conservation status for people. This is the only file that handles IUCN codes (CR, EN, VU ...).
// Everywhere else the code goes through statusView(), which returns the full words and what they mean.
// A bare code is shown only in the small "IUCN category code" detail line (codeLine).
import { STRINGS } from "./strings.js";
import { fill } from "./ui.js";

const LOOK = {
  CR: { tone: "cr", icon: "status-cr", threatened: true },
  EN: { tone: "en", icon: "status-en", threatened: true },
  VU: { tone: "vu", icon: "status-vu", threatened: true },
  NT: { tone: "nt", icon: "status-nt", threatened: false },
  LC: { tone: "lc", icon: "status-lc", threatened: false },
  DD: { tone: "na", icon: "status-na", threatened: false },
  NE: { tone: "na", icon: "status-na", threatened: false },
  EX: { tone: "cr", icon: "status-ex", threatened: true },
  EW: { tone: "cr", icon: "status-ex", threatened: true },
};

export function statusView(code) {
  const words = STRINGS.status.codes[code];
  if (!words) {
    return { code: null, name: STRINGS.status.unknown.name, meaning: STRINGS.status.unknown.meaning,
             tone: "na", icon: "status-na", threatened: false };
  }
  return { code, name: words.name, meaning: words.meaning, ...LOOK[code] };
}

// The code of a server answer, for storing. Kept here so that no other file reads the status field.
export const codeOf = (data) => data.iucn_status || null;

export function codeLine(view) {
  return view.code ? fill(STRINGS.status.codeLine, { code: view.code }) : "";
}
