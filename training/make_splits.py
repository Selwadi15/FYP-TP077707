"""Create data/splits.csv (train 70 / val 15 / test 15) from data/manifest_clean.csv. Seed 42. Run: python training/make_splits.py
Grouped by user_id, so all photos of one observer in a species go to one split. It refuses to overwrite an existing
file: the split is made once and never reshuffled. Per species the observers are shuffled with the seed, sorted by
photo count (largest first), and each goes to the split furthest below its target share.
"""

import random
import sys
from pathlib import Path

import pandas as pd

SEED = 42
TARGETS = {"train": 0.70, "val": 0.15, "test": 0.15}
MAX_POINTS_OFF = 5.0
MIN_PER_SPLIT = 30

ROOT = Path(__file__).resolve().parents[1]
CLEAN = ROOT / "data" / "manifest_clean.csv"
SPLITS = ROOT / "data" / "splits.csv"


def assign_species(users, rng):
    """users: Series user_id -> photo count. Returns dict user_id -> split."""
    ids = sorted(users.index)
    rng.shuffle(ids)
    ids.sort(key=lambda u: -users[u])          # stable: ties keep the shuffled order
    total = int(users.sum())
    got = {s: 0 for s in TARGETS}
    out = {}
    for u in ids:
        # largest relative deficit first; order of TARGETS breaks exact ties
        split = max(TARGETS, key=lambda s: (TARGETS[s] * total - got[s]) / (TARGETS[s] * total))
        out[u] = split
        got[split] += int(users[u])
    return out


def main():
    if SPLITS.exists():
        sys.exit(f"{SPLITS} already exists. Refusing to overwrite it (splits are created once).")
    if not CLEAN.exists():
        sys.exit(f"{CLEAN} not found. Run training/make_clean_manifest.py first.")

    m = pd.read_csv(CLEAN, dtype=str, keep_default_na=False)
    print(f"Seed {SEED}. Photos in manifest_clean.csv: {len(m)}")
    rng = random.Random(SEED)

    parts = []
    for species in sorted(m["species"].unique()):
        sub = m[m["species"] == species]
        mapping = assign_species(sub.groupby("user_id").size(), rng)
        parts.append(pd.DataFrame({
            "observation_id": sub["observation_id"].values,
            "species": species,
            "split": sub["user_id"].map(mapping).values,
        }))
    splits = pd.concat(parts, ignore_index=True)

    # checks before writing
    assert splits["observation_id"].is_unique, "an observation ID appears twice"
    chk = m[["observation_id", "user_id", "species"]].merge(splits[["observation_id", "split"]], on="observation_id")
    assert (chk.groupby(["species", "user_id"])["split"].nunique() == 1).all(), "an observer is in two splits"
    assert (chk.groupby("observation_id")["split"].nunique() == 1).all(), "an observation is in two splits"

    splits = splits.sort_values("observation_id", key=lambda s: s.astype(int))
    splits.to_csv(SPLITS, index=False)
    print(f"Saved {SPLITS} ({len(splits)} rows)\n")

    # report
    counts = splits.groupby(["species", "split"]).size().unstack(fill_value=0)[list(TARGETS)]
    counts["total"] = counts.sum(axis=1)
    print("Photos per species per split, with achieved % (targets 70 / 15 / 15)")
    print(f"  {'species':<30} {'train':>6} {'val':>5} {'test':>5} | {'train%':>7} {'val%':>6} {'test%':>6} | flags")
    flagged = 0
    for species, r in counts.iterrows():
        pct = {s: 100 * r[s] / r["total"] for s in TARGETS}
        flags = []
        for s in TARGETS:
            off = pct[s] - 100 * TARGETS[s]
            if abs(off) > MAX_POINTS_OFF:
                flags.append(f"{s} {off:+.1f} pts")
            if r[s] < MIN_PER_SPLIT:
                flags.append(f"{s} only {r[s]} photos")
        flagged += bool(flags)
        print(f"  {species:<30} {r['train']:>6} {r['val']:>5} {r['test']:>5} | "
              f"{pct['train']:>6.1f}% {pct['val']:>5.1f}% {pct['test']:>5.1f}% | {'; '.join(flags)}")
    t = counts.sum()
    print(f"  {'TOTAL':<30} {t['train']:>6} {t['val']:>5} {t['test']:>5} | "
          f"{100*t['train']/t['total']:>6.1f}% {100*t['val']/t['total']:>5.1f}% {100*t['test']/t['total']:>5.1f}% |")
    print(f"\nSpecies with a flag: {flagged}")

    # observers who appear in different splits for DIFFERENT species (allowed by per-species grouping)
    span = chk.groupby("user_id")["split"].nunique()
    print(f"Observers present in more than one split across species: {(span > 1).sum()} of {len(span)}")


if __name__ == "__main__":
    sys.exit(main())
