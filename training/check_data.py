"""Check the downloaded dataset (data/raw/, data/manifest.csv). Read-only. Run: python training/check_data.py
Writes to results/: check_data_report.txt, photos_per_species (csv and png), bad_files.csv (unreadable or under 50 px),
duplicate_files.csv (same SHA-256), photos_per_user_per_species.csv, image_stats.csv, contact_sheets/ (20 random photos
per species, seed 42).
"""

import hashlib
import random
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from PIL import Image, ImageDraw

SEED = 42
MIN_SIDE = 50
MAX_PER_USER = 15
ALLOWED_LICENSES = {"cc0", "cc-by", "cc-by-nc", "cc-by-sa", "cc-by-nc-sa"}
SHEET_N, SHEET_COLS, THUMB = 20, 5, 220

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
MANIFEST = ROOT / "data" / "manifest.csv"
OUT = ROOT / "results"
SHEETS = OUT / "contact_sheets"


class Tee:
    """Print to the screen and keep the text for the report file."""
    def __init__(self):
        self.lines = []

    def __call__(self, text=""):
        print(text)
        self.lines.append(str(text))

    def save(self, path):
        path.write_text("\n".join(self.lines) + "\n", encoding="utf-8")


def inspect_file(path):
    """Return dict with width, height, bytes, sha256, ok, error."""
    info = {"path": path.relative_to(ROOT).as_posix(), "species_dir": path.parent.name,
            "bytes": path.stat().st_size, "width": None, "height": None,
            "sha256": None, "ok": False, "error": ""}
    try:
        data = path.read_bytes()
        info["sha256"] = hashlib.sha256(data).hexdigest()
        with Image.open(path) as im:
            im.verify()
        with Image.open(path) as im:
            info["width"], info["height"] = im.size
        info["ok"] = True
    except Exception as e:
        info["error"] = f"{type(e).__name__}: {e}"
    return info


def contact_sheet(species_dir, files):
    rng = random.Random(SEED)
    pick = rng.sample(sorted(files), min(SHEET_N, len(files)))
    rows = -(-len(pick) // SHEET_COLS)
    label_h = 18
    sheet = Image.new("RGB", (SHEET_COLS * THUMB, rows * (THUMB + label_h)), "white")
    draw = ImageDraw.Draw(sheet)
    for i, f in enumerate(pick):
        x, y = (i % SHEET_COLS) * THUMB, (i // SHEET_COLS) * (THUMB + label_h)
        with Image.open(ROOT / f) as im:
            im = im.convert("RGB")
            im.thumbnail((THUMB, THUMB))
            sheet.paste(im, (x + (THUMB - im.width) // 2, y + (THUMB - im.height) // 2))
        draw.text((x + 3, y + THUMB + 3), Path(f).stem, fill="black")   # observation id
    SHEETS.mkdir(parents=True, exist_ok=True)
    sheet.save(SHEETS / f"{species_dir}.jpg", quality=85)


def main():
    OUT.mkdir(exist_ok=True)
    say = Tee()
    say(f"Seed {SEED}. Manifest: {MANIFEST}")

    manifest = pd.read_csv(MANIFEST, dtype=str, keep_default_na=False)
    manifest["species_dir"] = manifest["species"].str.lower().str.replace(" ", "_")
    say(f"Manifest rows: {len(manifest)}   species: {manifest['species'].nunique()}")

    # scan every file on disk
    paths = sorted(p for p in RAW.rglob("*") if p.is_file())
    say(f"Files on disk under data/raw/: {len(paths)}")
    recs = []
    for i, p in enumerate(paths, 1):
        recs.append(inspect_file(p))
        if i % 1000 == 0:
            print(f"  scanned {i}/{len(paths)}")
    files = pd.DataFrame(recs)

    # 1. photos per species + bar chart
    say("\n== 1. Photos per species (manifest rows)")
    per_species = (manifest.groupby("species").size().rename("photos").sort_values(ascending=False))
    disk_counts = files.groupby("species_dir").size()
    table = per_species.to_frame()
    table["on_disk"] = [int(disk_counts.get(s.lower().replace(" ", "_"), 0)) for s in table.index]
    say(table.to_string())
    say(f"Total: {int(table['photos'].sum())}   min {table['photos'].min()}   max {table['photos'].max()}")
    table.to_csv(OUT / "photos_per_species.csv")
    fig, ax = plt.subplots(figsize=(9, 6))
    table["photos"].sort_values().plot.barh(ax=ax, color="#4c78a8")
    ax.axvline(300, color="red", ls="--", lw=1, label="300 minimum")
    ax.set_xlabel("photos")
    ax.set_ylabel("")
    ax.set_title("Photos per species")
    ax.legend()
    fig.tight_layout()
    fig.savefig(OUT / "photos_per_species.png", dpi=150)
    plt.close(fig)

    # 2. unreadable or tiny files
    say(f"\n== 2. Files that fail to open or have a side under {MIN_SIDE} px")
    bad = files[(~files["ok"]) | (files["width"].fillna(0) < MIN_SIDE) | (files["height"].fillna(0) < MIN_SIDE)]
    bad = bad.assign(reason=lambda d: d["error"].where(~d["ok"], "under 50 px"))
    bad[["path", "width", "height", "reason"]].to_csv(OUT / "bad_files.csv", index=False)
    say(f"{len(bad)} file(s)")
    if len(bad):
        say(bad[["path", "width", "height", "reason"]].head(30).to_string(index=False))

    # 3. manifest vs disk
    say("\n== 3. Manifest rows against files on disk")
    disk_set = set(files["path"])
    man_set = set(manifest["local_path"].str.replace("\\", "/", regex=False))
    missing = sorted(man_set - disk_set)
    extra = sorted(disk_set - man_set)
    say(f"Manifest rows with no file on disk: {len(missing)}")
    for m in missing[:20]:
        say(f"  {m}")
    say(f"Files on disk with no manifest row: {len(extra)}")
    for m in extra[:20]:
        say(f"  {m}")

    # 4. licences
    say("\n== 4. Distinct licence values in the manifest")
    lic = manifest["license"].str.strip().str.lower().value_counts()
    for value, n in lic.items():
        say(f"  {value or '(blank)':<14} {n:>6}  {'allowed' if value in ALLOWED_LICENSES else 'NOT ALLOWED'}")

    # 5. duplicate observation IDs
    say("\n== 5. Duplicate observation IDs in the manifest")
    dup_ids = manifest[manifest.duplicated("observation_id", keep=False)].sort_values("observation_id")
    say(f"{dup_ids['observation_id'].nunique()} id(s) appear more than once ({len(dup_ids)} rows)")
    if len(dup_ids):
        say(dup_ids[["observation_id", "species", "local_path"]].head(30).to_string(index=False))

    # 6. duplicate image files by hash
    say("\n== 6. Duplicate image files (same SHA-256)")
    hashed = files[files["sha256"].notna()]
    dup_files = hashed[hashed.duplicated("sha256", keep=False)].sort_values(["sha256", "path"])
    dup_files[["sha256", "path"]].to_csv(OUT / "duplicate_files.csv", index=False)
    groups = dup_files.groupby("sha256")["path"].apply(list)
    say(f"{len(groups)} group(s) of identical files ({len(dup_files)} files)")
    cross = [g for g in groups if len({Path(p).parent.name for p in g}) > 1]
    say(f"  of which across different species: {len(cross)}")
    for g in list(groups)[:15]:
        say("  " + "  =  ".join(g))

    # 7. image size statistics
    say("\n== 7. Image size statistics (readable files, pixels)")
    good = files[files["ok"]].copy()
    good["long_side"] = good[["width", "height"]].max(axis=1)
    good["short_side"] = good[["width", "height"]].min(axis=1)
    stat_cols = ["width", "height", "long_side", "short_side", "bytes"]
    overall = good[stat_cols].describe().loc[["min", "25%", "50%", "75%", "max", "mean"]].round(0)
    say(overall.to_string())
    per_sp = good.groupby("species_dir")[["long_side", "short_side", "bytes"]].agg(["min", "median", "max"]).round(0)
    per_sp.to_csv(OUT / "image_stats.csv")
    small = good.groupby("species_dir")["long_side"].apply(lambda s: int((s < 300).sum()))
    say("Photos with long side under 300 px, per species (non-zero only):")
    say(small[small > 0].to_string() if (small > 0).any() else "  none")

    # 8. photos per user per species
    say("\n== 8. Photos per user_id per species")
    pu = manifest.groupby(["species", "user_id"]).size().rename("photos").reset_index()
    pu.sort_values(["species", "photos"], ascending=[True, False]).to_csv(
        OUT / "photos_per_user_per_species.csv", index=False)
    summ = pu.groupby("species")["photos"].agg(users="count", max_per_user="max", total="sum")
    summ["top_user_share_%"] = (summ["max_per_user"] / summ["total"] * 100).round(1)
    say(summ.to_string())
    over = pu[pu["photos"] > MAX_PER_USER]
    say(f"(species, user) pairs above the cap of {MAX_PER_USER}: {len(over)}")

    # contact sheets
    say("\n== Contact sheets")
    ok_paths = set(good["path"]) - set(bad["path"])
    for species_dir, grp in manifest.groupby("species_dir"):
        usable = [p for p in grp["local_path"] if p in ok_paths]
        if usable:
            contact_sheet(species_dir, usable)
    say(f"Saved {len(list(SHEETS.glob('*.jpg')))} sheets in {SHEETS}")

    say_path = OUT / "check_data_report.txt"
    say.save(say_path)
    print(f"\nReport saved: {say_path}")


if __name__ == "__main__":
    sys.exit(main())
