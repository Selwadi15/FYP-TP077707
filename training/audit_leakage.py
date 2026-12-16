"""Audit the splits for leakage. Read-only. Run: python training/audit_leakage.py (no GPU).
Reads data/manifest_clean.csv, a splits file (default data/splits.csv), data/raw/ and the test_predictions.csv of three
runs. Writes only into the output folder (default results/audit/).
Options: --splits, --out, --runs (run names) and --hashes (file_hashes.csv of an earlier run, so photos are not hashed again).
Checks: 1) no observation_id or file hash in two splits; 2) no user_id in two splits within a species; 3) observers
in several splits across species; 4) 64-bit dHash, smallest Hamming distance from each test photo to any training
photo (listed at 5 or less; it finds near copies, not mirrored or cropped ones); 5) test photos with a same-species
training photo within 1 km on the same day by another observer; 6) test accuracy for observers seen in training and
not seen, with a 95% bootstrap interval resampled by observer (10000, seed 42); 7) the same for test photos that have
a same-species training photo on the same date.
"""

import argparse
import hashlib
import io
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "data" / "manifest_clean.csv"
SPLITS = ROOT / "data" / "splits.csv"
OUT = ROOT / "results" / "audit"
RUNS = ["r50_ft_s42", "r50_ft30_s43", "r50_ft30_s44"]
HASHES = None     # path of an earlier file_hashes.csv, or None to hash every photo

SEED = 42
N_BOOT = 10000
NEAR_DISTANCE = 5
RADIUS_KM = 1.0
THREADS = 8
POPCOUNT = np.array([bin(i).count("1") for i in range(256)], dtype=np.uint8)

lines = []


def say(text=""):
    print(text, flush=True)
    lines.append(str(text))


# hashing

def dhash_value(im):
    g = im.convert("L").resize((9, 8), Image.LANCZOS)
    a = np.asarray(g, dtype=np.int16)
    bits = (a[:, 1:] > a[:, :-1]).astype(np.uint8).flatten()              # 64 bits
    return int.from_bytes(np.packbits(bits).tobytes(), "big")


def hash_file(rel_path):
    try:
        data = (ROOT / rel_path).read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        with Image.open(io.BytesIO(data)) as im:
            return sha, dhash_value(im), ""
    except Exception as e:
        return "", 0, f"{type(e).__name__}: {e}"


def hamming_to_all(h, all_hashes):
    x = np.bitwise_xor(all_hashes, np.uint64(h))
    return POPCOUNT[x.view(np.uint8)].reshape(-1, 8).sum(axis=1)


def haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = np.radians(lat1), np.radians(lat2)
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(np.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371.0088 * np.arcsin(np.sqrt(a))


# bootstrap

def observer_bootstrap(user_ids, seen, correct):
    """Accuracy(seen observers) - accuracy(unseen observers), resampling whole observers. seen is per photo but
    constant within an observer."""
    d = pd.DataFrame({"u": user_ids, "seen": seen, "c": correct})
    g = d.groupby("u").agg(n=("c", "size"), c=("c", "sum"), seen=("seen", "first"), k=("seen", "nunique"))
    assert (g["k"] == 1).all()
    n, c, s = g["n"].values.astype(float), g["c"].values.astype(float), g["seen"].values.astype(bool)
    n1, c1, n0, c0 = np.where(s, n, 0), np.where(s, c, 0), np.where(~s, n, 0), np.where(~s, c, 0)
    point = c1.sum() / n1.sum() - c0.sum() / n0.sum()
    idx = np.random.default_rng(SEED).integers(0, len(g), size=(N_BOOT, len(g)))
    with np.errstate(divide="ignore", invalid="ignore"):
        diff = c1[idx].sum(1) / n1[idx].sum(1) - c0[idx].sum(1) / n0[idx].sum(1)
    ok = np.isfinite(diff)
    return {"accuracy_seen": float(c1.sum() / n1.sum()), "accuracy_unseen": float(c0.sum() / n0.sum()),
            "difference_seen_minus_unseen": float(point),
            "ci95": [float(np.percentile(diff[ok], 2.5)), float(np.percentile(diff[ok], 97.5))],
            "photos_seen": int(n1.sum()), "photos_unseen": int(n0.sum()),
            "observers_seen": int(s.sum()), "observers_unseen": int((~s).sum()),
            "resamples_used": int(ok.sum())}


def observer_bootstrap_flagged(user_ids, flagged, correct):
    """Accuracy(flagged photos) - accuracy(other photos), resampling whole observers. Unlike observer_bootstrap, the
    flag belongs to the photo, so one observer can have both flagged and other photos."""
    d = pd.DataFrame({"u": user_ids, "f": np.asarray(flagged, dtype=bool), "c": np.asarray(correct, dtype=float)})
    d["n1"], d["c1"] = d["f"].astype(float), d["c"] * d["f"]
    d["n0"], d["c0"] = (~d["f"]).astype(float), d["c"] * (~d["f"])
    g = d.groupby("u")[["n1", "c1", "n0", "c0"]].sum()
    n1, c1, n0, c0 = (g[k].values for k in ("n1", "c1", "n0", "c0"))
    point = c1.sum() / n1.sum() - c0.sum() / n0.sum()
    idx = np.random.default_rng(SEED).integers(0, len(g), size=(N_BOOT, len(g)))
    with np.errstate(divide="ignore", invalid="ignore"):
        diff = c1[idx].sum(1) / n1[idx].sum(1) - c0[idx].sum(1) / n0[idx].sum(1)
    ok = np.isfinite(diff)
    return {"accuracy_flagged": float(c1.sum() / n1.sum()), "accuracy_other": float(c0.sum() / n0.sum()),
            "difference_flagged_minus_other": float(point),
            "ci95": [float(np.percentile(diff[ok], 2.5)), float(np.percentile(diff[ok], 97.5))],
            "photos_flagged": int(n1.sum()), "photos_other": int(n0.sum()),
            "observers_with_flagged_photos": int((n1 > 0).sum()), "observers_with_other_photos": int((n0 > 0).sum()),
            "resamples_used": int(ok.sum())}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    summary = {}

    manifest = pd.read_csv(MANIFEST, dtype=str, keep_default_na=False)
    splits = pd.read_csv(SPLITS, dtype=str, keep_default_na=False)
    m = manifest.merge(splits[["observation_id", "split"]], on="observation_id", how="inner")
    say(f"Photos in manifest_clean.csv: {len(manifest)}; with a split: {len(m)}. "
        + ", ".join(f"{k} {v}" for k, v in m["split"].value_counts().items()))
    say(f"Seed {SEED}. Output folder: {OUT}")

    # hash every file once (SHA-256 and dHash)
    if HASHES:
        # reuse the hashes of an earlier run: the same photo has the same hash in every split
        old = pd.read_csv(HASHES, dtype=str, keep_default_na=False).set_index("observation_id")
        say(f"\nReusing hashes from {HASHES}")
        m = m[m["observation_id"].isin(old.index)].reset_index(drop=True)
        m["sha256"] = old.loc[m["observation_id"], "sha256"].values
        m["dhash"] = np.array([int(v, 16) for v in old.loc[m["observation_id"], "dhash"]], dtype=np.uint64)
        m["hash_error"] = ""
    else:
        say("\nHashing all photos (SHA-256 and dHash)...")
        with ThreadPoolExecutor(THREADS) as pool:
            res = list(pool.map(hash_file, m["local_path"]))
        m["sha256"] = [r[0] for r in res]
        m["dhash"] = np.array([r[1] for r in res], dtype=np.uint64)
        m["hash_error"] = [r[2] for r in res]
    bad = m[m["hash_error"] != ""]
    say(f"Files that could not be read: {len(bad)}")
    summary["unreadable_files"] = int(len(bad))
    m = m[m["hash_error"] == ""].reset_index(drop=True)
    m[["observation_id", "user_id", "species", "split", "sha256"]].assign(dhash=[f"{int(v):016x}" for v in m["dhash"]]) \
        .to_csv(OUT / "file_hashes.csv", index=False)

    # 1. observation ids and file hashes across splits
    say("\n== 1. Observation IDs and file hashes across splits")
    dup_ids_splits = int(splits["observation_id"].duplicated().sum())
    obs_multi = int((splits.groupby("observation_id")["split"].nunique() > 1).sum())
    dup_ids_manifest = int(manifest["observation_id"].duplicated().sum())
    sha_split = m.groupby("sha256")["split"].nunique()
    sha_multi = int((sha_split > 1).sum())
    sha_groups = int((m.groupby("sha256").size() > 1).sum())
    say(f"  observation_id repeated in splits.csv: {dup_ids_splits}; in manifest_clean.csv: {dup_ids_manifest}")
    say(f"  observation_id in more than one split: {obs_multi}")
    say(f"  identical files (SHA-256) in more than one split: {sha_multi}  (groups of identical files in all: {sha_groups})")
    summary["check1"] = {"observation_id_repeated_in_splits": dup_ids_splits, "observation_id_in_multiple_splits": obs_multi,
                         "sha256_groups_in_multiple_splits": sha_multi, "sha256_duplicate_groups_total": sha_groups}

    # 2. observers within species
    say("\n== 2. Observers across splits within a species")
    per_sp = m.groupby(["species", "user_id"])["split"].nunique()
    n_sp_multi = int((per_sp > 1).sum())
    say(f"  (species, user_id) pairs that appear in more than one split: {n_sp_multi} of {len(per_sp)}")
    summary["check2"] = {"species_user_pairs_in_multiple_splits": n_sp_multi, "pairs_total": int(len(per_sp))}

    # 3. observers across species
    say("\n== 3. Observers in more than one split across different species")
    by_user = m.groupby("user_id")
    n_splits = by_user["split"].nunique()
    multi = n_splits[n_splits > 1].index
    affected = m[m["user_id"].isin(multi)]
    table = (affected.groupby(["user_id", "split"]).size().unstack(fill_value=0)
             .reindex(columns=["train", "val", "test"], fill_value=0))
    table["n_photos"] = table.sum(axis=1)
    table["species"] = affected.groupby("user_id")["species"].apply(lambda s: "; ".join(sorted(set(s))))
    table.sort_values("n_photos", ascending=False).to_csv(OUT / "observers_across_splits.csv")
    say(f"  observers in total: {len(n_splits)}; in more than one split: {len(multi)}")
    say(f"  photos of those observers: {len(affected)} of {len(m)} ({len(affected) / len(m):.1%}); "
        + ", ".join(f"{k} {v}" for k, v in affected["split"].value_counts().items()))
    summary["check3"] = {"observers_total": int(len(n_splits)), "observers_in_multiple_splits": int(len(multi)),
                         "photos_affected": int(len(affected)),
                         "photos_affected_by_split": {k: int(v) for k, v in affected["split"].value_counts().items()}}

    # 4. perceptual hash, nearest training photo for each test photo
    say(f"\n== 4. Near duplicates: dHash Hamming distance, each test photo against all training photos")
    train, test = m[m["split"] == "train"].reset_index(drop=True), m[m["split"] == "test"].reset_index(drop=True)
    train_hashes = train["dhash"].values.astype(np.uint64)
    near = []
    for h in test["dhash"].values.astype(np.uint64):
        d = hamming_to_all(int(h), train_hashes)
        j = int(d.argmin())
        near.append((int(d[j]), j))
    test["nearest_distance"] = [n[0] for n in near]
    test["train_idx"] = [n[1] for n in near]
    for col in ["observation_id", "user_id", "species", "local_path"]:
        test[f"train_{col}"] = train.loc[test["train_idx"], col].values
    test["same_species"] = (test["species"] == test["train_species"]).astype(int)
    test["same_observer"] = (test["user_id"] == test["train_user_id"]).astype(int)
    keep = ["observation_id", "user_id", "species", "local_path", "nearest_distance", "train_observation_id",
            "train_user_id", "train_species", "train_local_path", "same_species", "same_observer"]
    test[keep].rename(columns={"observation_id": "test_observation_id", "user_id": "test_user_id",
                               "species": "test_species", "local_path": "test_path",
                               "train_local_path": "train_path"}).to_csv(OUT / "test_nearest_train_hash.csv", index=False)
    nd = test[test["nearest_distance"] <= NEAR_DISTANCE].sort_values("nearest_distance")
    nd[keep].rename(columns={"observation_id": "test_observation_id", "user_id": "test_user_id",
                             "species": "test_species", "local_path": "test_path",
                             "train_local_path": "train_path"}).to_csv(OUT / "near_duplicates.csv", index=False)
    cuts = {c: int((test["nearest_distance"] <= c).sum()) for c in (0, 2, 5, 10)}
    say(f"  test photos: {len(test)}; training photos compared: {len(train)}")
    say("  test photos with nearest training photo at Hamming distance <= " +
        ", ".join(f"{c}: {n}" for c, n in cuts.items()))
    say(f"  listed in near_duplicates.csv (distance <= {NEAR_DISTANCE}): {len(nd)}; of those same species "
        f"{int(nd['same_species'].sum())}, same observer {int(nd['same_observer'].sum())}")
    summary["check4"] = {"test_photos": int(len(test)), "count_at_most": {str(c): n for c, n in cuts.items()},
                         "near_duplicates_listed": int(len(nd)),
                         "near_duplicates_same_species": int(nd["same_species"].sum()),
                         "near_duplicates_same_observer": int(nd["same_observer"].sum()),
                         "median_nearest_distance": float(test["nearest_distance"].median())}

    # 5. same species, same day, within 1 km, different observer
    say(f"\n== 5. Test photos with a training photo of the same species within {RADIUS_KM:g} km on the same day, "
        "by a different observer")
    for df_ in (train, test):
        df_["lat"] = pd.to_numeric(df_["latitude"], errors="coerce")
        df_["lon"] = pd.to_numeric(df_["longitude"], errors="coerce")
    has = test[test["lat"].notna() & test["lon"].notna() & (test["date"] != "")]
    tr_ok = train[train["lat"].notna() & train["lon"].notna() & (train["date"] != "")]
    groups = {k: g for k, g in tr_ok.groupby(["species", "date"])}
    matches, same_day_species = [], 0
    for _, r in has.iterrows():
        g = groups.get((r["species"], r["date"]))
        if g is None:
            continue
        g = g[g["user_id"] != r["user_id"]]
        if g.empty:
            continue
        same_day_species += 1
        dist = haversine_km(r["lat"], r["lon"], g["lat"].values, g["lon"].values)
        close = np.where(dist <= RADIUS_KM)[0]
        if len(close):
            k = close[np.argmin(dist[close])]
            matches.append({"test_observation_id": r["observation_id"], "test_user_id": r["user_id"],
                            "species": r["species"], "date": r["date"], "distance_km": round(float(dist[k]), 3),
                            "train_observation_id": g.iloc[k]["observation_id"], "train_user_id": g.iloc[k]["user_id"],
                            "test_path": r["local_path"], "train_path": g.iloc[k]["local_path"]})
    pd.DataFrame(matches).to_csv(OUT / "same_day_nearby.csv", index=False)
    say(f"  test photos with latitude, longitude and date: {len(has)} of {len(test)}")
    say(f"  with a different observer's training photo of the same species on the same day (any distance): {same_day_species}")
    say(f"  of those within {RADIUS_KM:g} km: {len(matches)}  (listed in same_day_nearby.csv)")
    say("  Note: iNaturalist hides the exact position of many threatened species (coordinates_obscured), so a distance")
    say("  here can be off by many km; this count is a rough indicator, not an exact one.")
    summary["check5"] = {"test_photos_with_location_and_date": int(len(has)),
                         "same_species_same_day_different_observer_any_distance": same_day_species,
                         "within_radius": int(len(matches)), "radius_km": RADIUS_KM}

    # 6. accuracy for observers seen / unseen in training
    say("\n== 6. Test accuracy: observers who also have training photos vs observers who do not")
    train_users = set(train["user_id"])
    frames = []
    for run in RUNS:
        p = pd.read_csv(ROOT / "results" / "runs" / run / "test_predictions.csv", dtype={"observation_id": str,
                        "user_id": str}, keep_default_na=False)[["observation_id", "user_id", "correct"]]
        frames.append(p.set_index("observation_id").rename(columns={"correct": run}))
    base = frames[0][["user_id"]]
    for f in frames[1:]:
        assert set(f.index) == set(base.index), "runs were not evaluated on the same test photos"
    allp = base.join([f[[f.columns[-1]]] for f in frames], how="inner").reset_index()
    assert len(allp) == len(test), "test_predictions.csv does not cover the split's test photos"
    allp["seen"] = allp["user_id"].isin(train_users)
    allp["mean_of_runs"] = allp[RUNS].mean(axis=1)
    out6 = {}
    for name in RUNS + ["mean_of_runs"]:
        if allp["seen"].sum() == 0 or (~allp["seen"]).sum() == 0:
            say("  No test observer appears in training (or all do): nothing to compare.")   # observer-disjoint split
            break
        out6[name] = observer_bootstrap(allp["user_id"].values, allp["seen"].values, allp[name].values.astype(float))
        r = out6[name]
        say(f"  {name:<14} seen {r['accuracy_seen']:.4f} ({r['photos_seen']} photos, {r['observers_seen']} observers) | "
            f"unseen {r['accuracy_unseen']:.4f} ({r['photos_unseen']} photos, {r['observers_unseen']} observers) | "
            f"difference {r['difference_seen_minus_unseen']:+.4f}, 95% interval [{r['ci95'][0]:+.4f}, {r['ci95'][1]:+.4f}]")
    pd.DataFrame([{"run": k, **{a: (b if not isinstance(b, list) else f"{b[0]:.5f} to {b[1]:.5f}")
                                for a, b in v.items()}} for k, v in out6.items()]).to_csv(
        OUT / "observer_seen_accuracy.csv", index=False)
    say("  An interval that includes 0 means the data cannot show a difference; it does not prove there is none.")
    summary["check6"] = out6

    # 7. accuracy for test photos with a same-species, same-day training photo by another observer
    say("\n== 7. Test accuracy: photos with a same-species, same-day training photo by a different observer (any distance)"
        " against the other test photos")
    day_users = train[train["date"] != ""].groupby(["species", "date"])["user_id"].apply(set).to_dict()
    flag_rows = []
    for _, r in test.iterrows():
        if r["date"] == "":
            continue
        others = day_users.get((r["species"], r["date"]), set()) - {r["user_id"]}
        if others:
            flag_rows.append({"test_observation_id": r["observation_id"], "test_user_id": r["user_id"],
                              "species": r["species"], "date": r["date"], "training_observers_same_day": len(others)})
    flagged_df = pd.DataFrame(flag_rows, columns=["test_observation_id", "test_user_id", "species", "date",
                                                  "training_observers_same_day"])
    flagged_df.to_csv(OUT / "same_day_test_photos.csv", index=False)
    allp["same_day"] = allp["observation_id"].isin(set(flagged_df["test_observation_id"]))
    say(f"  test photos with a date: {int((test['date'] != '').sum())} of {len(test)}; flagged: {int(allp['same_day'].sum())}"
        f" (listed in same_day_test_photos.csv)")
    out7 = {}
    if allp["same_day"].sum() == 0 or (~allp["same_day"]).sum() == 0:
        say("  Nothing to compare: all or none of the test photos are flagged.")
    else:
        for name in RUNS + ["mean_of_runs"]:
            out7[name] = observer_bootstrap_flagged(allp["user_id"].values, allp["same_day"].values,
                                                    allp[name].values.astype(float))
            r = out7[name]
            say(f"  {name:<14} flagged {r['accuracy_flagged']:.4f} ({r['photos_flagged']} photos, "
                f"{r['observers_with_flagged_photos']} observers) | other {r['accuracy_other']:.4f} "
                f"({r['photos_other']} photos, {r['observers_with_other_photos']} observers) | "
                f"difference {r['difference_flagged_minus_other']:+.4f}, 95% interval "
                f"[{r['ci95'][0]:+.4f}, {r['ci95'][1]:+.4f}]")
        pd.DataFrame([{"run": k, **{a: (b if not isinstance(b, list) else f"{b[0]:.5f} to {b[1]:.5f}")
                                    for a, b in v.items()}} for k, v in out7.items()]).to_csv(
            OUT / "same_day_accuracy.csv", index=False)
        say("  A same-day photo of the same species may show a different animal; this is a rough indicator of shared "
            "sightings, not proof. An interval that includes 0 means the data cannot show a difference.")
    summary["check7"] = {"test_photos_flagged": int(allp["same_day"].sum()), "results": out7}

    (OUT / "audit_summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    (OUT / "audit_report.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    say(f"\nSaved to {OUT}: audit_summary.json, audit_report.txt, near_duplicates.csv, test_nearest_train_hash.csv, "
        "same_day_nearby.csv, observers_across_splits.csv, observer_seen_accuracy.csv, file_hashes.csv")


def parse_args():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--splits", default="data/splits.csv")
    ap.add_argument("--out", default="results/audit")
    ap.add_argument("--runs", nargs=3, default=RUNS)
    ap.add_argument("--hashes", default=None)
    return ap.parse_args()


if __name__ == "__main__":
    a = parse_args()
    SPLITS, OUT, RUNS = ROOT / a.splits, ROOT / a.out, list(a.runs)
    HASHES = ROOT / a.hashes if a.hashes else None
    main()
