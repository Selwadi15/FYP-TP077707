"""Fix the evaluation batch: 10 test photos per species, seed 42. Run: python training/make_eval_batch.py
Writes results/eval_batch.csv and refuses to overwrite it: the batch is fixed once.
"""

import random
import sys
from pathlib import Path

import pandas as pd

SEED = 42
PER_SPECIES = 10

ROOT = Path(__file__).resolve().parents[1]
SPLITS = ROOT / "data" / "splits.csv"
CLEAN = ROOT / "data" / "manifest_clean.csv"
OUT = ROOT / "results" / "eval_batch.csv"


def main():
    if OUT.exists():
        sys.exit(f"{OUT} already exists. Refusing to overwrite it (the evaluation batch is fixed once).")

    splits = pd.read_csv(SPLITS, dtype=str, keep_default_na=False)
    clean = pd.read_csv(CLEAN, dtype=str, keep_default_na=False)
    test = splits[splits["split"] == "test"].merge(clean[["observation_id", "local_path"]], on="observation_id")

    rng = random.Random(SEED)
    parts = []
    for species in sorted(test["species"].unique()):
        sub = test[test["species"] == species].sort_values("observation_id", key=lambda s: s.astype(int))
        if len(sub) < PER_SPECIES:
            sys.exit(f"{species} has only {len(sub)} test photos")
        parts.append(sub.iloc[sorted(rng.sample(range(len(sub)), PER_SPECIES))])
    batch = pd.concat(parts, ignore_index=True)

    assert (batch["split"] == "test").all()
    assert batch["observation_id"].is_unique
    OUT.parent.mkdir(exist_ok=True)
    batch.to_csv(OUT, index=False)
    print(f"Seed {SEED}. Saved {OUT} ({len(batch)} photos)")
    print(batch.groupby("species").size().to_string())


if __name__ == "__main__":
    sys.exit(main())
