"""Create an observer-disjoint splits file: every user_id in exactly ONE split across all species. Seed 42.
Run: python training/make_splits_global.py [--out data/splits_global_40.csv]. It reads data/manifest_clean.csv only and
refuses to overwrite an existing file or any splits file or manifest. Because the greedy assignment depends on all
observers and species together, it is a new split, not an extension of an older one.
Method: observers with the most photos first (ties shuffled with seed 42). Each observer goes, with all photos, to the
split that gives the smallest squared deviation from the 70/15/15 targets, summed over species. Some species will miss
the targets; the table flags those more than 5 points off or with fewer than 30 photos in a split.
"""

import argparse
import random
import sys
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 42
SPLITS = ("train", "val", "test")
TARGET = np.array([0.70, 0.15, 0.15])
MAX_POINTS_OFF = 5.0
MIN_PER_SPLIT = 30

ROOT = Path(__file__).resolve().parents[1]
CLEAN = ROOT / "data" / "manifest_clean.csv"
DEFAULT_OUT = "data/splits_global.csv"
PROTECTED = [ROOT / "data" / n for n in ("splits.csv", "splits_40.csv", "manifest.csv", "manifest_clean.csv",
                                         "manifest_clean_stage1_backup.csv")]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=DEFAULT_OUT, help="output file, relative to the project root (default %(default)s)")
    args = ap.parse_args()
    out_path = Path(args.out)
    out_path = (out_path if out_path.is_absolute() else ROOT / out_path).resolve()
    if out_path in [p.resolve() for p in PROTECTED]:
        sys.exit(f"{out_path} is protected. Choose another --out.")
    if out_path.exists():
        sys.exit(f"{out_path} already exists. Refusing to overwrite it.")
    if not CLEAN.exists():
        sys.exit(f"{CLEAN} not found.")

    m = pd.read_csv(CLEAN, dtype=str, keep_default_na=False)
    assert m["observation_id"].is_unique, "observation_id repeats in manifest_clean.csv"
    print(f"Seed {SEED}. Photos {len(m)}, observers {m['user_id'].nunique()}, species {m['species'].nunique()}.")

    pivot = m.groupby(["user_id", "species"]).size().unstack(fill_value=0)
    users, species = pivot.index.tolist(), pivot.columns.tolist()
    M = pivot.values.astype(float)                     # observers x species: photos
    n_sp = M.sum(axis=0)                               # photos per species
    T = n_sp[:, None] * TARGET[None, :]                # species x splits: target counts
    C = np.zeros_like(T)                               # species x splits: counts so far

    order = list(range(len(users)))
    random.Random(SEED).shuffle(order)
    order.sort(key=lambda i: -M[i].sum())              # stable: ties keep the shuffled order

    assign = {}
    for i in order:
        c = M[i]
        # change in sum_species ((count - target) / n_species)^2 if this observer joins split k
        delta = [float((c * (2 * (C[:, k] - T[:, k]) + c) / n_sp ** 2).sum()) for k in range(3)]
        k = int(np.argmin(delta))                      # exact ties go to the earlier split (train, val, test)
        assign[users[i]] = SPLITS[k]
        C[:, k] += c

    out = m[["observation_id", "species"]].copy()
    out["split"] = m["user_id"].map(assign)
    assert out["split"].notna().all()
    assert out["observation_id"].is_unique
    assert (m.assign(split=out["split"]).groupby("user_id")["split"].nunique() == 1).all(), "an observer is in two splits"
    out = out.sort_values("observation_id", key=lambda s: s.astype(int))
    out.to_csv(out_path, index=False)
    print(f"Saved {out_path} ({len(out)} rows)\n")

    counts = out.groupby(["species", "split"]).size().unstack(fill_value=0).reindex(columns=list(SPLITS), fill_value=0)
    counts["total"] = counts.sum(axis=1)
    print("Photos per species per split, with achieved % (targets 70 / 15 / 15)")
    print(f"  {'species':<30} {'train':>6} {'val':>5} {'test':>5} | {'train%':>7} {'val%':>6} {'test%':>6} | flags")
    flagged, worst = 0, 0.0
    for sp, r in counts.iterrows():
        pct = [100 * r[s] / r["total"] for s in SPLITS]
        flags = []
        for s, p, t in zip(SPLITS, pct, TARGET * 100):
            worst = max(worst, abs(p - t))
            if abs(p - t) > MAX_POINTS_OFF:
                flags.append(f"{s} {p - t:+.1f} pts")
            if r[s] < MIN_PER_SPLIT:
                flags.append(f"{s} only {int(r[s])} photos")
        flagged += bool(flags)
        print(f"  {sp:<30} {int(r['train']):>6} {int(r['val']):>5} {int(r['test']):>5} | "
              f"{pct[0]:>6.1f}% {pct[1]:>5.1f}% {pct[2]:>5.1f}% | {'; '.join(flags)}")
    t = counts[list(SPLITS)].sum()
    tot = t.sum()
    print(f"  {'TOTAL':<30} {int(t['train']):>6} {int(t['val']):>5} {int(t['test']):>5} | "
          f"{100 * t['train'] / tot:>6.1f}% {100 * t['val'] / tot:>5.1f}% {100 * t['test'] / tot:>5.1f}% |")
    obs = pd.Series(assign).value_counts()
    print(f"\nObservers per split: " + ", ".join(f"{s} {int(obs.get(s, 0))}" for s in SPLITS))
    print(f"Species with a flag: {flagged} of {len(counts)}. Largest deviation from a target: {worst:.1f} points.")
    print("Every observer is in exactly one split across all species (checked).")


if __name__ == "__main__":
    main()
