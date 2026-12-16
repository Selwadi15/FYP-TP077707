"""Fix the stage 2 batch: the 200 rows of results/eval_batch.csv unchanged, plus 10 test photos for each NEW species
from data/splits_40.csv. Run: python training/make_eval_batch_stage2.py. Writes results/eval_batch_stage2.csv and refuses
to overwrite it.
Selection as in make_eval_batch.py, with two differences. The 10 photos come from 10 different observers where the
species has that many test observers (otherwise one per observer first, then random). Each species has its own
generator seeded from SHA-256 of "42:<species>". So the new rows differ from what stage 1's shared generator would give.
"""

import hashlib
import os
import random
import sys
from pathlib import Path

import pandas as pd

from make_eval_batch import CLEAN, PER_SPECIES, SEED

ROOT = Path(__file__).resolve().parents[1]
SPLITS = ROOT / "data" / "splits_40.csv"
OLD_BATCH = ROOT / "results" / "eval_batch.csv"
OUT = ROOT / "results" / "eval_batch_stage2.csv"


def species_rng(species):
    digest = hashlib.sha256(f"{SEED}:{species}".encode("utf-8")).hexdigest()
    return random.Random(int(digest, 16))


def pick(sub, rng):
    """sub: test photos of one species, sorted by observation ID, with a user_id column. Returns PER_SPECIES rows."""
    users = sub["user_id"].tolist()
    by_user = {}
    for i, u in enumerate(users):
        by_user.setdefault(u, []).append(i)
    observers = sorted(by_user, key=lambda u: by_user[u][0])          # fixed order for the seed
    if len(observers) >= PER_SPECIES:
        chosen_obs = rng.sample(observers, PER_SPECIES)
        idx = [rng.choice(by_user[u]) for u in chosen_obs]
    else:                                                             # fewer observers than photos wanted
        idx = [rng.choice(by_user[u]) for u in observers]
        rest = [i for i in range(len(sub)) if i not in set(idx)]
        idx += rng.sample(rest, PER_SPECIES - len(idx))
    return sub.iloc[sorted(idx)]


def main():
    if OUT.exists():
        sys.exit(f"{OUT} already exists. Refusing to overwrite it (the evaluation batch is fixed once).")
    for p in (SPLITS, OLD_BATCH, CLEAN):
        if not p.exists():
            sys.exit(f"{p} not found.")

    old = pd.read_csv(OLD_BATCH, dtype=str, keep_default_na=False)
    splits = pd.read_csv(SPLITS, dtype=str, keep_default_na=False)
    clean = pd.read_csv(CLEAN, dtype=str, keep_default_na=False)
    columns = list(old.columns)
    assert columns == ["observation_id", "species", "split", "local_path"], f"unexpected columns {columns}"
    assert old["observation_id"].is_unique and (old["split"] == "test").all()

    # the stage 1 rows must still be test photos in the new splits file
    s = splits.set_index("observation_id")
    missing = old[~old["observation_id"].isin(s.index)]
    if len(missing):
        sys.exit(f"{len(missing)} photos of eval_batch.csv are not in {SPLITS.name} (first: {missing['observation_id'].iloc[0]}).")
    wrong = old[s.loc[old["observation_id"], "split"].values != "test"]
    if len(wrong):
        sys.exit(f"{len(wrong)} photos of eval_batch.csv are not in the test split of {SPLITS.name}.")

    old_species = set(old["species"])
    test = splits[splits["split"] == "test"].merge(clean[["observation_id", "user_id", "local_path"]],
                                                   on="observation_id", validate="one_to_one")
    new_species = sorted(set(test["species"]) - old_species)
    if not new_species:
        sys.exit("No species in the test split of splits_40.csv beyond those of eval_batch.csv.")
    print(f"Seed {SEED}. Stage 1 batch: {len(old)} photos, {len(old_species)} species. "
          f"New species: {len(new_species)}, {PER_SPECIES} test photos each.")

    parts = []
    for species in new_species:
        sub = test[test["species"] == species].sort_values("observation_id", key=lambda x: x.astype(int)).reset_index(drop=True)
        if len(sub) < PER_SPECIES:
            sys.exit(f"{species} has only {len(sub)} test photos")
        parts.append(pick(sub, species_rng(species)))
    new = pd.concat(parts, ignore_index=True)

    assert (new["split"] == "test").all()
    assert new["observation_id"].is_unique
    assert not set(new["observation_id"]) & set(old["observation_id"]), "a new photo is already in the stage 1 batch"
    assert (new.groupby("species").size() == PER_SPECIES).all()

    batch = pd.concat([old, new[columns]], ignore_index=True)
    tmp = OUT.with_name(OUT.name + ".tmp")
    batch.to_csv(tmp, index=False)
    back = pd.read_csv(tmp, dtype=str, keep_default_na=False)
    still_old = pd.read_csv(OLD_BATCH, dtype=str, keep_default_na=False)
    if not back.iloc[:len(still_old)].reset_index(drop=True).equals(still_old):
        tmp.unlink()
        sys.exit("CHECK FAILED: the first rows of the new file differ from eval_batch.csv. Nothing was written.")
    assert len(back) == len(old) + PER_SPECIES * len(new_species)
    assert back["observation_id"].is_unique
    os.replace(tmp, OUT)
    print(f"Saved {OUT} ({len(back)} photos: {len(still_old)} from stage 1, verified identical, + {len(new)} new)")

    # observers (user_id is looked up from the clean manifest and is not written to the file)
    user = clean.set_index("observation_id")["user_id"]
    new_users = new["observation_id"].map(user)
    old_users = old["observation_id"].map(user)
    print("\nNew species: test photos, observers among them, observers in the batch")
    print(f"  {'species':<30} {'test photos':>11} {'test observers':>14} {'in batch':>9}")
    for species in new_species:
        t = test[test["species"] == species]
        b = new[new["species"] == species]
        flag = "" if b["user_id"].nunique() == PER_SPECIES else "   (fewer observers than photos)"
        print(f"  {species:<30} {len(t):>11} {t['user_id'].nunique():>14} {b['user_id'].nunique():>9}{flag}")
    print(f"\nObservers in the stage 1 rows: {old_users.nunique()} (for {len(old)} photos)")
    print(f"Observers in the new rows:     {new_users.nunique()} (for {len(new)} photos)")
    print(f"Observers in the whole batch:  {pd.concat([old_users, new_users]).nunique()} (for {len(batch)} photos)")
    print(f"Observers in both parts:       {len(set(old_users) & set(new_users))}")


if __name__ == "__main__":
    sys.exit(main())
