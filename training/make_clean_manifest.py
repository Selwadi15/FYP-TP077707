"""Write data/manifest_clean.csv from data/manifest.csv. Nothing in data/raw/ is deleted or moved.
Run: python training/make_clean_manifest.py. Dropped, in this order: missing file, unreadable image, long side under
224 px, and byte-identical duplicates (SHA-256; the lowest observation ID is kept). It prints the count per species and reason.
"""

import hashlib
import sys
from pathlib import Path

import pandas as pd
from PIL import Image

MIN_LONG_SIDE = 224

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "data" / "manifest.csv"
CLEAN = ROOT / "data" / "manifest_clean.csv"
REPORT = ROOT / "results" / "manifest_clean_report.csv"


def inspect(rel_path):
    path = ROOT / rel_path
    if not path.is_file():
        return "missing", None, None
    try:
        data = path.read_bytes()
        with Image.open(path) as im:
            im.verify()
        with Image.open(path) as im:
            long_side = max(im.size)
        return "ok", long_side, hashlib.sha256(data).hexdigest()
    except Exception:
        return "unreadable", None, None


def main():
    m = pd.read_csv(MANIFEST, dtype=str, keep_default_na=False)
    columns = list(m.columns)
    print(f"Manifest rows: {len(m)}")

    results = [inspect(p) for p in m["local_path"]]
    m["status"] = [r[0] for r in results]
    m["long_side"] = [r[1] for r in results]
    m["sha256"] = [r[2] for r in results]
    m["obs_int"] = m["observation_id"].astype(int)

    m["removed_because"] = ""
    m.loc[m["status"] == "missing", "removed_because"] = "missing file"
    m.loc[m["status"] == "unreadable", "removed_because"] = "unreadable"
    small = (m["status"] == "ok") & (m["long_side"] < MIN_LONG_SIDE)
    m.loc[small, "removed_because"] = f"long side under {MIN_LONG_SIDE} px"

    # duplicates among the rows still kept: lowest observation ID survives
    alive = m[m["removed_because"] == ""].sort_values("obs_int")
    dup_mask = alive.duplicated("sha256", keep="first")
    m.loc[alive.index[dup_mask], "removed_because"] = "duplicate of a lower observation ID"

    clean = m[m["removed_because"] == ""][columns].sort_values("observation_id", key=lambda s: s.astype(int))
    clean.to_csv(CLEAN, index=False)

    removed = m[m["removed_because"] != ""]
    removed[columns + ["removed_because"]].to_csv(REPORT, index=False)

    print(f"Kept {len(clean)}, removed {len(removed)}.  Saved {CLEAN}")
    print(f"List of removed photos: {REPORT}\n")
    reasons = ["missing file", "unreadable", f"long side under {MIN_LONG_SIDE} px", "duplicate of a lower observation ID"]
    table = (removed.groupby(["species", "removed_because"]).size().unstack(fill_value=0)
             .reindex(columns=reasons, fill_value=0))
    table = table.reindex(sorted(m["species"].unique()), fill_value=0)
    table["removed"] = table.sum(axis=1)
    table["before"] = m.groupby("species").size()
    table["after"] = clean.groupby("species").size()
    table["after"] = table["after"].fillna(0).astype(int)
    table.columns = ["missing", "unreadable", f"<{MIN_LONG_SIDE}px", "duplicate", "removed", "before", "after"]
    print(table.to_string())
    print(table.sum().to_frame("TOTAL").T.to_string())


if __name__ == "__main__":
    sys.exit(main())
