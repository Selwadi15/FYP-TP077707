"""Create data/splits_40.csv: every row of data/splits.csv unchanged, plus a split for each NEW species of
data/manifest_clean.csv. Run: python training/make_splits_append.py (after make_clean_manifest.py).
Same method as make_splits.py (70/15/15 per species, grouped by user_id). Each new species has its own generator
seeded from SHA-256 of "42:<species>", so its split does not depend on which other species are added. The file is
written through a temporary file, re-read, checked that every old row is identical, then moved into place. It refuses
to run if data/splits_40.csv exists. It prints the split shares and any observer found in two splits within a species.
"""

import hashlib
import os
import random
import sys
from pathlib import Path

import pandas as pd

import make_splits
from make_splits import MAX_POINTS_OFF, MIN_PER_SPLIT, TARGETS, assign_species

SEED = 42

ROOT = Path(__file__).resolve().parents[1]
CLEAN = ROOT / "data" / "manifest_clean.csv"
OLD = ROOT / "data" / "splits.csv"
NEW = ROOT / "data" / "splits_40.csv"


def species_rng(species):
    """Own generator per species. hashlib, not hash(): Python's hash() of a string changes between runs."""
    digest = hashlib.sha256(f"{SEED}:{species}".encode("utf-8")).hexdigest()
    return random.Random(int(digest, 16))


def main():
    if NEW.exists():
        sys.exit(f"{NEW} already exists. Refusing to overwrite it.")
    if not OLD.exists():
        sys.exit(f"{OLD} not found.")
    if not CLEAN.exists():
        sys.exit(f"{CLEAN} not found. Run training/make_clean_manifest.py first.")

    old = pd.read_csv(OLD, dtype=str, keep_default_na=False)        # opened for reading only
    m = pd.read_csv(CLEAN, dtype=str, keep_default_na=False)
    old_species = set(old["species"])
    new_species = sorted(set(m["species"]) - old_species)
    print(f"Seed {SEED}. {OLD.name}: {len(old)} rows, {len(old_species)} species. "
          f"manifest_clean.csv: {len(m)} photos, {m['species'].nunique()} species.")
    if not new_species:
        sys.exit("No new species in manifest_clean.csv: nothing to add.")
    print(f"New species ({len(new_species)}): " + ", ".join(new_species))

    # checks on the inputs
    assert old["observation_id"].is_unique, "splits.csv has a repeated observation ID"
    stray = m[m["species"].isin(old_species) & ~m["observation_id"].isin(old["observation_id"])]
    if len(stray):
        sys.exit(f"{len(stray)} photos of species already in splits.csv are in manifest_clean.csv but not in splits.csv "
                 f"(first: {stray['observation_id'].iloc[0]}). Old species must not gain photos; stop and check.")
    gone = old[~old["observation_id"].isin(m["observation_id"])]
    if len(gone):
        print(f"Note: {len(gone)} rows of splits.csv are no longer in manifest_clean.csv. They are kept unchanged.")
    sub_new = m[m["species"].isin(new_species)]
    clash = sub_new[sub_new["observation_id"].isin(old["observation_id"])]
    if len(clash):
        sys.exit(f"{len(clash)} observation IDs of new species are already in splits.csv (first: {clash['observation_id'].iloc[0]}).")

    # split each new species with its own generator
    parts = []
    for species in new_species:
        sub = m[m["species"] == species]
        mapping = assign_species(sub.groupby("user_id").size(), species_rng(species))
        parts.append(pd.DataFrame({"observation_id": sub["observation_id"].values, "species": species,
                                   "split": sub["user_id"].map(mapping).values}))
    added = pd.concat(parts, ignore_index=True)
    assert added["observation_id"].is_unique, "an observation ID appears twice among the new rows"
    assert added["split"].notna().all()

    chk = sub_new[["observation_id", "user_id", "species"]].merge(added[["observation_id", "split"]], on="observation_id")
    multi = chk.groupby(["species", "user_id"])["split"].nunique()
    assert (multi == 1).all(), "an observer is in two splits inside one species"
    assert (chk.groupby("observation_id")["split"].nunique() == 1).all(), "an observation is in two splits"

    combined = pd.concat([old, added], ignore_index=True)
    combined = combined.sort_values("observation_id", key=lambda s: s.astype(int))
    assert combined["observation_id"].is_unique

    # write through a temporary file, check it, then move it into place
    tmp = NEW.with_name(NEW.name + ".tmp")
    combined.to_csv(tmp, index=False)
    back = pd.read_csv(tmp, dtype=str, keep_default_na=False)
    old_back = back[back["observation_id"].isin(old["observation_id"])]
    pairs = old_back.merge(old, on="observation_id", suffixes=("_new", "_old"), validate="one_to_one")
    if not (len(old_back) == len(old) == len(pairs)
            and (pairs["species_new"] == pairs["species_old"]).all()
            and (pairs["split_new"] == pairs["split_old"]).all()):
        tmp.unlink()
        sys.exit("CHECK FAILED: old rows differ in the new file. Nothing was written.")
    assert len(back) == len(old) + len(added), "unexpected number of rows"
    assert list(back.columns) == list(old.columns), "column names changed"
    os.replace(tmp, NEW)
    print(f"\nSaved {NEW} ({len(back)} rows = {len(old)} old, unchanged and verified, + {len(added)} new).")

    # report
    def table(df, title):
        counts = df.groupby(["species", "split"]).size().unstack(fill_value=0)
        for s in TARGETS:
            if s not in counts:
                counts[s] = 0
        counts = counts[list(TARGETS)]
        counts["total"] = counts.sum(axis=1)
        print(f"\n{title} (targets 70 / 15 / 15)")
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
        return flagged

    flagged = table(added, "Photos per new species per split, with achieved %")
    print(f"\nNew species with a flag: {flagged}")
    table(combined, f"All {combined['species'].nunique()} species together")

    # observers per split, using the user_id of each photo
    user = m.set_index("observation_id")["user_id"]
    obs = combined.assign(user_id=combined["observation_id"].map(user))
    obs_known = obs[obs["user_id"].notna()]
    print("\nObservers per split (an observer counts once per split and species):")
    for name, df in (("new species", obs_known[obs_known["species"].isin(new_species)]), ("all species", obs_known)):
        n = df.groupby("split")[["species", "user_id"]].apply(lambda g: g.drop_duplicates().shape[0])
        distinct = df.groupby("split")["user_id"].nunique()
        print(f"  {name:<12} " + "  ".join(f"{s}: {int(n.get(s, 0))} (distinct people {int(distinct.get(s, 0))})" for s in TARGETS))

    # observers in more than one split inside a species (must be none)
    inside = obs_known.groupby(["species", "user_id"])["split"].nunique()
    bad = inside[inside > 1]
    print(f"\nObservers who appear in more than one split inside a species: {len(bad)}")
    for (species, u), k in bad.items():
        print(f"  {species}  user_id {u}  in {k} splits")

    # observers across species (allowed by per-species grouping), new species only
    new_obs = obs_known[obs_known["species"].isin(new_species)]
    across = obs_known.groupby("user_id")["split"].nunique()
    n_new = new_obs["user_id"].nunique()
    n_span = int(across.reindex(new_obs["user_id"].unique()).gt(1).sum())
    print(f"Observers of new species who appear in more than one split across species: {n_span} of {n_new} "
          "(allowed, as in the 20-species splits; see training/make_splits_global.py for the stricter alternative)")


if __name__ == "__main__":
    sys.exit(main())
