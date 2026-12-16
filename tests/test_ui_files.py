"""Checks on the front end that need no browser: wording, status words, colours and lint rules that keep the privacy
promises. They read app/static and app/templates. How the screens look was checked by hand in headless Chrome."""

import csv
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import species_info  # noqa: E402

STATIC = ROOT / "app" / "static"
JS = STATIC / "js"
CSS = STATIC / "css"
INDEX = (ROOT / "app" / "templates" / "index.html").read_text(encoding="utf-8")
CODES = ("EX", "EW", "CR", "EN", "VU", "NT", "LC", "DD", "NE")


def strings():
    text = (JS / "strings.js").read_text(encoding="utf-8")
    start = text.index("export const STRINGS = ") + len("export const STRINGS = ")
    body = text[start:text.rindex("}") + 1]
    return json.loads(body)


def walk(value):
    if isinstance(value, dict):
        for v in value.values():
            yield from walk(v)
    elif isinstance(value, list):
        for v in value:
            yield from walk(v)
    else:
        yield value


def js_files():
    return sorted(JS.glob("*.js"))


class StringsTest(unittest.TestCase):
    def test_the_strings_file_is_strict_json(self):
        data = strings()
        self.assertEqual(data["app"]["name"], "Kenali")
        self.assertEqual(data["app"]["tagline"], "Know the wildlife around you")

    def test_every_status_code_has_full_words_and_a_meaning(self):
        codes = strings()["status"]["codes"]
        self.assertEqual(set(codes), set(CODES))
        names = [c["name"] for c in codes.values()]
        self.assertEqual(len(names), len(set(names)))
        for code, words in codes.items():
            self.assertNotEqual(words["name"].upper(), code)
            self.assertGreater(len(words["name"]), 3, code)
            self.assertGreater(len(words["meaning"]), 15, code)

    def test_the_words_match_the_server_text(self):
        codes = strings()["status"]["codes"]
        for code in CODES:
            name, meaning = species_info.IUCN_MEANINGS[code].split(": ", 1)
            self.assertEqual(codes[code]["name"].lower(), name.lower(), code)
            self.assertEqual(codes[code]["meaning"], meaning[0].upper() + meaning[1:], code)

    def test_no_text_is_a_bare_status_code(self):
        for text in walk(strings()):
            if isinstance(text, str):
                self.assertNotIn(text.strip(), CODES)
                self.assertIsNone(re.search(r"\b(CR|EN|VU|NT|LC|DD)\b", text.replace("{code}", "")), text)

    def test_the_confidence_words(self):
        c = strings()["confidence"]
        self.assertEqual((c["very"], c["fair"], c["unsure"]), ("Very confident", "Fairly confident", "Not sure"))

    def test_the_threatened_note_keeps_its_safe_wording(self):
        r = strings()["result"]
        self.assertEqual(r["threatenedNote"],
                         "This is a threatened species, so this sighting is eligible for a conservation alert.")
        self.assertNotIn("was alerted", r["threatenedNote"].lower())
        self.assertNotIn("have been alerted", r["threatenedNote"].lower())

    def test_wording_has_no_long_dashes_and_no_gaps(self):
        for text in walk(strings()):
            if isinstance(text, str):
                self.assertNotIn("\u2014", text)
                self.assertNotIn("\u2013", text)
                self.assertTrue(text == text.strip() and text, repr(text))

    def test_the_html_skip_link_uses_the_same_words(self):
        self.assertIn(">" + strings()["nav"]["skip"] + "<", INDEX)


class StatusLintTest(unittest.TestCase):
    """The only code that handles conservation codes is js/status.js. A bare code must not reach the screen."""

    def test_codes_are_only_handled_in_status_js(self):
        for path in js_files():
            if path.name in ("status.js", "strings.js"):
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if "iucn_status" in line or re.search(r"\.iucn\.(code|meaning)", line):
                    self.assertIn("statusView(", line, f"{path.name}:{number}: {line.strip()}")

    def test_the_code_line_is_only_used_in_the_details_section(self):
        uses = [(p.name, n, l) for p in js_files() if p.name != "status.js"
                for n, l in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if "codeLine(" in l]
        self.assertEqual(len(uses), 1, uses)
        self.assertEqual(uses[0][0], "result.js")

    def test_status_words_are_what_chips_show(self):
        text = (JS / "status.js").read_text(encoding="utf-8")
        self.assertIn("name: words.name", text)
        self.assertNotIn("name: code", text)
        self.assertNotIn("textContent = code", "".join(p.read_text(encoding="utf-8") for p in js_files()))


class SafetyLintTest(unittest.TestCase):
    def test_inner_html_is_used_only_for_the_constant_icons(self):
        for path in js_files():
            text = path.read_text(encoding="utf-8")
            for word in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
                if path.name == "icons.js" and word == "innerHTML":
                    continue
                self.assertNotIn(word, text, f"{path.name} uses {word}")

    def test_no_eval_and_no_outside_addresses(self):
        for path in list(js_files()) + list(CSS.glob("*.css")):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("eval(", text, path.name)
            self.assertNotIn("new Function", text, path.name)
            self.assertNotIn("@import", text, path.name)
            for url in re.findall(r"https?://[^\s\"'`)]*", text):
                self.assertIn(url, ("http://www.w3.org/2000/svg", "https://"), f"{path.name}: {url}")

    def test_the_html_loads_only_local_files(self):
        self.assertNotIn("http://", INDEX)
        self.assertNotIn("https://", INDEX)
        self.assertNotIn("<img", INDEX)

    def test_the_html_has_no_inline_svg(self):
        self.assertNotIn("<svg", INDEX)                  # icons live in js/icons.js, so no page text holds coordinate-like numbers

    def test_storage_holds_only_the_splash_flag_and_the_species_tally(self):
        allowed = {"main.js": ("sessionStorage.getItem(SPLASH_KEY)", "sessionStorage.setItem(SPLASH_KEY")}      # no token is kept
        for path in js_files():
            text = path.read_text(encoding="utf-8")
            if path.name != "found.js":                  # the species tally is the only use, and it has no location or token
                self.assertNotIn("localStorage", text, path.name)
            for line in text.splitlines():
                if "sessionStorage" in line and not line.strip().startswith("//"):
                    self.assertTrue(any(a in line for a in allowed.get(path.name, ())), f"{path.name}: {line.strip()}")

    def test_no_location_is_stored_on_the_device(self):
        for path in js_files():
            text = path.read_text(encoding="utf-8")
            if path.name != "found.js":
                self.assertNotIn("localStorage", text)
            for line in text.splitlines():
                if "queueAdd(" in line or "history" in line.lower() and "Add" in line:
                    self.assertNotIn("coords", line)


class PageTest(unittest.TestCase):
    def test_the_page_basics(self):
        self.assertIn('<html lang="en">', INDEX)
        self.assertIn("viewport-fit=cover", INDEX)
        self.assertIn("<title>Kenali", INDEX)
        self.assertIn('type="module"', INDEX)
        self.assertEqual(INDEX.count('role="tabpanel"'), 5)
        self.assertIn('class="skip-link"', INDEX)
        self.assertIn('aria-live="polite"', INDEX)

    def test_the_tab_bar_is_built_with_the_right_roles(self):
        main = (JS / "main.js").read_text(encoding="utf-8")
        self.assertIn('setAttribute("role", "tablist")', main)
        self.assertIn('role: "tab"', main)
        self.assertIn('"aria-selected"', main)
        self.assertIn('"ArrowRight"', main)
        order = ["scan", "species", "map", "history", "about", "contact"]
        for tab in order:
            self.assertIn(f'id="screen-{tab}"', INDEX)
        self.assertEqual(re.findall(r'<section id="screen-(\w+)"', INDEX), order)
        self.assertEqual(re.findall(r'\{ id: "(\w+)", icon', main), order)
        # the last tab is "Sign in" until a contact is signed in, then "Alerts"
        self.assertEqual(list(strings()["tabs"]), ["scan", "species", "map", "history", "signIn", "alerts"])
        self.assertEqual((strings()["tabs"]["signIn"], strings()["tabs"]["alerts"]), ("Sign in", "Alerts"))
        self.assertIn('"person"', main)
        self.assertIn('"bell"', main)
        self.assertIn('location.pathname === "/contact"', main)

    def test_the_result_sheet_is_a_dialog(self):
        ui = (JS / "ui.js").read_text(encoding="utf-8")
        self.assertIn('role: "dialog"', ui)
        self.assertIn('"aria-modal": "true"', ui)
        self.assertIn('"Escape"', ui)

    def test_the_service_worker_is_a_template_not_a_static_file(self):
        self.assertFalse((STATIC / "sw.js").exists())
        text = (ROOT / "app" / "templates" / "sw.js").read_text(encoding="utf-8")
        self.assertIn("{{ cache_name|tojson }}", text)
        self.assertIn("{{ shell|tojson }}", text)
        self.assertNotIn("/static/js/", text)                  # the list is made by the server, never typed by hand

    def test_the_old_contact_page_files_are_gone(self):
        for old in (STATIC / "contact.js", STATIC / "style.css", STATIC / "app.js", ROOT / "app" / "templates" / "contact.html"):
            self.assertFalse(old.exists(), old.name)

    def test_the_manifest_uses_the_app_name_and_existing_icons(self):
        manifest = json.loads((STATIC / "manifest.webmanifest").read_text(encoding="utf-8"))
        self.assertEqual((manifest["name"], manifest["short_name"]), ("Kenali", "Kenali"))
        for icon in manifest["icons"]:
            self.assertTrue((ROOT / "app" / icon["src"].lstrip("/")).is_file(), icon["src"])
        self.assertTrue(any(i.get("purpose") == "maskable" for i in manifest["icons"]))


class ZoomFixTest(unittest.TestCase):
    """A portrait or tall photo looked zoomed in the result sheet, and the live camera view showed less than the photo
    that was taken. These rules keep the fixes (found and checked in headless Chrome)."""
    css = (CSS / "app.css").read_text(encoding="utf-8")

    def rule(self, selector):
        m = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", self.css)
        self.assertIsNotNone(m, selector)
        return re.sub(r"/\*.*?\*/", "", m.group(1), flags=re.S)

    def test_the_result_photo_fills_its_frame_and_is_never_cropped(self):
        rule = self.rule(".hero-photo")
        self.assertIn("position: absolute", rule)
        self.assertIn("inset: 0", rule)
        self.assertIn("object-fit: contain", rule)
        self.assertNotIn("position: relative", rule)

    def test_the_live_camera_view_shows_the_whole_frame(self):
        self.assertIn("object-fit: contain", self.rule(".live-video"))
        self.assertIn("object-fit: contain", self.rule(".preview-img"))

    def test_only_the_blurred_backdrop_and_small_thumbnails_use_cover(self):
        for selector in re.findall(r"([^{}]+)\{[^}]*object-fit:\s*cover", re.sub(r"/\*.*?\*/", "", self.css, flags=re.S)):
            self.assertIn(selector.strip(), (".hero-back", ".queue-thumb", ".history-thumb", ".species-thumb", ".history-small-img"))

    def test_no_animation_scales_the_photo(self):
        for name in ("hero-photo", "hero-back", "preview-img", "history-thumb"):
            for m in re.finditer(r"\." + name + r"[^{]*\{[^}]*\}", self.css):
                self.assertNotIn("transform", m.group(0))
                self.assertNotIn("animation", m.group(0))


class GuideScreenTest(unittest.TestCase):
    guide = (JS / "guide.js").read_text(encoding="utf-8")

    def test_the_strings_for_the_filters(self):
        g = strings()["guide"]
        self.assertEqual(g["status"], {"all": "All", "threatened": "Threatened", "other": "Other"})
        self.assertEqual(list(g["groups"]), ["Mammals", "Birds", "Reptiles"])
        self.assertEqual(set(g["groupOne"]), {"Mammals", "Birds", "Reptiles"})

    def test_the_screen_has_the_status_and_group_filters_and_search(self):
        for word in ('["all", "threatened", "other"]', '["Mammals", "Birds", "Reptiles"]', "aria-pressed", 'type: "search"',
                     "/api/species/guide", "openSheet("):
            self.assertIn(word, self.guide)

    def test_the_group_is_shown_on_the_cards_and_in_the_detail_sheet(self):
        self.assertIn("species-group", self.guide)
        self.assertIn("groupWord(s)", self.guide)
        self.assertIn("G.groupLine", self.guide)

    def test_the_photo_has_a_fallback_and_a_safe_credit_link(self):
        for word in ("species-thumb", 'loading: "lazy"', "photo.image", "s.photo.thumb", "photo.credit_url", 'rel: "noopener"',
                     'target: "_blank"', "hero hero-own guide-photo", "frame.replaceWith(leaf())"):
            self.assertIn(word, self.guide)
        self.assertIn('addEventListener("error"', self.guide)
        code = re.sub(r"//.*", "", self.guide)
        self.assertNotIn("innerHTML", code)                          # the observer name only ever goes through textContent

    def test_about_has_a_credits_section_with_the_licence_note(self):
        a = strings()["about"]
        self.assertIn("observation licence from the iNaturalist export", a["creditsText"])
        self.assertIn("served from iNaturalist's open data set", a["creditsText"])
        about = (JS / "about.js").read_text(encoding="utf-8")
        for word in ("A.creditsTitle", "A.creditsAll", "loadGuide()", 'rel: "noopener"'):
            self.assertIn(word, about)

    def test_the_guide_sends_no_photo_and_no_location(self):
        for word in ("FormData", "lat", "lon", "gps"):
            self.assertNotRegex(self.guide, r"\b" + word + r"\b")


class PhotoFrameCssTest(unittest.TestCase):
    css = re.sub(r"/\*.*?\*/", "", (CSS / "app.css").read_text(encoding="utf-8"), flags=re.S)

    def rule(self, selector):
        m = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", self.css)
        self.assertIsNotNone(m, selector)
        return m.group(1)

    def test_the_frame_takes_the_shape_of_its_photo_with_a_cap(self):
        r = self.rule(".hero.hero-own")
        self.assertIn("aspect-ratio: var(--ar, 4 / 3)", r)
        self.assertIn("max-height: 60dvh", r)
        self.assertIn("width: 100%", r)                 # a capped (tall) frame keeps its full width: the backdrop fills the sides

    def test_the_card_thumbnail_fills_its_tile(self):
        r = self.rule(".species-thumb")
        self.assertIn("object-fit: cover", r)
        self.assertRegex(r, r"object-position:\s*50%\s+3\d%")        # a little above the middle
        t = self.rule(".species-tile.species-tile-photo")
        self.assertIn("width: 64px", t)
        self.assertIn("overflow: hidden", t)

    def test_the_sheet_photo_is_still_whole(self):
        self.assertIn("object-fit: contain", self.rule(".hero-photo"))

    def test_the_photo_toggle_does_not_reuse_the_location_switch_class(self):
        self.assertEqual(len(re.findall(r"(?m)^\.switch\s*\{", self.css)), 1)      # only the location switch of the Scan screen
        self.assertIn("width: 58px", self.rule(".switch"))

    def test_the_switch_buttons_are_tall_enough_to_tap(self):
        self.assertIn("min-height: var(--tap)", self.rule(".photo-toggle-btn"))


class HistoryScreenTest(unittest.TestCase):
    history = (JS / "history.js").read_text(encoding="utf-8")
    queue = (JS / "queue.js").read_text(encoding="utf-8")

    def test_the_sentence_on_the_screen(self):
        h = strings()["history"]
        self.assertEqual(h["deviceNote"], "Your history and the photos in it stay on this device. They are never sent to a server.")
        self.assertIn("photos in it, stay on this device", " ".join(strings()["about"]["privacy"]))
        self.assertEqual(h["clear"], "Clear history")
        self.assertIn("{n}", h["keepNote"])

    def test_a_96_pixel_thumbnail_is_drawn_through_a_canvas(self):
        self.assertIn("const THUMB = 96;", self.history)
        self.assertIn("canvas.width = THUMB;", self.history)
        self.assertIn("drawImage(", self.history)
        self.assertIn('toBlob(resolve, "image/jpeg"', self.history)
        self.assertNotIn("exif", self.history.lower().replace("no exif", "").replace("exif, gps", "").replace("exif data", "")
                         .replace("(exif", "").replace("exif)", ""))

    def test_the_larger_copy_is_640_px_drawn_through_a_canvas(self):
        self.assertIn("const PHOTO_PX = 640;", self.history)
        self.assertIn("Math.min(1, PHOTO_PX / Math.max(bmp.width, bmp.height))", self.history)    # never enlarged
        self.assertIn("canvas.getContext(\"2d\").drawImage(bmp, 0, 0, w, h);", self.history)
        self.assertIn("toJpeg(canvas, 0.8)", self.history)

    def test_the_rows_have_the_new_fields_and_never_a_location(self):
        for field in ("v: 2", "created:", "status:", "species:", "common_name:", "status_code:", "probability:", "threshold:",
                      "thumb:", "entry.photo =", "entry.photo_w", "entry.photo_h", "entry.reasons", "entry.tip"):
            self.assertIn(field, self.history)
        code = re.sub(r"//.*", "", self.history)
        for word in ("lat", "lon", "latitude", "longitude", "gps", "geolocation", "FormData", "fetch("):
            self.assertNotRegex(code, r"\b" + word + r"\b" if word.isalpha() else re.escape(word), word)

    def test_the_save_has_three_steps_and_the_abort_is_handled(self):
        self.assertIn("await historyAdd(entry);", self.history)
        self.assertIn("const { photo, photo_w, photo_h, ...small } = entry;", self.history)        # step two: without the larger photo
        self.assertIn("await historyAdd(small);", self.history)
        self.assertIn('return "none";', self.history)
        self.assertIn("tx.onabort", self.queue)
        self.assertIn("navigator.storage.estimate", self.history)

    def test_clear_history_empties_the_store_with_the_larger_copies(self):
        self.assertIn('export const historyClear = () => store("history", "readwrite", (s) => s.clear());', self.queue)
        self.assertIn("await historyClear();", self.history)

    def test_the_entry_sheet(self):
        h = strings()["history"]
        for key in ("yourPhoto", "speciesPhoto", "notKept", "dateLine", "noAlertSent"):
            self.assertIn(key, h)
        self.assertEqual((h["yourPhoto"], h["speciesPhoto"]), ("Your photo", "Species photo"))
        for word in ("openEntry", "aria-pressed", "speciesPhoto = entry && entry.photo", "H.notKept", "URL.revokeObjectURL",
                     "e.reasons", "e.tip", 'rel: "noopener"'):
            self.assertIn(word, self.history)
        self.assertNotIn("innerHTML", re.sub(r"//.*", "", self.history))
        self.assertNotIn("speciesPhoto = entry.photo", self.history.replace("speciesPhoto = entry && entry.photo ? entry.photo : null", ""))

    def test_the_last_30_are_kept(self):
        self.assertIn("export const HISTORY_MAX = 30;", self.queue)
        self.assertIn("keys.result.length - max", self.queue)

    def test_no_location_reaches_the_history(self):
        code = re.sub(r"//.*", "", self.history)
        for word in ("coords", "lat", "lon", "gps", "geolocation"):
            self.assertNotRegex(code, r"\b" + word + r"\b")
        self.assertIn("export async function recordHistory", self.history)
        scan = (JS / "scan.js").read_text(encoding="utf-8")
        self.assertEqual(scan.count("recordHistory("), 2)          # after an answer and after a waiting photo is sent

    def test_the_history_store_is_in_the_same_database_as_the_queue(self):
        self.assertIn('indexedDB.open("wildlife", 2)', self.queue)
        self.assertIn('createObjectStore("queue"', self.queue)
        self.assertIn('createObjectStore("history"', self.queue)


class LocationSwitchTest(unittest.TestCase):
    scan = (JS / "scan.js").read_text(encoding="utf-8")
    css = (CSS / "app.css").read_text(encoding="utf-8")
    main = (JS / "main.js").read_text(encoding="utf-8")

    def test_every_script_import_points_at_a_file_that_exists(self):
        names = {p.name for p in js_files()}
        for path in js_files():
            for target in re.findall(r'from "\./([^"]+)"', path.read_text(encoding="utf-8")):
                self.assertIn(target, names, f"{path.name} imports {target}")     # a removed file must not be imported
        self.assertNotIn("prefs.js", names)

    def test_the_switch_knob_moves_right_when_it_is_on(self):
        self.assertIn(".switch-input:checked + .switch-track::after { transform: translateX(24px);", self.css)
        self.assertIn(".switch-input:checked + .switch-track { background: var(--accent);", self.css)
        order = [self.scan.index(x) for x in ("switchWrap.appendChild(share);", 'switchWrap.appendChild(el("span", "switch-track"')]
        self.assertEqual(order, sorted(order))                                  # the track must follow the input for the CSS above

    def test_only_a_running_scan_can_lock_the_switch_and_a_failure_cannot_leave_it_locked(self):
        self.assertEqual(self.scan.count("share.disabled"), 1)
        self.assertIn("share.disabled = busy;", self.scan)
        identify = self.scan.split("async function onIdentify()")[1].split("// ------")[0]
        self.assertIn("try {", identify)
        self.assertIn("} finally {", identify)
        self.assertLess(identify.index("} finally {"), identify.index("setBusy(false)"))
        self.assertEqual(identify.count("setBusy(false)"), 1)
        self.assertIn("setMessage(STRINGS.errors.other, true)", identify)       # the person is told, in plain words

    def test_the_position_is_dropped_after_each_photo(self):
        reset = self.scan.split("function resetLocation()")[1].split("}")[0]
        self.assertIn("share.checked = false", reset)
        self.assertIn("coords = null", reset)
        identify = self.scan.split("async function onIdentify()")[1]
        self.assertLess(identify.index("const entry"), identify.index("resetLocation()"))

    def test_the_retired_remember_flag_is_removed_and_nothing_reads_it(self):
        users = sorted(p.name for p in js_files() if "kenali_remember_location" in p.read_text(encoding="utf-8"))
        self.assertEqual(users, ["found.js"])
        found = (JS / "found.js").read_text(encoding="utf-8")
        self.assertIn('localStorage.removeItem("kenali_remember_location")', found)
        self.assertNotIn("getItem(\"kenali_remember_location\")", found)
        self.assertLess(self.main.index("  dropRetiredFlags();"), self.main.index("screens.scan = initScan("))


class ScanExtrasTest(unittest.TestCase):
    scan = (JS / "scan.js").read_text(encoding="utf-8")
    css = (CSS / "app.css").read_text(encoding="utf-8")

    def test_the_words(self):
        S = strings()["scan"]
        self.assertEqual((S["identifying"], S["photoTip"]), ("Identifying...", "Fill the frame and avoid backlight."))
        self.assertEqual((S["offline"]["waitingOne"], S["offline"]["waitingMany"]), ("1 scan waiting to send", "{n} scans waiting to send"))

    def test_the_photo_tip_is_above_the_camera_button(self):
        self.assertLess(self.scan.index('el("p", "photo-tip", S.photoTip)'), self.scan.index('const cameraBtn = el("button", "shutter"'))

    def test_the_waiting_line_shows_the_count_and_goes_when_the_list_is_empty(self):
        self.assertIn('const queueLine = el("p", "queue-line", "", { role: "status", hidden: "" })', self.scan)
        self.assertIn("queueLine.hidden = items.length === 0", self.scan)
        self.assertIn("S.offline.waitingOne : fill(S.offline.waitingMany", self.scan)
        self.assertLess(self.scan.index("queueLine, banner, stage"), self.scan.index("stage, galleryBtn"))     # near the top

    def test_a_spinner_shows_on_the_photo_and_on_the_button_while_it_is_identified(self):
        busy = self.scan.split("function setBusy(on)")[1].split("updateButtons();")[0]
        self.assertIn("identifyBtn.textContent = on ? S.identifying : S.identify", busy)
        self.assertIn('spinner spinner-small', busy)
        self.assertIn('busyRow.appendChild(el("span", "spinner"', self.scan)
        self.assertIn("announce(S.identifying)", busy)                           # screen readers hear it too
        self.assertIn("@keyframes spin", self.css)
        self.assertIn(".busy-title { animation: none; }", self.css)               # and motion can be switched off


class ResultScreenTest(unittest.TestCase):
    result = (JS / "result.js").read_text(encoding="utf-8")

    def test_a_confirmed_result_leads_with_the_name_a_plain_line_and_the_status_in_words(self):
        R = strings()["result"]
        self.assertEqual((R["likely"], R["levelHigh"], R["levelMedium"], R["statusLabel"]),
                         ("Likely {name}, {level} confidence", "high", "medium", "Conservation status"))
        confirmed = self.result.split("function buildConfirmed")[1].split("function buildUnconfirmed")[0]
        order = [confirmed.index(x) for x in ('"result-name"', '"result-plain"', '"result-sci"', "ring(", '"status-label"', "chip(view)")]
        self.assertEqual(order, sorted(order))
        self.assertIn("R.threatenedNote", confirmed)                    # the alert note stays
        self.assertIn("speciesSections(data, view)", confirmed)

    def test_the_plain_line_keeps_proper_names_and_picks_a_or_an(self):
        line = self.result.split("export function plainLine")[1].split("function hero")[0]
        self.assertIn('/^[aeiou]/i.test(text) ? "an " : "a "', line)
        self.assertIn("toLowerCase()", line)
        words = re.findall(r'"([^"]+)"', self.result.split("const PROPER_FIRST_WORDS = [")[1].split("]")[0])
        with open(ROOT / "db" / "seed_species.csv", newline="", encoding="utf-8") as f:
            names = [r["common_name"] for r in csv.DictReader(f)]
        for name in names:                                              # every name that starts with a vowel is a proper name
            if name[0] in "AEIOU":
                self.assertIn(name.split(" ")[0], words, name)
        for name in ("Bornean orangutan", "Asian palm civet", "Horsfield's tarsier", "North Bornean gray gibbon"):
            self.assertIn(name.split(" ")[0], words)
        for name in ("Gaur", "Wild boar", "Sun bear", "Sambar"):
            self.assertNotIn(name.split(" ")[0], words)

    def test_an_unconfirmed_result_gives_a_tip_and_a_retake_button_first(self):
        U = strings()["unsure"]
        self.assertEqual(U["message"], "Kenali could not confirm this animal. Try a closer photo, side-on, in good light.")
        unconfirmed = self.result.split("function buildUnconfirmed")[1].split("function actions")[0]
        self.assertLess(unconfirmed.index("U.message"), unconfirmed.index("U.whyTitle"))
        self.assertLess(unconfirmed.index("U.retake"), unconfirmed.index("U.whyTitle"))
        self.assertIn('ctx.close(false, "retake")', unconfirmed)
        self.assertIn("U.noAlert", unconfirmed)                         # still says that nothing was sent


class TabBarTest(unittest.TestCase):
    main = (JS / "main.js").read_text(encoding="utf-8")
    css = (CSS / "app.css").read_text(encoding="utf-8")

    def test_scan_is_in_the_middle_of_the_bar_and_the_other_tabs_keep_their_order(self):
        self.assertIn('const BAR_ORDER = ["species", "map", "scan", "history", "contact"];', self.main)
        self.assertEqual(re.findall(r'\{ id: "(\w+)", icon', self.main), ["scan", "species", "map", "history", "about", "contact"])
        self.assertIn("bar.appendChild(b);", self.main)                           # the tab key follows the same order
        self.assertIn("BAR_ORDER.indexOf(t.id)", self.main)                       # and so do the arrow keys

    def test_the_scan_button_is_round_larger_and_inside_the_bar(self):
        self.assertIn('t.id === "scan" ? "tab tab-scan" : "tab"', self.main)
        rule = self.css.split(".tab-scan {")[1].split("}")[0]
        for needle in ("width: 60px", "height: 60px", "border-radius: 50%"):
            self.assertIn(needle, rule)
        self.assertNotIn("position: absolute", rule)                              # nothing floats over the page
        self.assertNotIn("translateY(-", rule)

    def test_equal_room_on_both_sides_of_scan_and_the_safe_area_is_kept(self):
        bar = self.css.split(".tabbar {")[1].split("}")[0]
        self.assertIn("grid-template-columns: repeat(5, minmax(0, 1fr))", bar)   # equal columns, so equal steps and Scan in the middle
        self.assertIn("padding-bottom: env(safe-area-inset-bottom)", bar)
        self.assertNotIn("tab-indicator", self.css + self.main)

    def test_about_is_a_header_button_and_not_a_tab(self):
        self.assertEqual(self.main.count('"about"'), 4)                             # TABS, the header click, the tab stop and aria-current
        self.assertNotIn("about", re.search(r"const BAR_ORDER = \[(.*?)\]", self.main).group(1))
        self.assertIn('"aria-label": STRINGS.nav.about', self.main)                # an accessible name for the icon-only button
        self.assertEqual(strings()["nav"]["about"], "About Kenali")
        self.assertIn('aboutButton.addEventListener("click", () => select("about", { focusPanel: true }))', self.main)
        self.assertIn('aria-current', self.main)
        section = re.search(r'<section id="screen-about"[^>]*>', INDEX).group(0)
        self.assertNotIn("tabpanel", section)                                       # no tab labels it any more
        self.assertIn('aria-labelledby="about-button"', section)
        rule = self.css.split(".header-btn {")[1].split("}")[0]
        self.assertIn("width: var(--tap)", rule)
        self.assertIn("height: var(--tap)", rule)

    def test_the_badge_and_the_label_of_the_last_tab_still_work(self):
        self.assertIn('b.querySelector(".tab-label").textContent = labelOf("contact", value)', self.main)
        self.assertIn('"tab-badge"', self.main)


class UnreadBadgeTest(unittest.TestCase):
    main = (JS / "main.js").read_text(encoding="utf-8")
    account = (JS / "account.js").read_text(encoding="utf-8")

    def test_the_badge_is_hidden_unless_there_is_at_least_one_new_alert(self):
        self.assertIn('"tab-badge", "", { hidden: ""', self.main)
        self.assertIn("badge.hidden = n < 1", self.main)
        self.assertIn('n > 9 ? "9+"', self.main)
        self.assertIn("else b.removeAttribute(\"aria-label\")", self.main)
        self.assertEqual(strings()["account"]["unreadCount"], "{n} new")

    def test_it_is_cleared_when_signed_out_or_not_an_approved_contact(self):
        self.assertIn("if (!value) setUnread(0)", self.account)
        self.assertIn("else { setUnread(0); showSimple(u); }", self.account)
        self.assertIn("if (!value) showUnread(0)", self.main)

    def test_the_count_comes_from_the_list_the_acknowledge_button_and_the_count_route_only(self):
        self.assertIn("setUnread(data.alerts.filter((a) => !a.acknowledged_at).length)", self.account)
        self.assertIn("setUnread(unread - 1)", self.account)
        self.assertEqual(self.account.count('"/api/contact/unread"'), 1)
        refresh = self.account.split("async function refreshUnread")[1].split("// ------")[0]
        self.assertNotIn("/api/contact/alerts", refresh)

    def test_it_is_refreshed_only_while_signed_in_visible_and_on_another_tab(self):
        self.assertIn("signedIn && current !== \"contact\" && document.visibilityState === \"visible\"", self.main)
        self.assertIn("window.setInterval(checkUnread, UNREAD_MS)", self.main)
        self.assertIn('document.addEventListener("visibilitychange", checkUnread)', self.main)
        self.assertIn("if (!signedIn || !user || !user.verified) return;", self.account)


class DietSectionTest(unittest.TestCase):
    def test_a_result_shows_what_it_eats_after_where_it_lives_and_only_when_there_is_text(self):
        code = (JS / "result.js").read_text(encoding="utf-8")
        self.assertEqual(strings()["result"]["sections"]["diet"], "What it eats")
        self.assertIn("if (info.diet) sections.push([R.sections.diet", code)
        self.assertLess(code.index("R.sections.habitat"), code.index("R.sections.diet"))
        self.assertLess(code.index("R.sections.diet"), code.index("R.sections.tellApart"))


class AccountScreenTest(unittest.TestCase):
    account = (JS / "account.js").read_text(encoding="utf-8")

    def test_the_words(self):
        a = strings()["account"]
        self.assertEqual((a["emailLabel"], a["passwordLabel"], a["verifiedBadge"]), ("Email", "Password", "Verified contact"))
        self.assertEqual(a["markSeen"], "Mark as seen")
        self.assertEqual((strings()["tabs"]["signIn"], strings()["tabs"]["alerts"]), ("Sign in", "Alerts"))
        self.assertIn("do not need an account", a["noAccount"])

    def test_the_signed_out_screen_starts_with_two_buttons_and_each_form_has_a_back_link(self):
        a = strings()["account"]
        self.assertEqual((a["logInButton"], a["createButton"], a["back"]), ("Log in", "Create account", "Back"))
        code = self.account
        choice = code.split("function showChoice(first)")[1].split("function showLogin()")[0]
        self.assertEqual(choice.count("<form"), 0)
        self.assertIn("showLogin", choice)
        self.assertIn("showRegister", choice)
        login = code.split("function showLogin()")[1].split("function showRegister()")[0]
        register = code.split("function showRegister()")[1].split("showChoice(note ?")[0]
        for form, first_field in ((login, "email.focus()"), (register, "name.focus()")):
            self.assertIn("backLink()", form)
            self.assertIn(first_field, form)
            self.assertIn("aria-labelledby", form)
            self.assertIn("validEmail(", form)
            self.assertIn("passwordBox(", form)
        self.assertIn('showChoice(null).focus()', code)                  # Back puts the focus on the first button
        self.assertIn('"/api/auth/login"', login)
        self.assertIn('"/api/contacts/register"', register)
        self.assertIn("A.tooMany", login)
        self.assertIn("A.registerTooMany", register)
        self.assertIn("setCsrf(data.csrf)", login)

    def test_each_form_links_to_the_other_one_below_its_back_link(self):
        a = strings()["account"]
        self.assertEqual((a["orCreate"], a["orLogIn"]), ("Or create an account instead", "Or log in instead"))
        login = self.account.split("function showLogin()")[1].split("function showRegister()")[0]
        register = self.account.split("function showRegister()")[1].split("showChoice(note ?")[0]
        self.assertIn("backLink(), otherFormLink(A.orCreate, showRegister)", login)
        self.assertIn("backLink(), otherFormLink(A.orLogIn, showLogin)", register)
        self.assertIn("email.focus()", login)                                   # opening a form still focuses its first field
        self.assertIn("name.focus()", register)

    def test_the_server_text_is_never_shown(self):
        code = "\n".join(re.sub(r"//.*", "", line) for line in self.account.splitlines())
        self.assertNotRegex(code, r"\.error\b")
        self.assertNotIn("data.message", code)
        self.assertNotRegex(code, r"json\(\)\)?\.(error|message)")

    def test_the_requests_and_no_stored_secret(self):
        for call in ('"/api/contact/alerts"', '"/api/contacts/register"', '"/acknowledge"', '"/api/auth/login"',
                     '"/api/auth/logout"', '"/api/auth/password"'):
            self.assertIn(call, self.account)
        for gone in ("sessionStorage", "localStorage", "Authorization", "Bearer"):
            self.assertNotIn(gone, self.account)                       # the session is a cookie the page cannot read

    def test_the_forms_send_the_csrf_header_through_apifetch(self):
        api = (JS / "api.js").read_text(encoding="utf-8")
        self.assertIn('headers["X-CSRF-Token"]', api)
        self.assertIn("X-CSRF-Token", api.split("export async function predict")[1])     # the scan upload sends it too
        self.assertNotRegex(self.account, r"fetch\(")                 # every request goes through apiFetch

    def test_every_password_field_has_a_show_button_in_the_app_and_in_admin(self):
        admin = (ROOT / "app" / "static" / "admin.js").read_text(encoding="utf-8")
        for code, boxes in ((self.account, 4), (admin, 3)):
            self.assertEqual(code.count('type: "password"'), boxes)
            self.assertEqual(len(re.findall(r"passwordBox\((?!input)", code)), boxes)
            self.assertIn('input.type = show ? "text" : "password"', code)
        words = strings()["account"]
        self.assertEqual((words["showPassword"], words["hidePassword"]), ("Show password", "Hide password"))

    def test_the_admin_link_is_only_for_an_admin(self):
        self.assertIn('if (u.role === "admin") box.appendChild(el("a", "btn btn-primary", A.openAdmin, { href: "/admin" }))',
                      self.account)
        self.assertEqual(self.account.count("A.openAdmin"), 1)
        self.assertEqual(strings()["account"]["openAdmin"], "Open admin page")

    def test_the_alerts_tab_text_depends_on_the_role(self):
        words = strings()["account"]
        self.assertEqual(words["visitorText"], "This is a visitor account. Alerts are for approved conservation contacts.")
        self.assertEqual(words["reviewerText"], "You are signed in as a reviewer.")
        self.assertEqual(words["adminText"], "You are signed in as the project admin.")
        self.assertEqual(words["openReviewer"], "Open reviewer page")
        simple = self.account.split("function showSimple(u)")[1].split("function showChange")[0]
        self.assertIn('else if (u.role === "reviewer") {\n      box.appendChild(el("p", null, A.reviewerText));', simple)
        self.assertIn('else if (u.role === "admin") {\n      box.appendChild(el("p", null, A.adminText));', simple)
        self.assertIn("A.visitorText", simple)                                    # every other role is a visitor
        self.assertIn('if (u.role === "reviewer" && u.status === "approved") box.appendChild(el("a", "btn btn-primary", '
                      'A.openReviewer, { href: "/reviewer" }))', simple)
        self.assertEqual(self.account.count("A.openReviewer"), 1)
        self.assertIn("body.appendChild(bar());", simple)                          # the bar holds Sign out for every role

    def test_the_email_is_checked_before_sending(self):
        self.assertEqual(self.account.count("validEmail("), 2)                    # sign in and register
        self.assertIn("A.emailInvalid", self.account)

    def test_the_password_fields_are_password_inputs(self):
        self.assertGreaterEqual(self.account.count('type: "password"'), 4)
        self.assertIn('autocomplete: "new-password"', self.account)


class UpdateTest(unittest.TestCase):
    def test_the_banner_names_kenali_and_asks_before_reloading(self):
        self.assertEqual(strings()["update"]["ready"], "A new version of Kenali is ready.")
        text = (JS / "update.js").read_text(encoding="utf-8")
        self.assertIn("SKIP_WAITING", text)
        self.assertIn("navigator.serviceWorker.controller", text)           # no banner on the very first install
        self.assertIn("wantReload", text)


class ThemeTest(unittest.TestCase):
    css = (CSS / "theme.css").read_text(encoding="utf-8")
    app_css = (CSS / "app.css").read_text(encoding="utf-8")

    @staticmethod
    def luminance(hex_colour):
        h = hex_colour.lstrip("#")
        r, g, b = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
        return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)

    def ratio(self, a, b):
        hi, lo = sorted((self.luminance(a), self.luminance(b)), reverse=True)
        return (hi + 0.05) / (lo + 0.05)

    def themes(self):
        split = self.css.index("@media (prefers-color-scheme: dark)")
        light = dict(re.findall(r"--([\w-]+):\s*(#[0-9A-Fa-f]{6})", self.css[:split]))
        dark = {**light, **dict(re.findall(r"--([\w-]+):\s*(#[0-9A-Fa-f]{6})", self.css[split:]))}
        return {"light": light, "dark": dark}

    def test_text_pairs_meet_4_5_to_1_in_both_themes(self):
        pairs = [("text", "bg"), ("text", "surface"), ("text", "surface-2"), ("muted", "bg"), ("muted", "surface"),
                 ("muted", "surface-2"), ("on-forest", "forest"), ("on-forest", "forest-2"), ("on-accent", "accent"),
                 ("accent", "surface"), ("accent", "bg"), ("accent-soft-fg", "accent-soft"), ("caution-fg", "caution-bg"),
                 ("danger-fg", "danger-bg"), ("danger-fg", "bg"), ("ring-high", "surface"), ("ring-mid", "surface"),
                 ("ring-low", "surface")]
        pairs += [(f"st-{k}-fg", f"st-{k}-bg") for k in ("cr", "en", "vu", "nt", "lc", "na")]
        for name, theme in self.themes().items():
            for fg, bg in pairs:
                self.assertGreaterEqual(self.ratio(theme[fg], theme[bg]), 4.5, f"{name}: {fg} on {bg}")

    def test_icons_rings_and_focus_meet_3_to_1(self):
        for name, theme in self.themes().items():
            for fg, bg in (("focus", "surface"), ("focus", "bg"), ("ring-high", "surface"), ("ring-mid", "surface"),
                           ("ring-low", "surface"), ("muted", "ring-track")):
                self.assertGreaterEqual(self.ratio(theme[fg], theme[bg]), 3.0, f"{name}: {fg} on {bg}")

    def test_the_tokens_exist(self):
        for token in ("--font", "--s-1", "--s-8", "--r-md", "--r-pill", "--fs-md", "--fs-3xl", "--dur-med", "--tap: 44px",
                      "--shadow-1"):
            self.assertIn(token, self.css)
        self.assertIn("system-ui", self.css)
        self.assertNotIn("@font-face", self.css + self.app_css)

    def test_dark_mode_and_reduced_motion_are_handled(self):
        self.assertIn("@media (prefers-color-scheme: dark)", self.css)
        self.assertIn("@media (prefers-reduced-motion: reduce)", self.app_css)
        self.assertIn("animation-duration: 0.001ms !important", self.app_css)
        self.assertIn("env(safe-area-inset-bottom)", self.app_css)
        self.assertIn("max-width: 480px", self.app_css)

    def test_app_css_uses_only_the_tokens_for_colour(self):
        body = re.sub(r"/\*.*?\*/", "", self.app_css, flags=re.S)
        for line in body.splitlines():
            if re.search(r"(color|background)[^:]*:", line) and re.search(r"#[0-9A-Fa-f]{3,6}\b", line):
                # a few fixed colours are allowed: the splash and the dark overlay that text sits on
                self.assertTrue(any(k in line for k in ("#FFFFFF", "#EAF1EC", "#1F6B49", "#14452F", "#0B2A1D")), line)


if __name__ == "__main__":
    unittest.main()
