"""Choose and fetch one display photo per species for the Species guide (see README, Species photos).
Run: python tools/fetch_species_images.py [--download]. The default is a dry run with no network.
Dry run: candidates are local photos with an allowed licence in the val or test split of data/splits_global_40.csv.
Each is scored (recognisability from the app model, sharpness, exposure, aspect ratio, licence as a tie-break) and the
best per species is the pick. Nothing is random. Output: results/species_photo_picks.csv, species_photo_candidates.csv
and species_photo_review.png. To change a pick add a line to tools/species_photo_overrides.csv and run the dry run again.
Download: fetches the picks (one request per second, no API), re-saves them without EXIF (800 px and a 240 px thumbnail)
in app/static/species/ and writes db/species_photo_credits.csv. Existing files are not overwritten without --force.
"""

import argparse
import csv
import io
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "data" / "manifest_clean.csv"
SPLITS = ROOT / "data" / "splits_global_40.csv"
SEED_SPECIES = ROOT / "db" / "seed_species.csv"
BUNDLE = ROOT / "app" / "model" / "r50_ft40_s42"
PICKS = ROOT / "results" / "species_photo_picks.csv"
CANDIDATES = ROOT / "results" / "species_photo_candidates.csv"
SHEET = ROOT / "results" / "species_photo_review.png"
OVERRIDES = ROOT / "tools" / "species_photo_overrides.csv"
OUT_DIR = ROOT / "app" / "static" / "species"
CREDITS = ROOT / "db" / "species_photo_credits.csv"

ALLOWED = {"cc0": "CC0", "cc-by": "CC-BY", "cc-by-sa": "CC-BY-SA", "cc-by-nc": "CC-BY-NC"}
LICENCE_TIEBREAK = {"cc0": 1.0, "cc-by": 1.0, "cc-by-nc": 0.5, "cc-by-sa": 0.0}
WEIGHTS = {"recog": 0.35, "sharp": 0.30, "expo": 0.15, "shape": 0.15, "licence": 0.05}
GATE = 0.9
ALTERNATES = 3
MAIN_PX, MAIN_MAX_BYTES = 800, 250 * 1024
THUMB_PX, THUMB_MAX_BYTES = 240, 20 * 1024
USER_AGENT = "student-project-photo-fetch/1.0"
OPEN_DATA_HOST = "inaturalist-open-data.s3.amazonaws.com"
OBS_URL = "https://www.inaturalist.org/observations/{}"
PAUSE = 1.0                                   # seconds between requests


def slug(name):
    return name.strip().lower().replace(" ", "_")


def pretty_licence(code):
    return ALLOWED.get(code.lower(), code)


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def load_pool():
    """Candidate rows per species: allowed licence, val or test split, file on disk."""
    split = {r["observation_id"]: r["split"] for r in read_csv(SPLITS)}
    pool = {}
    for r in read_csv(MANIFEST):
        if r["license"].lower() not in ALLOWED or split.get(r["observation_id"]) not in ("val", "test"):
            continue
        if not (ROOT / r["local_path"]).is_file():
            continue
        pool.setdefault(r["species"], []).append(r)
    return pool


def photo_quality(img):
    """sharpness (Laplacian variance), exposure part and shape part, each from one PIL image."""
    import numpy as np
    from PIL import ImageOps
    img = ImageOps.exif_transpose(img).convert("RGB")
    w, h = img.size
    ratio = w / h
    shape = 1.0 if 0.6 <= ratio <= 1.8 else max(0.0, 1.0 - min(abs(ratio - 0.6), abs(ratio - 1.8)))
    g = img.convert("L")
    g.thumbnail((400, 400))                                   # same scale for every photo
    a = np.asarray(g, dtype=np.float32)
    lap = a[1:-1, 1:-1] * 4 - a[:-2, 1:-1] - a[2:, 1:-1] - a[1:-1, :-2] - a[1:-1, 2:]
    clipped = float(((a < 8) | (a > 247)).mean())
    mean = float(a.mean())
    expo = max(0.0, 1.0 - 2.0 * clipped) * max(0.0, 1.0 - abs(mean - 128.0) / 128.0 * 1.2)
    return float(lap.var()), expo, shape


def score_pool(pool):
    import torch
    from PIL import Image
    sys.path.insert(0, str(ROOT))
    from app.inference import Classifier
    torch.set_num_threads(max(1, (torch.get_num_threads())))
    clf = Classifier(BUNDLE)
    index = {c: i for i, c in enumerate(clf.classes)}
    rows = []
    total = sum(len(v) for v in pool.values())
    done = 0
    for species in sorted(pool):
        if species not in index:
            raise SystemExit(f"{species} is not a class of {clf.version}")
        part = []
        for r in pool[species]:
            with Image.open(ROOT / r["local_path"]) as im:
                im.load()
                out = clf.predict(im, top_k=len(clf.classes))
                p = next(t["probability"] for t in out["top_k"] if t["species"] == species)
                sharp, expo, shape = photo_quality(im)
            part.append({**r, "p_true": p, "sharp_raw": sharp, "expo": expo, "shape": shape})
            done += 1
            if done % 200 == 0:
                print(f"  scored {done} of {total}", flush=True)
        ordered = sorted(x["sharp_raw"] for x in part)
        for x in part:                                         # sharpness as a percentile within the species
            x["sharp"] = sum(1 for s in ordered if s <= x["sharp_raw"]) / len(ordered)
            x["gate"] = x["p_true"] >= GATE
            x["score"] = (WEIGHTS["recog"] * x["p_true"] + WEIGHTS["sharp"] * x["sharp"] + WEIGHTS["expo"] * x["expo"]
                          + WEIGHTS["shape"] * x["shape"] + WEIGHTS["licence"] * LICENCE_TIEBREAK[x["license"].lower()])
        rows.extend(part)
    return rows, clf.version


def rank(rows):
    """Per species: photos passing the gate first (if any), then by score, then by observation id."""
    by = {}
    for r in rows:
        by.setdefault(r["species"], []).append(r)
    ranked = {}
    for sp, part in by.items():
        gated = [r for r in part if r["gate"]]
        rest = [r for r in part if not r["gate"]]
        key = lambda r: (-r["score"], int(r["observation_id"]))
        ranked[sp] = sorted(gated, key=key) + sorted(rest, key=key)
    return ranked


def read_overrides():
    if not OVERRIDES.is_file():
        return {}
    return {r["scientific_name"].strip(): r["observation_id"].strip() for r in read_csv(OVERRIDES)}


def apply_overrides(ranked, overrides):
    picks = {}
    for sp, part in ranked.items():
        chosen = part[0]
        if sp in overrides:
            match = [r for r in part if r["observation_id"] == overrides[sp]]
            if not match:
                raise SystemExit(f"override for {sp}: observation {overrides[sp]} is not among its candidates")
            chosen = match[0]
        picks[sp] = chosen
    unknown = set(overrides) - set(ranked)
    if unknown:
        raise SystemExit(f"overrides for unknown species: {sorted(unknown)}")
    return picks


def large_url(url):
    return re.sub(r"/medium(\.[A-Za-z0-9]+)$", r"/large\1", url)


FIELDS = ["scientific_name", "observation_id", "user_id", "license", "photo_url", "large_url", "p_true", "sharpness_pct",
          "exposure", "shape", "score", "gate_passed", "overridden"]


def pick_row(sp, r, overridden):
    return {"scientific_name": sp, "observation_id": r["observation_id"], "user_id": r["user_id"],
            "license": pretty_licence(r["license"]), "photo_url": r["photo_url"], "large_url": large_url(r["photo_url"]),
            "p_true": f"{r['p_true']:.3f}", "sharpness_pct": f"{r['sharp']:.2f}", "exposure": f"{r['expo']:.2f}",
            "shape": f"{r['shape']:.2f}", "score": f"{r['score']:.3f}", "gate_passed": str(r["gate"]).lower(),
            "overridden": str(overridden).lower()}


def write_csv(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def review_sheet(ranked, picks):
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    try:
        font = ImageFont.truetype("arial.ttf", 13)
        bold = ImageFont.truetype("arialbd.ttf", 14)
    except OSError:
        font = bold = ImageFont.load_default()
    tw, th, cap, gap, cols_sp = 200, 150, 34, 6, 2
    names = sorted(ranked)
    row_h = 20 + th + cap + 10
    sheet_w = cols_sp * (4 * (tw + gap) + 20) + 10
    sheet = Image.new("RGB", (sheet_w, 10 + row_h * ((len(names) + cols_sp - 1) // cols_sp)), "white")
    d = ImageDraw.Draw(sheet)
    for n, sp in enumerate(names):
        x0 = 10 + (n % cols_sp) * (4 * (tw + gap) + 20)
        y0 = 10 + (n // cols_sp) * row_h
        d.text((x0, y0), sp, fill="black", font=bold)
        chosen = picks[sp]
        shown = [chosen] + [r for r in ranked[sp] if r is not chosen][:ALTERNATES]
        for k, r in enumerate(shown):
            x = x0 + k * (tw + gap)
            with Image.open(ROOT / r["local_path"]) as im:
                tile = ImageOps.contain(ImageOps.exif_transpose(im).convert("RGB"), (tw, th))
            frame = Image.new("RGB", (tw, th), (235, 235, 235))
            frame.paste(tile, ((tw - tile.width) // 2, (th - tile.height) // 2))
            sheet.paste(frame, (x, y0 + 20))
            tag = "PICK" if k == 0 else f"ALT {k}"
            d.text((x + 3, y0 + 22), tag, fill=(180, 0, 0) if k == 0 else (0, 0, 120), font=bold)
            d.text((x, y0 + 20 + th + 2), f"{r['observation_id']}  {pretty_licence(r['license'])}", fill="black", font=font)
            d.text((x, y0 + 20 + th + 17), f"score {r['score']:.2f}  p {r['p_true']:.2f}", fill=(60, 60, 60), font=font)
    SHEET.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(SHEET)


def dry_run():
    species = [r["scientific_name"] for r in read_csv(SEED_SPECIES)]
    pool = load_pool()
    missing = [s for s in species if s not in pool]
    if missing:
        raise SystemExit(f"no candidates for: {missing}")
    print(f"Candidates: {sum(len(v) for v in pool.values())} photos (val and test splits, allowed licences, on disk).")
    print("Scoring with the app model on the CPU. No network is used.", flush=True)
    rows, version = score_pool(pool)
    ranked = rank(rows)
    overrides = read_overrides()
    picks = apply_overrides(ranked, overrides)
    out = [pick_row(sp, picks[sp], sp in overrides) for sp in species]
    write_csv(PICKS, FIELDS, out)
    cand = []
    for sp in species:
        for k, r in enumerate(ranked[sp][:ALTERNATES + 1]):
            cand.append({"rank": k, **pick_row(sp, r, False)})
    write_csv(CANDIDATES, ["rank"] + FIELDS, cand)
    review_sheet(ranked, picks)
    print(f"\nModel {version}, gate {GATE}, weights {WEIGHTS}\n")
    print(f"{'species':32} {'obs id':>10} {'user id':>9} {'licence':9} {'p':>5} {'sharp':>5} {'expo':>5} {'shape':>5} {'score':>6}  large URL")
    for r in out:
        flag = "" if r["gate_passed"] == "true" else "  (below gate)"
        print(f"{r['scientific_name']:32} {r['observation_id']:>10} {r['user_id']:>9} {r['license']:9} {r['p_true']:>5} "
              f"{r['sharpness_pct']:>5} {r['exposure']:>5} {r['shape']:>5} {r['score']:>6}  {r['large_url']}{flag}")
    print(f"\nWrote {PICKS.relative_to(ROOT)}, {CANDIDATES.relative_to(ROOT)} and {SHEET.relative_to(ROOT)}. Nothing was downloaded.")


# own list

LIST_FILE = ROOT / "tools" / "species_photo_list.txt"


def check_list():
    """Use a hand-made list (species:observation id per line) as the picks. Nothing is scored, nothing is downloaded.
    Each id is checked in the export CSVs: it must exist, belong to the species, be research grade, wild, and have an
    allowed licence. It must also be in data/manifest_clean.csv (the photo URL comes from there)."""
    species = [r["scientific_name"] for r in read_csv(SEED_SPECIES)]
    canon = {s.lower(): s for s in species}
    export = {}
    for folder in (ROOT / "data" / "exports", ROOT / "data" / "exports" / "stage2"):
        for f in sorted(folder.glob("*.csv")):
            for r in read_csv(f):
                export[r["id"]] = r
    manifest = {r["observation_id"]: r for r in read_csv(MANIFEST)}
    wanted = {}
    for line in LIST_FILE.read_text(encoding="utf-8").splitlines():
        if line.strip():
            name, obs = line.split(":")
            wanted[canon.get(name.strip().replace("_", " ").lower(), name.strip())] = obs.strip()
    print(f"{'species':28} {'id':>10}  {'licence':10} result")
    rows, bad = [], 0
    for sp in species:
        obs = wanted.get(sp)
        problems = []
        e = export.get(obs) if obs else None
        if obs is None:
            problems.append("no id in the list")
        elif e is None:
            problems.append("id not in the export CSVs")
        else:
            if e["scientific_name"] != sp and not e["scientific_name"].startswith(sp + " "):
                problems.append(f"belongs to {e['scientific_name']}")
            if e["license"].lower() not in ALLOWED:
                problems.append(f"licence {e['license'] or 'blank'} not allowed")
            if e["quality_grade"] != "research":
                problems.append(f"quality grade {e['quality_grade']}")
            if e["captive_cultivated"].lower() != "false":
                problems.append("captive or cultivated")
            if obs not in manifest:
                problems.append("not in manifest_clean.csv (no local photo)")
        print(f"{sp:28} {obs or '-':>10}  {(e['license'] if e else '-'):10} {('OK' + (f" (subspecies {e['scientific_name']})" if e["scientific_name"] != sp else '')) if not problems else '; '.join(problems)}")
        if problems:
            bad += 1
        else:
            rows.append((sp, obs, manifest[obs]))
    extra = set(wanted) - set(species)
    if extra:
        print(f"Names in the list that are not one of the 40 species: {sorted(extra)}")
        bad += len(extra)
    if bad:
        print(f"\n{bad} problem(s). Nothing was written.")
        return
    write_csv(OVERRIDES, ["scientific_name", "observation_id"],
              [{"scientific_name": sp, "observation_id": obs} for sp, obs, _ in rows])
    out = []
    for sp, obs, m in rows:
        out.append({"scientific_name": sp, "observation_id": obs, "user_id": m["user_id"],
                    "license": pretty_licence(m["license"]), "photo_url": m["photo_url"], "large_url": large_url(m["photo_url"]),
                    "p_true": "", "sharpness_pct": "", "exposure": "", "shape": "", "score": "", "gate_passed": "",
                    "overridden": "true"})
    write_csv(PICKS, FIELDS, out)
    print(f"\nAll {len(rows)} OK. Wrote {OVERRIDES.relative_to(ROOT)} and {PICKS.relative_to(ROOT)} (own list, not scored).")
    for r in out:
        print(f"  {r['scientific_name']:28} {r['observation_id']:>10} user {r['user_id']:>9} {r['license']:9} {r['large_url']}")


# download

class Throttle:
    def __init__(self):
        self.last = 0.0

    def wait(self):
        gap = PAUSE - (time.monotonic() - self.last)
        if gap > 0:
            time.sleep(gap)
        self.last = time.monotonic()


def get(url, throttle):
    throttle.wait()
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        if resp.status != 200:
            raise RuntimeError(f"{url} answered {resp.status}")
        return resp.read()


def get_image(url, throttle):
    """The large image, or the medium one if the large one does not exist."""
    big = large_url(url)
    if big != url:
        try:
            return get(big, throttle), "large"
        except urllib.error.HTTPError as e:
            if e.code not in (403, 404):
                raise RuntimeError(f"{big} answered {e.code}") from e
    return get(url, throttle), "medium"


def read_page(obs_id, user_id, photo_url, throttle):
    """(observer, licence code or None) from the public observation page. Any failure gives (None, None)."""
    try:
        html = get(OBS_URL.format(obs_id), throttle).decode("utf-8", "replace")
    except Exception as e:                                   # the page is optional: the credit falls back to the user id
        print(f"    page not read ({e})")
        return None, None
    observer = None
    m = re.search(r'"user":\s*\{[^{}]*?"id":\s*%s\b[^{}]*?"login":\s*"([^"]+)"' % re.escape(str(user_id)), html)
    if not m:
        m = re.search(r'"user":\s*\{[^{}]*?"login":\s*"([^"]+)"[^{}]*?"id":\s*%s\b' % re.escape(str(user_id)), html)
    if m:
        observer = m.group(1)
    licence = None
    pid = re.search(r"/photos/(\d+)/", photo_url)
    if pid:
        m = re.search(r'"id":\s*%s\b[^{}]{0,600}?"license_code":\s*"([^"]+)"' % pid.group(1), html)
        if m:
            licence = m.group(1).lower()
    return observer, licence


def save_jpeg(img, path, longest, max_bytes):
    from PIL import Image, ImageOps
    img = ImageOps.exif_transpose(img).convert("RGB")
    img.thumbnail((longest, longest), Image.LANCZOS)
    clean = Image.new("RGB", img.size)                       # a new image carries no EXIF or other metadata
    clean.putdata(list(img.getdata()))
    for q in (85, 80, 75, 70, 65, 60):
        buf = io.BytesIO()
        clean.save(buf, "JPEG", quality=q, optimize=True)
        if buf.tell() <= max_bytes:
            break
    path.write_bytes(buf.getvalue())
    return clean.size, buf.tell(), q


def download(force, only=None):
    from PIL import Image
    if not PICKS.is_file():
        raise SystemExit("run the dry run first: results/species_photo_picks.csv is missing")
    picks = {r["scientific_name"]: r for r in read_csv(PICKS)}
    overrides = read_overrides()
    manifest = {r["observation_id"]: r for r in read_csv(MANIFEST)}
    for sp, obs in overrides.items():                        # an override replaces the frozen pick
        if sp not in picks or obs not in manifest or manifest[obs]["species"] != sp:
            raise SystemExit(f"override for {sp}: observation {obs} is not a known photo of that species")
        m = manifest[obs]
        if m["license"].lower() not in ALLOWED:
            raise SystemExit(f"override for {sp}: licence {m['license']} is not allowed")
        picks[sp] = {"scientific_name": sp, "observation_id": obs, "user_id": m["user_id"],
                     "license": pretty_licence(m["license"]), "photo_url": m["photo_url"]}
    if only:                                                 # fetch just these species; the other photos and credits stay
        unknown = [n for n in only if n not in picks]
        if unknown:
            raise SystemExit(f"--only: not a species in the picks: {unknown}")
        picks = {sp: picks[sp] for sp in only}
    targets = [OUT_DIR / f"{slug(sp)}{s}.jpg" for sp in picks for s in ("", "_thumb")]
    present = [t for t in targets if t.exists()]
    if (present or (CREDITS.exists() and not only)) and not force:
        raise SystemExit(f"{len(present)} photo files or the credits file already exist; use --force to replace them")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    throttle = Throttle()
    credits, skipped, report = [], [], []
    for sp in sorted(picks):
        p = picks[sp]
        host = urllib.parse.urlparse(p["photo_url"]).netloc
        if host != OPEN_DATA_HOST:                           # only the open data host is used
            print(f"{sp}: not fetched, host is {host}")
            skipped.append((sp, p["observation_id"], f"host is {host}"))
            report.append((sp, p["observation_id"], host, "not fetched"))
            continue
        print(f"{sp} (observation {p['observation_id']})", flush=True)
        try:
            data, size_name = get_image(p["photo_url"], throttle)
        except (RuntimeError, urllib.error.URLError) as e:
            raise SystemExit(f"STOP: {e}")
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            (w, h), n, q = save_jpeg(im, OUT_DIR / f"{slug(sp)}.jpg", MAIN_PX, MAIN_MAX_BYTES)
            (tw, th), tn, tq = save_jpeg(im, OUT_DIR / f"{slug(sp)}_thumb.jpg", THUMB_PX, THUMB_MAX_BYTES)
        print(f"    {size_name} image, main {w}x{h} {n // 1024} KB q{q}, thumb {tw}x{th} {tn // 1024} KB q{tq}")
        report.append((sp, p["observation_id"], host, size_name))
        # The observation page is not read (iNaturalist answers 403 to scripts). The credit uses the user id and the
        # licence of the observation from the export.
        credits.append({"scientific_name": sp, "observer": f"iNaturalist user {p['user_id']}",
                        "license": p["license"], "observation_url": OBS_URL.format(p["observation_id"])})
    if only and CREDITS.is_file():                           # keep the rows of the species that were not fetched now
        kept = [r for r in read_csv(CREDITS) if r["scientific_name"] not in only]
        credits = sorted(kept + credits, key=lambda r: r["scientific_name"])
    write_csv(CREDITS, ["scientific_name", "observer", "license", "observation_url"], credits)
    print(f"\nWrote {len(credits)} photos and {CREDITS.relative_to(ROOT)}.")
    print(f"large: {sum(1 for r in report if r[3] == 'large')}, medium: {sum(1 for r in report if r[3] == 'medium')}, "
          f"not fetched: {len(skipped)}")
    for sp, obs, host, how in report:
        print(f"  {sp:28} {obs:>10} {how:11} {host}")


def remake_thumbs():
    """Make every <slug>_thumb.jpg again from the 800 px <slug>.jpg on disk. Local only, no network."""
    from PIL import Image
    rows = read_csv(CREDITS)
    for r in rows:
        main = OUT_DIR / f"{slug(r['scientific_name'])}.jpg"
        with Image.open(main) as im:
            im.load()
            (tw, th), tn, tq = save_jpeg(im, OUT_DIR / f"{slug(r['scientific_name'])}_thumb.jpg", THUMB_PX, THUMB_MAX_BYTES)
        if tn > THUMB_MAX_BYTES:
            raise SystemExit(f"{r['scientific_name']}: thumbnail is {tn} bytes, over the limit")
        print(f"{r['scientific_name']:28} thumb {tw}x{th} {tn / 1024:.1f} KB q{tq}")
    print(f"Remade {len(rows)} thumbnails from the main images (no network).")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--download", action="store_true", help="fetch the approved picks (network); default is a dry run")
    ap.add_argument("--check-list", action="store_true", help="use tools/species_photo_list.txt as the picks (checked, not scored, no network)")
    ap.add_argument("--only", help="with --download: comma-separated scientific names, fetch just these")
    ap.add_argument("--thumbs-only", action="store_true", help="remake the thumbnails from the main images on disk (no network)")
    ap.add_argument("--force", action="store_true", help="with --download: replace existing photo files and credits")
    args = ap.parse_args()
    if args.thumbs_only:
        remake_thumbs()
    elif args.check_list:
        check_list()
    elif args.download:
        download(args.force, [n.strip() for n in args.only.split(",")] if args.only else None)
    else:
        dry_run()


if __name__ == "__main__":
    main()
