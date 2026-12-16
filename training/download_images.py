"""Download iNaturalist photos listed in export CSVs.
Run: python training/download_images.py --dry-run [csv]   (without --dry-run it downloads)
Filters: research grade, not captive, licence on the allowlist. Selection: shuffle with seed 42, take rows until 500,
at most 15 per user_id. --dry-run needs only the standard library; real downloads also need Pillow.
"""

import argparse
import csv
import io
import os
import random
import sys
import threading
import time
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

SEED = 42
MAX_PER_SPECIES = 500
MAX_PER_USER = 15
WARN_BELOW = 300
THREADS = 4
DELAY_SECONDS = 0.25      # pause before each request, per thread
RETRIES = 2               # retries after the first attempt (3 tries in total)
TIMEOUT_SECONDS = 30
MAX_SIDE = 512            # resize longer side to this
JPEG_QUALITY = 90
ALLOWED_LICENSES = {"cc0", "cc-by", "cc-by-nc", "cc-by-sa", "cc-by-nc-sa"}
MANIFEST_FIELDS = ["observation_id", "user_id", "species", "license",
                   "photo_url", "date", "latitude", "longitude", "local_path"]

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EXPORTS = ROOT / "data" / "exports"
RAW_DIR = ROOT / "data" / "raw"
MANIFEST_PATH = ROOT / "data" / "manifest.csv"


def binomial(name):
    """'Helarctos malayanus malayanus' -> 'Helarctos malayanus' (drops subspecies)."""
    return " ".join(name.split()[:2])


def species_folder(name):
    return binomial(name).strip().lower().replace(" ", "_")


def is_false(value):
    return value.strip().lower() in {"false", "f", "0", "no"}


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def print_license_table(csv_name, counts):
    print(f"\n{csv_name}: licence values (after the research grade and wild filters)")
    print(f"  {'licence':<20} {'rows':>7}  decision")
    for value, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        shown = value if value else "(blank)"
        decision = "kept" if value in ALLOWED_LICENSES else "dropped"
        print(f"  {shown:<20} {n:>7}  {decision}")


def select_rows(rows, rng):
    """Shuffle, then take rows until MAX_PER_SPECIES, at most MAX_PER_USER per user_id."""
    rows = sorted(rows, key=lambda r: int(r["id"]))   # fixed order so the seed gives the same result
    rng.shuffle(rows)
    chosen, per_user = [], Counter()
    for r in rows:
        if len(chosen) >= MAX_PER_SPECIES:
            break
        user = r["user_id"].strip()
        if per_user[user] >= MAX_PER_USER:
            continue
        per_user[user] += 1
        chosen.append(r)
    return chosen


def process_csv(path):
    """Return (species_name, filtered_row_count, chosen_rows) for one export CSV."""
    rows = read_csv(path)
    wild = [r for r in rows
            if r["quality_grade"].strip().lower() == "research"
            and is_false(r["captive_cultivated"])
            and r["id"].strip() and r["image_url"].strip() and r["scientific_name"].strip()]

    counts = Counter(r["license"].strip().lower() for r in wild)
    print_license_table(path.name, counts)

    kept = [r for r in wild if r["license"].strip().lower() in ALLOWED_LICENSES]
    if not kept:
        return None, 0, []

    names = Counter(binomial(r["scientific_name"]) for r in kept)
    species = names.most_common(1)[0][0]
    if len(names) > 1:
        print(f"  note: several scientific names in {path.name}: {dict(names)}. Using '{species}'.")

    rng = random.Random(SEED)
    chosen = select_rows(kept, rng)
    return species, len(kept), chosen


# downloading

def valid_image(path):
    from PIL import Image
    try:
        with Image.open(path) as im:
            im.verify()
        return True
    except Exception:
        return False


def fetch_and_save(url, dest):
    """Download url, check it is an image, resize, save as JPEG at dest. Raises on failure."""
    from PIL import Image
    req = urllib.request.Request(url, headers={"User-Agent": "wildlife-fyp-downloader/1.0"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
        data = resp.read()
    im = Image.open(io.BytesIO(data))
    im.verify()                                   # raises if not a real image
    im = Image.open(io.BytesIO(data)).convert("RGB")
    if max(im.size) > MAX_SIDE:
        im.thumbnail((MAX_SIDE, MAX_SIDE))
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    im.save(tmp, "JPEG", quality=JPEG_QUALITY)
    os.replace(tmp, dest)                         # a bad or half-written file never gets the final name


def download_one(row, species, dest):
    """Return (row, species, dest, status, error). status is 'saved', 'existing' or 'failed'."""
    if dest.exists():
        if valid_image(dest):
            return row, species, dest, "existing", None
        dest.unlink()                             # broken file from an earlier run: fetch it again
    last_error = None
    for attempt in range(RETRIES + 1):
        time.sleep(DELAY_SECONDS)
        try:
            fetch_and_save(row["image_url"].strip(), dest)
            return row, species, dest, "saved", None
        except Exception as e:
            last_error = f"{type(e).__name__}: {e}"
            if dest.exists() and not valid_image(dest):
                dest.unlink()
            time.sleep(1.0 * (attempt + 1))
    return row, species, dest, "failed", last_error


def manifest_row(row, species, dest):
    return {
        "observation_id": row["id"].strip(),
        "user_id": row["user_id"].strip(),
        "species": species,
        "license": row["license"].strip().lower(),
        "photo_url": row["image_url"].strip(),
        "date": row["observed_on"].strip(),
        "latitude": row["latitude"].strip(),
        "longitude": row["longitude"].strip(),
        "local_path": dest.relative_to(ROOT).as_posix(),
    }


def update_manifest(new_rows):
    """Merge new rows into data/manifest.csv, keyed by observation_id (no duplicates on re-run)."""
    merged = {}
    if MANIFEST_PATH.exists():
        for r in read_csv(MANIFEST_PATH):
            merged[r["observation_id"]] = r
    for r in new_rows:
        merged[r["observation_id"]] = r
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = MANIFEST_PATH.with_name(MANIFEST_PATH.name + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=MANIFEST_FIELDS)
        w.writeheader()
        for key in sorted(merged, key=lambda k: int(k)):
            w.writerow({k: merged[key].get(k, "") for k in MANIFEST_FIELDS})
    os.replace(tmp, MANIFEST_PATH)
    return len(merged)


# main

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", nargs="?", default=str(DEFAULT_EXPORTS),
                    help="one iNaturalist export CSV, or a folder of CSVs (default: data/exports/)")
    ap.add_argument("--dry-run", action="store_true",
                    help="apply the filters and print counts only; download nothing")
    args = ap.parse_args()

    source = Path(args.source)
    if source.is_dir():
        csv_files = sorted(source.glob("*.csv"))
    elif source.is_file():
        csv_files = [source]
    else:
        sys.exit(f"Not found: {source}")
    if not csv_files:
        sys.exit(f"No CSV files in {source}")

    print(f"Seed {SEED}. Max {MAX_PER_SPECIES} per species, max {MAX_PER_USER} per user_id.")

    plan = []        # (species, filtered_count, chosen_rows)
    for path in csv_files:
        species, n_filtered, chosen = process_csv(path)
        if species is None:
            species = species_folder(path.stem.replace("_", " "))
            print(f"  WARNING: no usable rows left in {path.name}")
        plan.append((species, n_filtered, chosen))

    print("\nPer species (after filters / user cap and 500 cap = would be downloaded)")
    print(f"  {'species':<32} {'after filters':>13} {'to download':>12}")
    for species, n_filtered, chosen in plan:
        warn = f"   WARNING: fewer than {WARN_BELOW}" if len(chosen) < WARN_BELOW else ""
        print(f"  {species:<32} {n_filtered:>13} {len(chosen):>12}{warn}")
    print(f"  {'TOTAL':<32} {sum(p[1] for p in plan):>13} {sum(len(p[2]) for p in plan):>12}")

    if args.dry_run:
        print("\nDry run: nothing downloaded, nothing written.")
        return

    try:
        import PIL  # noqa: F401
    except ImportError:
        sys.exit("Pillow is needed for downloading: pip install pillow")

    jobs = []
    for species, _, chosen in plan:
        folder = RAW_DIR / species_folder(species)
        for row in chosen:
            jobs.append((row, species, folder / f"{row['id'].strip()}.jpg"))
    print(f"\nDownloading {len(jobs)} photos with {THREADS} threads...")

    saved = Counter()
    failures = []
    manifest_rows = []
    lock = threading.Lock()
    done = 0
    try:
        with ThreadPoolExecutor(max_workers=THREADS) as pool:
            futures = [pool.submit(download_one, *j) for j in jobs]
            for fut in as_completed(futures):
                row, species, dest, status, err = fut.result()
                with lock:
                    done += 1
                    if status == "failed":
                        failures.append((species, row["id"], row["image_url"], err))
                    else:
                        saved[species] += 1
                        manifest_rows.append(manifest_row(row, species, dest))
                    if done % 50 == 0 or done == len(jobs):
                        print(f"  {done}/{len(jobs)} done, {len(failures)} failed")
    finally:
        total = update_manifest(manifest_rows)       # also runs after Ctrl+C, so finished work is kept
        print(f"\nManifest written: {MANIFEST_PATH} ({total} rows in total)")

    print("\nPhotos saved per species (new and already present)")
    for species, _, chosen in plan:
        print(f"  {species:<32} {saved[species]:>5} of {len(chosen)}")
    print(f"\nFailures: {len(failures)}")
    for species, oid, url, err in failures:
        print(f"  {species}  id={oid}  {url}  {err}")


if __name__ == "__main__":
    main()
