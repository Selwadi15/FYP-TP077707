"""Can a trained model tell known species from unknown ones? Known photos are the test split, unknown photos come from
tools/download_unknown.py. Run: python training/unknown_scores.py --run <run> [--splits data/splits_40.csv]

Scores (higher = looks more like a known species): msp (calibrated max softmax, what the app shows), energy and
max_logit. For each: AUROC, AUPR in both directions, and the false acceptance rate of unknown photos when 95% of
known test photos are accepted. A second rate uses the threshold that accepts 95% of known VALIDATION photos. These
thresholds are for reporting and never replace threshold.json. Unknown photos that duplicate a training photo
(SHA-256, or dHash distance 5 or less as in audit_leakage.py) are excluded and listed.
Output in results/unknown/, files start with the run name. No confidence intervals; n is in every table.
"""

import argparse
import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import torch
from PIL import Image
from scipy.special import log_softmax, logsumexp
from sklearn.metrics import average_precision_score, roc_auc_score, roc_curve

import common
import evaluate

SEED = 42
KNOWN_ACCEPT = 0.95
HAMMING_MAX = 5                      # near duplicate, as in audit_leakage.py check 4
UNKNOWN_MANIFEST = common.ROOT / "data" / "unknown" / "manifest_unknown.csv"
GROUPS_CSV = common.ROOT / "data" / "unknown" / "groups.csv"
OUT_DIR = common.ROOT / "results" / "unknown"
SCORES = ("msp", "energy", "max_logit")
POPCOUNT = np.array([bin(i).count("1") for i in range(256)], dtype=np.uint8)


# duplicates

def file_hashes(path):
    """(sha256 hex, 64-bit dHash as int). dHash is the same as in training/audit_leakage.py."""
    data = Path(path).read_bytes()
    with Image.open(Path(path)) as im:
        g = im.convert("L").resize((9, 8), Image.LANCZOS)
    a = np.asarray(g, dtype=np.int16)
    bits = (a[:, 1:] > a[:, :-1]).astype(np.uint8).flatten()
    return hashlib.sha256(data).hexdigest(), int.from_bytes(np.packbits(bits).tobytes(), "big")


def hash_many(paths):
    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(file_hashes, paths))


def hamming_to_all(h, all_hashes):
    x = np.bitwise_xor(all_hashes, np.uint64(h))
    return POPCOUNT[x.view(np.uint8)].reshape(-1, 8).sum(axis=1)


def find_duplicates(unknown, train):
    """Rows of `unknown` that are an exact or near duplicate of a photo in `train`. Returns a DataFrame."""
    print(f"Hashing {len(train)} training photos and {len(unknown)} unknown photos for the duplicate check...")
    th = hash_many([common.ROOT / p for p in train["local_path"]])
    uh = hash_many([common.ROOT / p for p in unknown["local_path"]])
    t_sha = {s: i for i, (s, _) in enumerate(th)}
    t_dh = np.array([d for _, d in th], dtype=np.uint64)
    rows = []
    for i, (sha, dh) in enumerate(uh):
        j, kind, dist = None, None, None
        if sha in t_sha:
            j, kind, dist = t_sha[sha], "exact", 0
        else:
            d = hamming_to_all(dh, t_dh)
            k = int(d.argmin())
            if d[k] <= HAMMING_MAX:
                j, kind, dist = k, "near", int(d[k])
        if j is not None:
            rows.append({"unknown_observation_id": unknown["observation_id"].iloc[i],
                         "unknown_species": unknown["species"].iloc[i],
                         "unknown_path": unknown["local_path"].iloc[i], "match": kind, "hamming": dist,
                         "train_observation_id": train["observation_id"].iloc[j],
                         "train_species": train["species"].iloc[j], "train_path": train["local_path"].iloc[j]})
    return pd.DataFrame(rows, columns=["unknown_observation_id", "unknown_species", "unknown_path", "match", "hamming",
                                       "train_observation_id", "train_species", "train_path"])


# scores and metrics

def compute_scores(logits, T):
    p = np.exp(log_softmax(logits / T, axis=1))
    return {"msp": p.max(axis=1), "energy": T * logsumexp(logits / T, axis=1), "max_logit": logits.max(axis=1)}, p.argmax(axis=1)


def accept_threshold(known_scores, accept=KNOWN_ACCEPT):
    """Lowest score t such that at least `accept` of the known photos have score >= t."""
    s = np.sort(known_scores)
    k = int(np.floor((1.0 - accept) * len(s)))
    return float(s[k])


def pair_metrics(known, unknown):
    y = np.r_[np.ones(len(known)), np.zeros(len(unknown))]
    s = np.r_[known, unknown]
    return {"auroc": float(roc_auc_score(y, s)),
            "aupr_known_positive": float(average_precision_score(y, s)),
            "aupr_unknown_positive": float(average_precision_score(1 - y, -s))}


def far_at(threshold, known, unknown):
    return float((unknown >= threshold).mean()), float((known >= threshold).mean())


# plots

def roc_plot(path, run, known, unknown, groups_of_unknown, msp_known):
    two = groups_of_unknown is not None
    fig, axes = plt.subplots(1, 2 if two else 1, figsize=(12 if two else 6.5, 5.2), facecolor="white", squeeze=False)
    ax = axes[0, 0]
    for name, color in zip(SCORES, ("#4c78a8", "#f58518", "#54a24b")):
        y = np.r_[np.ones(len(known[name])), np.zeros(len(unknown[name]))]
        fpr, tpr, _ = roc_curve(y, np.r_[known[name], unknown[name]])
        ax.plot(fpr, tpr, color=color, label=f"{name} (AUROC {roc_auc_score(y, np.r_[known[name], unknown[name]]):.3f})")
    ax.plot([0, 1], [0, 1], "k:", lw=1)
    ax.axhline(KNOWN_ACCEPT, color="red", ls="--", lw=1, label="95% of known accepted")
    ax.set_xlabel("false acceptance rate (unknown photos accepted)")
    ax.set_ylabel("known test photos accepted")
    ax.set_title("Known against unknown, all unknown photos")
    ax.legend(loc="lower right", fontsize=8)
    if two:
        ax = axes[0, 1]
        for g, color in zip(sorted(groups_of_unknown), plt.get_cmap("tab10").colors):
            m = groups_of_unknown[g]
            y = np.r_[np.ones(len(msp_known)), np.zeros(int(m.sum()))]
            sc = np.r_[msp_known, unknown["msp"][m]]
            fpr, tpr, _ = roc_curve(y, sc)
            ax.plot(fpr, tpr, color=color, label=f"{g} (n={int(m.sum())}, AUROC {roc_auc_score(y, sc):.3f})")
        ax.plot([0, 1], [0, 1], "k:", lw=1)
        ax.axhline(KNOWN_ACCEPT, color="red", ls="--", lw=1)
        ax.set_xlabel("false acceptance rate (unknown photos accepted)")
        ax.set_title("Calibrated max softmax, by group")
        ax.legend(loc="lower right", fontsize=8)
    fig.suptitle(f"{run}: ROC with known test photos as the positive class", fontsize=12)
    fig.tight_layout()
    fig.savefig(path, dpi=150, facecolor="white")
    plt.close(fig)


# main

def forward(model, df, device):
    loader = common.make_loader(df, common.eval_transform(), 64, shuffle=False, num_workers=4)
    return evaluate.get_logits(model, loader, device).astype(np.float64)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", default="r50_ft_s42")
    ap.add_argument("--splits", default=None,
                    help="splits file, relative to the project root. Default: the one named in the run's config.json")
    ap.add_argument("--unknown-manifest", default=str(UNKNOWN_MANIFEST))
    ap.add_argument("--groups", default=str(GROUPS_CSV))
    args = ap.parse_args()

    run_dir = common.RUNS_DIR / args.run
    thr_path = run_dir / "threshold.json"
    if not thr_path.is_file():
        sys.exit(f"{thr_path} not found. Run training/threshold.py for this run first.")
    thr = json.loads(thr_path.read_text(encoding="utf-8"))
    if thr.get("run") != args.run:
        sys.exit(f"threshold.json belongs to run {thr.get('run')}, not {args.run}")
    T, threshold = float(thr["temperature"]), float(thr["threshold"])
    splits_path = common.splits_for_runs([args.run], args.splits)
    common.check_run_splits(run_dir, splits_path)

    classes = common.get_classes(splits_path)
    man_path = Path(args.unknown_manifest)
    if not man_path.is_file():
        sys.exit(f"{man_path} not found. Run tools/download_unknown.py first.")
    unknown = pd.read_csv(man_path, dtype=str, keep_default_na=False)
    clash = sorted(set(unknown["species"].str.lower()) & {c.lower() for c in classes})
    if clash:
        sys.exit(f"these 'unknown' species are classes of the model: {clash}")
    missing = [p for p in unknown["local_path"] if not (common.ROOT / p).is_file()]
    if missing:
        sys.exit(f"{len(missing)} unknown photos are not on disk (first: {missing[0]})")
    unknown["label"] = 0                                          # dummy label, only the logits are used

    df = common.load_frame(splits=("train", "val", "test"), splits_path=splits_path)
    train, val, test = (df[df["split"] == s].reset_index(drop=True) for s in ("train", "val", "test"))
    print(f"Seed {SEED}. Run {args.run}, splits {common.splits_label(splits_path)}. Temperature {T:.6f}, "
          f"threshold {threshold:.6f}. Known test {len(test)}, validation {len(val)}, unknown photos {len(unknown)}.")

    # duplicates of training photos are removed from the unknown set
    dup = find_duplicates(unknown, train)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    dup.to_csv(OUT_DIR / f"{args.run}_excluded_duplicates.csv", index=False)
    drop = set(dup["unknown_observation_id"])
    unknown = unknown[~unknown["observation_id"].isin(drop)].reset_index(drop=True)
    print(f"Excluded {len(drop)} unknown photos as duplicates of training photos "
          f"({int((dup['match'] == 'exact').sum())} exact, {int((dup['match'] == 'near').sum())} near).")
    if len(unknown) == 0:
        sys.exit("no unknown photos left")

    device = torch.device("cuda")
    common.set_seed(SEED)
    ck = torch.load(run_dir / "best.pt", map_location="cpu", weights_only=False)
    assert ck["classes"] == classes, "class list in best.pt differs from the classes of the splits file"
    model = common.build_model(ck["arch"], len(classes), pretrained=False)
    model.load_state_dict(ck["model"])
    model = model.to(device).eval()
    k_logits, v_logits, u_logits = forward(model, test, device), forward(model, val, device), forward(model, unknown, device)
    known, k_pred = compute_scores(k_logits, T)
    val_known, _ = compute_scores(v_logits, T)
    unk, u_pred = compute_scores(u_logits, T)
    k_correct = k_pred == test["label"].astype(int).values
    print(f"Known test accuracy with these logits: {k_correct.mean():.4f}")

    # overall, per score
    overall = []
    for name in SCORES:
        t_test = accept_threshold(known[name])
        far_t, known_acc_t = far_at(t_test, known[name], unk[name])
        t_val = accept_threshold(val_known[name])
        far_v, known_acc_v = far_at(t_val, known[name], unk[name])
        overall.append({"score": name, "n_known_test": len(test), "n_unknown": len(unknown),
                        **pair_metrics(known[name], unk[name]),
                        "threshold_known_test_95": t_test, "known_accepted_at_that": known_acc_t, "far_at_known_test_95": far_t,
                        "threshold_known_val_95": t_val, "known_test_accepted_at_that": known_acc_v, "far_at_known_val_95": far_v})
    overall = pd.DataFrame(overall)
    overall.to_csv(OUT_DIR / f"{args.run}_overall.csv", index=False)
    thresholds95 = dict(zip(overall["score"], overall["threshold_known_test_95"]))

    # groups
    groups = None
    gpath = Path(args.groups)
    if gpath.is_file():
        g = pd.read_csv(gpath, dtype=str, keep_default_na=False)
        if not {"species", "group"} <= set(g.columns):
            sys.exit(f"{gpath} needs columns species,group")
        gmap = {s.strip().lower(): v.strip() for s, v in zip(g["species"], g["group"])}
        unknown["group"] = unknown["species"].str.lower().map(gmap).fillna("(no group)")
        groups = {v: (unknown["group"] == v).values for v in sorted(unknown["group"].unique())}
        no_group = sorted(set(unknown.loc[unknown["group"] == "(no group)", "species"]))
        if no_group:
            print(f"NOTE: no group given in {gpath.name} for: {', '.join(no_group)}")
    else:
        unknown["group"] = ""
        print(f"NOTE: {gpath} not found, so the per-group results are skipped.")

    unconfirmed_unk = unk["msp"] < threshold
    unconfirmed_known = known["msp"] < threshold
    classes_arr = np.array(classes)

    def block(mask):
        """Metrics of the unknown photos selected by `mask`, against all known test photos."""
        row = {"n_photos": int(mask.sum())}
        for name in SCORES:
            m = pair_metrics(known[name], unk[name][mask]) if mask.sum() else {"auroc": np.nan}
            row[f"auroc_{name}"] = m["auroc"]
            row[f"far95_{name}"] = float((unk[name][mask] >= thresholds95[name]).mean()) if mask.sum() else np.nan
        row["unconfirmed_share"] = float(unconfirmed_unk[mask].mean()) if mask.sum() else np.nan
        row["n_unconfirmed"] = int(unconfirmed_unk[mask].sum())
        row["mean_msp"] = float(unk["msp"][mask].mean()) if mask.sum() else np.nan
        top = pd.Series(classes_arr[u_pred[mask]]).value_counts() if mask.sum() else pd.Series(dtype=int)
        row["most_common_prediction"] = top.index[0] if len(top) else ""
        row["most_common_prediction_share"] = float(top.iloc[0] / mask.sum()) if len(top) else np.nan
        return row

    per_species = []
    for sp in sorted(unknown["species"].unique()):
        m = (unknown["species"] == sp).values
        per_species.append({"species": sp, "group": unknown.loc[m, "group"].iloc[0], **block(m)})
    per_species = pd.DataFrame(per_species)
    per_species.to_csv(OUT_DIR / f"{args.run}_per_species.csv", index=False)

    per_group = None
    if groups is not None:
        per_group = pd.DataFrame([{"group": v, "n_species": int(unknown.loc[m, "species"].nunique()), **block(m)}
                                  for v, m in groups.items()])
        per_group.to_csv(OUT_DIR / f"{args.run}_per_group.csv", index=False)

    # what the current threshold already does
    cur = [{"set": "known test photos", "n": len(test), "n_unconfirmed": int(unconfirmed_known.sum()),
            "share_unconfirmed": float(unconfirmed_known.mean())},
           {"set": "known test photos, correct only", "n": int(k_correct.sum()),
            "n_unconfirmed": int(unconfirmed_known[k_correct].sum()), "share_unconfirmed": float(unconfirmed_known[k_correct].mean())},
           {"set": "known test photos, wrong only", "n": int((~k_correct).sum()),
            "n_unconfirmed": int(unconfirmed_known[~k_correct].sum()), "share_unconfirmed": float(unconfirmed_known[~k_correct].mean())},
           {"set": "all unknown photos", "n": len(unknown), "n_unconfirmed": int(unconfirmed_unk.sum()),
            "share_unconfirmed": float(unconfirmed_unk.mean())}]
    if groups is not None:
        for v, m in groups.items():
            cur.append({"set": f"unknown, group {v}", "n": int(m.sum()), "n_unconfirmed": int(unconfirmed_unk[m].sum()),
                        "share_unconfirmed": float(unconfirmed_unk[m].mean())})
    cur = pd.DataFrame(cur)
    cur.insert(0, "threshold", threshold)
    cur.to_csv(OUT_DIR / f"{args.run}_current_threshold.csv", index=False)

    # per photo
    photo = pd.concat([
        pd.DataFrame({"set": "known_test", "observation_id": test["observation_id"], "species": test["species"], "group": "",
                      "pred_species": classes_arr[k_pred], **{n: known[n] for n in SCORES}, "unconfirmed": unconfirmed_known}),
        pd.DataFrame({"set": "unknown", "observation_id": unknown["observation_id"], "species": unknown["species"],
                      "group": unknown["group"], "pred_species": classes_arr[u_pred], **{n: unk[n] for n in SCORES},
                      "unconfirmed": unconfirmed_unk})], ignore_index=True)
    photo.to_csv(OUT_DIR / f"{args.run}_photo_scores.csv", index=False)

    roc_plot(OUT_DIR / f"{args.run}_roc.png", args.run, known, unk, groups, known["msp"])
    summary = {"run": args.run, "splits": common.splits_label(splits_path), "seed": SEED, "temperature": T,
               "threshold": threshold, "known_test_photos": len(test), "unknown_photos_scored": len(unknown),
               "unknown_excluded_as_duplicates": len(drop), "known_accept_rate": KNOWN_ACCEPT,
               "overall": overall.to_dict("records"), "current_threshold": cur.to_dict("records")}
    (OUT_DIR / f"{args.run}_summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")

    # print
    pd.set_option("display.width", 200, "display.max_columns", 30, "display.float_format", "{:.4f}".format)
    print("\nKnown test photos against unknown photos (known = positive class)")
    print(overall[["score", "auroc", "aupr_known_positive", "aupr_unknown_positive", "far_at_known_test_95",
                   "known_accepted_at_that", "far_at_known_val_95", "known_test_accepted_at_that"]].to_string(index=False))
    print(f"\nCurrent threshold {threshold:.4f} (calibrated max softmax)")
    print(cur.to_string(index=False))
    cols = ["species", "group", "n_photos", "auroc_msp", "far95_msp", "auroc_energy", "far95_energy", "auroc_max_logit",
            "far95_max_logit", "unconfirmed_share", "most_common_prediction", "most_common_prediction_share"]
    print("\nPer unknown species (FAR at the threshold that accepts 95% of known test photos)")
    print(per_species[cols].to_string(index=False))
    if per_group is not None:
        print("\nPer group")
        print(per_group[["group", "n_species"] + cols[2:]].to_string(index=False))
    print(f"\nSaved to {OUT_DIR} (files start with {args.run}_)")


if __name__ == "__main__":
    main()
