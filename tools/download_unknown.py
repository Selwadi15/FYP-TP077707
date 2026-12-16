"""Download photos of UNKNOWN species for open-set tests (species the model was never trained on).
Run: python tools/download_unknown.py --dry-run   (without --dry-run it downloads)
Reads CSVs from data/exports/unknown/. The filters and selection are those of training/download_images.py (imported,
not changed), except the cap of 120 photos per species. Photos go to data/unknown/<species>/ and the list to
data/unknown/manifest_unknown.csv; nothing is written to data/manifest.csv or data/raw/. It stops before downloading if
any CSV is for a known species (results/classes.json, db/seed_species.csv or data/manifest.csv).
"""

import argparse
import csv
import json
import os
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "training"))

import download_images as di  # noqa: E402  (filters and selection come from here, unchanged)

UNKNOWN_CAP = 120
WARN_BELOW = 30
DEFAULT_SOURCE = ROOT / "data" / "exports" / "unknown"
OUT_DIR = ROOT / "data" / "unknown"
MANIFEST_UNKNOWN = OUT_DIR / "manifest_unknown.csv"
FORBIDDEN = [ROOT / "data" / "manifest.csv", ROOT / "data" / "raw"]

di.MAX_PER_SPECIES = UNKNOWN_CAP        # select_rows() reads this module value when it runs


def fail(msg):
    sys.exit(f"ERROR: {msg}")


def known_species():
    """Lower-case scientific names of every species that is, or may become, a class."""
    names = set()
    classes = ROOT / "results" / "classes.json"
    if classes.is_file():
        names |= {c.strip().lower() for c in json.loads(classes.read_text(encoding="utf-8"))}
    seed = ROOT / "db" / "seed_species.csv"
    if seed.is_file():
        names |= {r["scientific_name"].strip().lower() for r in di.read_csv(seed)}
    manifest = ROOT / "data" / "manifest.csv"
    if manifest.is_file():
        names |= {r["species"].strip().lower() for r in di.read_csv(manifest)}
    return names


def inside_unknown(path):
    p = Path(path).resolve()
    return OUT_DIR.resolve() in p.parents


def update_manifest_unknown(new_rows):
    """Merge into data/unknown/manifest_unknown.csv, keyed by observation_id. Same layout as data/manifest.csv."""
    assert MANIFEST_UNKNOWN.resolve() not in {f.resolve() for f in FORBIDDEN}
    merged = {}
    if MANIFEST_UNKNOWN.exists():
        for r in di.read_csv(MANIFEST_UNKNOWN):
            merged[r["observation_id"]] = r
    for r in new_rows:
        merged[r["observation_id"]] = r
    MANIFEST_UNKNOWN.parent.mkdir(parents=True, exist_ok=True)
    tmp = MANIFEST_UNKNOWN.with_name(MANIFEST_UNKNOWN.name + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=di.MANIFEST_FIELDS)
        w.writeheader()
        for key in sorted(merged, key=lambda k: int(k)):
            w.writerow({k: merged[key].get(k, "") for k in di.MANIFEST_FIELDS})
    os.replace(tmp, MANIFEST_UNKNOWN)
    return len(merged)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", nargs="?", default=str(DEFAULT_SOURCE),
                    help="one export CSV, or a folder of CSVs (default: data/exports/unknown/)")
    ap.add_argument("--dry-run", action="store_true", help="apply the filters and print counts only; write nothing")
    args = ap.parse_args()

    source = Path(args.source)
    if source.is_dir():
        csv_files = sorted(source.glob("*.csv"))
    elif source.is_file():
        csv_files = [source]
    else:
        fail(f"not found: {source}")
    if not csv_files:
        fail(f"no CSV files in {source}")
    try:
        source.resolve().relative_to((ROOT / "data" / "exports").resolve())
    except ValueError:
        fail("unknown-species CSVs must be under data/exports/ (use data/exports/unknown/)")

    known = known_species()
    print(f"Seed {di.SEED}. Max {UNKNOWN_CAP} per species, max {di.MAX_PER_USER} per user_id. "
          f"{len(known)} known species are refused.")

    plan, refused = [], []
    for path in csv_files:
        species, n_filtered, chosen = di.process_csv(path)
        stem_name = path.stem.replace("_", " ").strip().lower()
        if stem_name in known or (species and species.lower() in known):
            refused.append((path.name, species or stem_name))
            continue
        if species is None:
            print(f"  WARNING: no usable rows left in {path.name}")
            continue
        plan.append((species, n_filtered, chosen))
    if refused:
        print("\nREFUSED: these files are for known species. Unknown species must not be classes.")
        for name, sp in refused:
            print(f"  {name}  ({sp})")
        fail("nothing was downloaded. Remove those CSVs from the unknown folder.")

    print("\nPer species (after filters / user cap and cap of 120 = would be downloaded)")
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
        fail("Pillow is needed for downloading")

    jobs = []
    for species, _, chosen in plan:
        folder = OUT_DIR / di.species_folder(species)
        for row in chosen:
            dest = folder / f"{row['id'].strip()}.jpg"
            assert inside_unknown(dest), f"refusing to write outside data/unknown: {dest}"
            jobs.append((row, species, dest))
    print(f"\nDownloading {len(jobs)} photos with {di.THREADS} threads into {OUT_DIR}...")

    saved, failures, manifest_rows = Counter(), [], []
    lock, done = threading.Lock(), 0
    try:
        with ThreadPoolExecutor(max_workers=di.THREADS) as pool:
            futures = [pool.submit(di.download_one, *j) for j in jobs]
            for fut in as_completed(futures):
                row, species, dest, status, err = fut.result()
                with lock:
                    done += 1
                    if status == "failed":
                        failures.append((species, row["id"], row["image_url"], err))
                    else:
                        saved[species] += 1
                        manifest_rows.append(di.manifest_row(row, species, dest))
                    if done % 50 == 0 or done == len(jobs):
                        print(f"  {done}/{len(jobs)} done, {len(failures)} failed")
    finally:
        total = update_manifest_unknown(manifest_rows)       # also runs after Ctrl+C, so finished work is kept
        print(f"\nManifest written: {MANIFEST_UNKNOWN} ({total} rows in total)")

    print("\nPhotos saved per species (new and already present)")
    for species, _, chosen in plan:
        print(f"  {species:<32} {saved[species]:>5} of {len(chosen)}")
    print(f"\nFailures: {len(failures)}")
    for species, oid, url, err in failures:
        print(f"  {species}  id={oid}  {url}  {err}")


if __name__ == "__main__":
    main()
