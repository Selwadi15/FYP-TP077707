"""Compare a baseline arm (head_only runs) with a treatment arm (finetune runs) over several seeds, test split only.
Run: python training/compare_seeds.py --label ft_vs_head --baseline r50_head_s42 r50_head_s43 --treatment r50_ft_s42 r50_ft_s43
(CPU only.) Runs are paired by position and must share a seed and one splits file, and each needs test_predictions.csv.
Output in results/comparisons/seeds_<label>.json, .csv and .txt: per-seed accuracy and macro F1, mean and SD per arm,
per-pair difference with an exact McNemar p-value and a 95% bootstrap interval resampled by observer (10000, seed 42),
the mean difference, a sign test and a paired t-test (n is small), and accuracy for observers seen and unseen in training.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import binomtest, ttest_rel
from sklearn.metrics import f1_score

SEED = 42
N_BOOT = 10000
DEFAULT_SPLITS = "data/splits.csv"
NO_SEEN = "no seen observers (observer-disjoint split)"

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "results" / "runs"
OUT_DIR = ROOT / "results" / "comparisons"


def fail(msg):
    sys.exit(f"ERROR: {msg}")


class Tee:
    def __init__(self):
        self.lines = []

    def __call__(self, text=""):
        print(text)
        self.lines.append(str(text))


def sd(values):
    return float(np.std(values, ddof=1)) if len(values) > 1 else None


def load_run(name):
    d = RUNS / name
    if not d.is_dir():
        fail(f"run folder not found: {d}")
    cfg_path, pred_path = d / "config.json", d / "test_predictions.csv"
    if not cfg_path.is_file():
        fail(f"{cfg_path} not found")
    if not pred_path.is_file():
        fail(f"{pred_path} not found. Run evaluate.py for {name} first.")
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    p = pd.read_csv(pred_path, dtype={"observation_id": str, "user_id": str}, keep_default_na=False)
    need = {"observation_id", "user_id", "true_label", "pred_label", "correct"}
    if not need <= set(p.columns):
        fail(f"{pred_path} lacks columns {sorted(need - set(p.columns))}")
    n_classes = sum(c.startswith("p_") for c in p.columns)
    acc = float(p["correct"].mean())
    f1 = float(f1_score(p["true_label"], p["pred_label"], average="macro", labels=list(range(n_classes)),
                        zero_division=0))
    m = d / "test_metrics.json"                       # the numbers must agree with what evaluate.py saved
    if m.is_file():
        saved = json.loads(m.read_text(encoding="utf-8"))
        if abs(saved["top1_accuracy"] - acc) > 1e-9 or abs(saved["macro_f1"] - f1) > 1e-6:
            fail(f"{name}: test_predictions.csv and test_metrics.json disagree (accuracy {acc:.6f} vs "
                 f"{saved['top1_accuracy']:.6f}, macro F1 {f1:.6f} vs {saved['macro_f1']:.6f})")
    return {"name": name, "cfg": cfg, "pred": p, "accuracy": acc, "macro_f1": f1,
            "seed": int(cfg["seed"]), "mode": cfg.get("mode"), "arch": cfg.get("arch"),
            "splits": cfg.get("splits", DEFAULT_SPLITS), "splits_sha256": cfg.get("splits_sha256")}


def check_same_test_photos(ref, other):
    a, b = ref["pred"], other["pred"]
    if len(a) != len(b):
        fail(f"{ref['name']} has {len(a)} test photos and {other['name']} has {len(b)}")
    if not (a["observation_id"].values == b["observation_id"].values).all():
        fail(f"{ref['name']} and {other['name']} do not have the same test photos in the same order")
    if not (a["true_label"].values == b["true_label"].values).all() or \
            not (a["user_id"].values == b["user_id"].values).all():
        fail(f"{ref['name']} and {other['name']} disagree on true labels or observers")


def observer_bootstrap_diff(user_ids, d):
    """95% interval of mean(d) resampling whole observers. Same code path as evaluate.paired_comparison."""
    n = len(d)
    rng = np.random.default_rng(SEED)
    rng.integers(0, n, size=(N_BOOT, n))              # evaluate.py draws a photo-level bootstrap first; keep the stream equal
    users, inv = np.unique(user_ids, return_inverse=True)
    sum_d = np.bincount(inv, weights=d, minlength=len(users))
    cnt = np.bincount(inv, minlength=len(users)).astype(float)
    uidx = rng.integers(0, len(users), size=(N_BOOT, len(users)))
    diff = sum_d[uidx].sum(axis=1) / cnt[uidx].sum(axis=1)
    return [float(np.percentile(diff, 2.5)), float(np.percentile(diff, 97.5))], int(len(users))


def seen_unseen(run, train_users):
    p = run["pred"]
    seen = p["user_id"].isin(train_users).values
    c = p["correct"].values.astype(float)
    return {"accuracy_seen": float(c[seen].mean()) if seen.any() else None,
            "accuracy_unseen": float(c[~seen].mean()) if (~seen).any() else None,
            "photos_seen": int(seen.sum()), "photos_unseen": int((~seen).sum()),
            "observers_seen": int(p.loc[seen, "user_id"].nunique()),
            "observers_unseen": int(p.loc[~seen, "user_id"].nunique())}


def mean_present(values):
    """Mean of the values that are not None, or None when there are none."""
    present = [v for v in values if v is not None]
    return float(np.mean(present)) if present else None


def fmt(x, nd=4):
    return "n/a" if x is None else f"{x:.{nd}f}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--label", required=True, help="output files are results/comparisons/seeds_<label>.*")
    ap.add_argument("--baseline", nargs="+", default=[], help="baseline run names (head_only), in seed order")
    ap.add_argument("--treatment", nargs="+", required=True, help="treatment run names (finetune), same order")
    args = ap.parse_args()
    if args.baseline and len(args.baseline) != len(args.treatment):
        fail(f"{len(args.baseline)} baseline runs but {len(args.treatment)} treatment runs; they are paired by position")
    say = Tee()

    base = [load_run(r) for r in args.baseline]
    treat = [load_run(r) for r in args.treatment]
    everything = base + treat

    # one splits file for every run
    labels = {r["splits"] for r in everything}
    if len(labels) != 1:
        fail("the runs were trained with different splits files: " + ", ".join(f"{r['name']}={r['splits']}" for r in everything))
    splits_label = labels.pop()
    splits_path = ROOT / splits_label
    if not splits_path.is_file():
        fail(f"splits file not found: {splits_path}")
    sha = hashlib.sha256(splits_path.read_bytes()).hexdigest()
    for r in everything:
        if r["splits_sha256"] and r["splits_sha256"] != sha:
            fail(f"{splits_label} has changed since {r['name']} was trained (SHA-256 differs)")

    # same test photos, same order, in every run
    for r in everything[1:]:
        check_same_test_photos(everything[0], r)

    # pairs: same seed
    for b, t in zip(base, treat):
        if b["seed"] != t["seed"]:
            fail(f"pair {b['name']} (seed {b['seed']}) and {t['name']} (seed {t['seed']}) have different seeds")
    seeds = [t["seed"] for t in treat]
    if len(set(seeds)) != len(seeds):
        fail(f"a seed appears twice in the treatment runs: {seeds}")
    for arm, runs in (("baseline", base), ("treatment", treat)):
        modes = {(r["arch"], r["mode"]) for r in runs}
        if len(modes) > 1:
            say(f"NOTE: the {arm} arm mixes configurations {sorted(modes, key=str)}")

    # observers with training photos
    manifest = pd.read_csv(ROOT / "data" / "manifest_clean.csv", dtype=str, keep_default_na=False)
    sp = pd.read_csv(splits_path, dtype=str, keep_default_na=False)[["observation_id", "split"]]
    train_users = set(manifest.merge(sp, on="observation_id", validate="one_to_one").query("split == 'train'")["user_id"])

    n_photos = len(everything[0]["pred"])
    say(f"Comparison '{args.label}'. Splits file {splits_label}. Test photos {n_photos}, identical and in the same order in all runs.")
    say(f"Bootstrap: {N_BOOT} resamples of observers, seed {SEED}. Test split only; nothing here may guide a training decision.")

    result = {"label": args.label, "splits": splits_label, "test_photos": n_photos, "seed_bootstrap": SEED,
              "resamples": N_BOOT, "arms": {}, "pairs": [], "across_seeds": None}

    # 1 and 2 and 5, per arm
    for arm, runs in (("baseline", base), ("treatment", treat)):
        if not runs:
            continue
        rows = []
        for r in runs:
            su = seen_unseen(r, train_users)
            rows.append({"run": r["name"], "seed": r["seed"], "accuracy": r["accuracy"], "macro_f1": r["macro_f1"], **su})
        accs, f1s = [x["accuracy"] for x in rows], [x["macro_f1"] for x in rows]
        arm_res = {"runs": rows, "accuracy_mean": float(np.mean(accs)), "accuracy_sd": sd(accs),
                   "macro_f1_mean": float(np.mean(f1s)), "macro_f1_sd": sd(f1s),
                   "accuracy_seen_mean": mean_present([x["accuracy_seen"] for x in rows]),
                   "accuracy_unseen_mean": mean_present([x["accuracy_unseen"] for x in rows])}
        if arm_res["accuracy_seen_mean"] is None:
            arm_res["accuracy_seen_note"] = NO_SEEN
        result["arms"][arm] = arm_res
        say(f"\n== 1 and 2. {arm}: per seed, then mean and SD across {len(rows)} seed(s)")
        say(f"  {'run':<16} {'seed':>4} {'accuracy':>9} {'macro F1':>9}")
        for x in rows:
            say(f"  {x['run']:<16} {x['seed']:>4} {x['accuracy']:>9.4f} {x['macro_f1']:>9.4f}")
        say(f"  {'mean':<16} {'':>4} {arm_res['accuracy_mean']:>9.4f} {arm_res['macro_f1_mean']:>9.4f}")
        say(f"  {'SD (n-1)':<16} {'':>4} {fmt(arm_res['accuracy_sd']):>9} {fmt(arm_res['macro_f1_sd']):>9}")

    # 3 per pair
    if base:
        say("\n== 3. Per seed pair, treatment minus baseline")
        say(f"  {'seed':>4} {'baseline':<16} {'treatment':<16} {'acc diff':>9} {'F1 diff':>8} {'only T':>6} {'only B':>6} "
            f"{'McNemar p':>10}  95% interval (observers)")
        for b, t in zip(base, treat):
            cb, ct = b["pred"]["correct"].values.astype(int), t["pred"]["correct"].values.astype(int)
            only_t, only_b = int(((ct == 1) & (cb == 0)).sum()), int(((ct == 0) & (cb == 1)).sum())
            disc = only_t + only_b
            p = float(binomtest(only_t, disc, 0.5).pvalue) if disc else 1.0
            ci, n_obs = observer_bootstrap_diff(t["pred"]["user_id"].values, (ct - cb).astype(float))
            pair = {"seed": t["seed"], "baseline": b["name"], "treatment": t["name"],
                    "accuracy_baseline": b["accuracy"], "accuracy_treatment": t["accuracy"],
                    "macro_f1_baseline": b["macro_f1"], "macro_f1_treatment": t["macro_f1"],
                    "accuracy_difference": float(ct.mean() - cb.mean()),
                    "macro_f1_difference": t["macro_f1"] - b["macro_f1"],
                    "only_treatment_correct": only_t, "only_baseline_correct": only_b,
                    "both_correct": int(((ct == 1) & (cb == 1)).sum()), "both_wrong": int(((ct == 0) & (cb == 0)).sum()),
                    "mcnemar_exact_p_two_sided": p, "bootstrap_95ci_by_observer": ci, "observers": n_obs}
            result["pairs"].append(pair)
            say(f"  {t['seed']:>4} {b['name']:<16} {t['name']:<16} {pair['accuracy_difference']:>+9.4f} "
                f"{pair['macro_f1_difference']:>+8.4f} {only_t:>6} {only_b:>6} {p:>10.4g}  [{ci[0]:+.4f}, {ci[1]:+.4f}]")

        # 4 across seeds
        d = np.array([x["accuracy_difference"] for x in result["pairs"]])
        wins, losses = int((d > 0).sum()), int((d < 0).sum())
        ties = len(d) - wins - losses
        sign_p = float(binomtest(wins, wins + losses, 0.5).pvalue) if wins + losses else 1.0
        if len(d) > 1:
            tt = ttest_rel([x["accuracy_treatment"] for x in result["pairs"]],
                           [x["accuracy_baseline"] for x in result["pairs"]])
            t_stat, t_p = float(tt.statistic), float(tt.pvalue)
        else:
            t_stat = t_p = None
        across = {"seeds": len(d), "mean_accuracy_difference": float(d.mean()), "sd_accuracy_difference": sd(d),
                  "mean_macro_f1_difference": float(np.mean([x["macro_f1_difference"] for x in result["pairs"]])),
                  "seeds_treatment_wins": wins, "seeds_baseline_wins": losses, "seeds_tied": ties,
                  "sign_test_exact_p_two_sided": sign_p, "paired_t_statistic": t_stat, "paired_t_p_two_sided": t_p,
                  "note": f"n = {len(d)} seeds. With n seeds the smallest possible two-sided sign test p is "
                          f"{2 * 0.5 ** len(d):.4g}; the t-test assumes roughly normal differences, which cannot be "
                          "checked with so few seeds. The seeds share the same test photos and observers, so they are "
                          "not independent samples of the population."}
        result["across_seeds"] = across
        say(f"\n== 4. Across {len(d)} seed(s)")
        say(f"  mean accuracy difference {across['mean_accuracy_difference']:+.4f}, SD {fmt(across['sd_accuracy_difference'])}, "
            f"mean macro F1 difference {across['mean_macro_f1_difference']:+.4f}")
        say(f"  treatment wins in {wins} of {len(d)} seeds (baseline wins {losses}, ties {ties}); exact sign test p = {sign_p:.4g}")
        if t_p is None:
            say("  paired t-test: needs at least 2 seeds")
        else:
            say(f"  paired t-test on accuracy: t = {t_stat:.3f}, p = {t_p:.4g}")
        say(f"  Note: {across['note']}")

    # accuracy by observer, seen or not in training
    say("\n== 5. Accuracy by whether the observer also has training photos")
    for arm, runs in (("baseline", base), ("treatment", treat)):
        if not runs:
            continue
        say(f"  {arm}")
        say(f"    {'run':<16} {'seen acc':>9} {'photos':>7} {'observers':>10} | {'unseen acc':>10} {'photos':>7} {'observers':>10}")
        for x in result["arms"][arm]["runs"]:
            say(f"    {x['run']:<16} {fmt(x['accuracy_seen']):>9} {x['photos_seen']:>7} {x['observers_seen']:>10} | "
                f"{fmt(x['accuracy_unseen']):>10} {x['photos_unseen']:>7} {x['observers_unseen']:>10}")
        a = result["arms"][arm]
        if a["accuracy_seen_mean"] is None:
            say(f"    {'mean':<16} {'n/a':>9} {'':>7} {'':>10} | {fmt(a['accuracy_unseen_mean']):>10}")
            say(f"    {NO_SEEN}")
        else:
            say(f"    {'mean':<16} {a['accuracy_seen_mean']:>9.4f} {'':>7} {'':>10} | {a['accuracy_unseen_mean']:>10.4f}")
    say("  Seen means the observer has at least one photo in the train split (any species), as in audit_leakage.py check 6.")

    # write
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stem = OUT_DIR / f"seeds_{args.label}"
    stem.with_suffix(".json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    stem.with_suffix(".txt").write_text("\n".join(say.lines) + "\n", encoding="utf-8")
    def seen_cell(arm, x):
        return NO_SEEN if "accuracy_seen_note" in result["arms"][arm] else x["accuracy_seen"]

    rows = []
    if base:
        for pr, b, t in zip(result["pairs"], result["arms"]["baseline"]["runs"], result["arms"]["treatment"]["runs"]):
            rows.append({"seed": pr["seed"], "baseline_run": b["run"], "treatment_run": t["run"],
                         "acc_baseline": b["accuracy"], "acc_treatment": t["accuracy"],
                         "f1_baseline": b["macro_f1"], "f1_treatment": t["macro_f1"],
                         "acc_difference": pr["accuracy_difference"], "f1_difference": pr["macro_f1_difference"],
                         "only_treatment_correct": pr["only_treatment_correct"], "only_baseline_correct": pr["only_baseline_correct"],
                         "mcnemar_p": pr["mcnemar_exact_p_two_sided"],
                         "ci95_low": pr["bootstrap_95ci_by_observer"][0], "ci95_high": pr["bootstrap_95ci_by_observer"][1],
                         "acc_seen_baseline": seen_cell("baseline", b), "acc_unseen_baseline": b["accuracy_unseen"],
                         "acc_seen_treatment": seen_cell("treatment", t), "acc_unseen_treatment": t["accuracy_unseen"]})
    else:
        for t in result["arms"]["treatment"]["runs"]:
            rows.append({"seed": t["seed"], "treatment_run": t["run"], "acc_treatment": t["accuracy"],
                         "f1_treatment": t["macro_f1"], "acc_seen_treatment": seen_cell("treatment", t),
                         "acc_unseen_treatment": t["accuracy_unseen"]})
    df = pd.DataFrame(rows)
    num = df.select_dtypes("number").drop(columns=["seed"])
    extra = pd.DataFrame([{"seed": "mean", **num.mean().to_dict()},
                          {"seed": "sd", **(num.std(ddof=1).to_dict() if len(df) > 1 else {})}])
    pd.concat([df, extra], ignore_index=True).to_csv(stem.with_suffix(".csv"), index=False)
    print(f"\nSaved {stem}.json, .csv and .txt")


if __name__ == "__main__":
    main()
