"""Evaluate best.pt of one or two finished runs on the FULL test split, only after the model is final.
Run: python training/evaluate.py r50_ft_s42 [r50_head_s42]   (a second run adds a paired comparison)
Per run, in results/runs/<run>/: test_metrics.json (top-1, macro F1, ECE before and after temperature scaling, NLL,
temperature), test_per_class.csv, test_confusion_matrix.csv, test_predictions.csv and test_reliability.png.
The temperature is fitted on VALIDATION only, then applied to test. Two runs: results/comparisons/<A>_vs_<B>.json with
an exact McNemar test and a paired bootstrap 95% interval for the accuracy difference (seed 42, 10000 resamples,
resampling observers, with a photo-level interval next to it).
"""

import argparse
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import torch
from scipy.optimize import minimize_scalar
from scipy.special import log_softmax
from scipy.stats import binomtest
from sklearn.metrics import confusion_matrix, f1_score, precision_recall_fscore_support

import common

SEED = 42
N_BINS = 15
N_BOOT = 10000


@torch.no_grad()
def get_logits(model, loader, device):
    model.eval()
    out = []
    for x, _ in loader:
        out.append(model(x.to(device)).float().cpu())       # float32: no autocast here
    return torch.cat(out).numpy()


def ece_bins(conf, correct, n_bins=N_BINS):
    """Equal-width bins on the confidence. Returns ECE and per-bin (count, accuracy, mean confidence)."""
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    idx = np.clip(np.digitize(conf, edges[1:-1]), 0, n_bins - 1)
    ece, rows = 0.0, []
    for b in range(n_bins):
        m = idx == b
        n = int(m.sum())
        if n:
            acc, mc = float(correct[m].mean()), float(conf[m].mean())
            ece += abs(acc - mc) * n / len(conf)
            rows.append((n, acc, mc))
        else:
            rows.append((0, np.nan, np.nan))
    return float(ece), rows


def nll(logits, y, T=1.0):
    return float(-log_softmax(logits / T, axis=1)[np.arange(len(y)), y].mean())


def fit_temperature(val_logits, val_y):
    """Temperature that minimises the validation NLL (searched over log T in [-3, 3])."""
    res = minimize_scalar(lambda lt: nll(val_logits, val_y, float(np.exp(lt))),
                          bounds=(-3.0, 3.0), method="bounded", options={"xatol": 1e-8})
    return float(np.exp(res.x))


def reliability_plot(path, conf_a, correct_a, ece_a, conf_b, correct_b, ece_b, T):
    fig, axes = plt.subplots(2, 2, figsize=(10, 7), gridspec_kw={"height_ratios": [4, 1]}, sharex=True)
    for col, (conf, correct, ece, title) in enumerate([
            (conf_a, correct_a, ece_a, "Before temperature scaling"),
            (conf_b, correct_b, ece_b, f"After temperature scaling (T = {T:.3f}, fitted on validation)")]):
        _, rows = ece_bins(conf, correct)
        centres = (np.arange(N_BINS) + 0.5) / N_BINS
        acc = np.array([r[1] for r in rows])
        ax = axes[0, col]
        ax.bar(centres, np.nan_to_num(acc), width=1 / N_BINS, color="#4c78a8", edgecolor="white", label="accuracy")
        ax.plot([0, 1], [0, 1], "k--", lw=1, label="perfect calibration")
        ax.set_ylim(0, 1)
        ax.set_xlim(0, 1)
        ax.set_title(f"{title}\nECE = {ece:.4f} (test, {N_BINS} bins)", fontsize=10)
        ax.set_ylabel("accuracy in bin")
        ax.legend(loc="upper left", fontsize=8)
        axes[1, col].bar(centres, [r[0] for r in rows], width=1 / N_BINS, color="grey", edgecolor="white")
        axes[1, col].set_ylabel("photos")
        axes[1, col].set_xlabel("confidence")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def evaluate_run(run, classes, df, loader, device, splits_name):
    run_dir = common.RUNS_DIR / run
    ck = torch.load(run_dir / "best.pt", map_location="cpu", weights_only=False)
    assert ck["classes"] == classes, "class list in best.pt differs from the classes of the splits file"
    model = common.build_model(ck["arch"], len(classes), pretrained=False)
    model.load_state_dict(ck["model"])
    model = model.to(device)
    print(f"\n=== {run}: {ck['arch']}, best epoch {ck['epoch']}, val macro F1 {ck['val_macro_f1']:.4f}")

    logits = get_logits(model, loader, device)
    is_val, is_test = (df["split"] == "val").values, (df["split"] == "test").values
    y = df["label"].astype(int).values
    val_logits, val_y = logits[is_val], y[is_val]
    test_logits, test_y = logits[is_test], y[is_test]
    test_df = df[is_test].reset_index(drop=True)

    T = fit_temperature(val_logits, val_y)
    labels = list(range(len(classes)))

    p_raw = np.exp(log_softmax(test_logits, axis=1))
    p_cal = np.exp(log_softmax(test_logits / T, axis=1))
    pred = p_raw.argmax(1)
    assert (pred == p_cal.argmax(1)).all()                  # a single temperature never changes the prediction
    correct = (pred == test_y).astype(float)
    conf_raw, conf_cal = p_raw.max(1), p_cal.max(1)
    ece_raw, _ = ece_bins(conf_raw, correct)
    ece_cal, _ = ece_bins(conf_cal, correct)
    val_correct = (val_logits.argmax(1) == val_y).astype(float)
    val_ece_raw, _ = ece_bins(np.exp(log_softmax(val_logits, axis=1)).max(1), val_correct)
    val_ece_cal, _ = ece_bins(np.exp(log_softmax(val_logits / T, axis=1)).max(1), val_correct)

    prec, rec, f1, support = precision_recall_fscore_support(test_y, pred, labels=labels, zero_division=0)
    metrics = {
        "run": run, "splits": splits_name, "arch": ck["arch"], "best_epoch": ck["epoch"],
        "seed_bootstrap_and_scaling": SEED,
        "test_photos": int(len(test_y)), "val_photos": int(len(val_y)),
        "top1_accuracy": float(correct.mean()),
        "macro_f1": float(f1_score(test_y, pred, average="macro", labels=labels, zero_division=0)),
        "temperature": T,
        "ece_15_bins_test_before": ece_raw, "ece_15_bins_test_after": ece_cal,
        "ece_15_bins_val_before": val_ece_raw, "ece_15_bins_val_after": val_ece_cal,
        "nll_test_before": nll(test_logits, test_y), "nll_test_after": nll(test_logits, test_y, T),
        "nll_val_before": nll(val_logits, val_y), "nll_val_after": nll(val_logits, val_y, T),
    }
    (run_dir / "test_metrics.json").write_text(json.dumps(metrics, indent=1), encoding="utf-8")

    pd.DataFrame({"species": classes, "precision": prec, "recall": rec, "f1": f1, "support": support}) \
        .to_csv(run_dir / "test_per_class.csv", index=False)
    cm = confusion_matrix(test_y, pred, labels=labels)
    pd.DataFrame(cm, index=[f"true {c}" for c in classes], columns=[f"pred {c}" for c in classes]) \
        .to_csv(run_dir / "test_confusion_matrix.csv")

    out = test_df[["observation_id", "user_id", "species", "local_path"]].copy()
    out["true_label"], out["pred_label"] = test_y, pred
    out["pred_species"] = [classes[i] for i in pred]
    out["confidence_raw"], out["confidence_calibrated"] = conf_raw, conf_cal
    out["correct"] = correct.astype(int)
    for i, c in enumerate(classes):
        out[f"p_{c}"] = p_raw[:, i]
    out.to_csv(run_dir / "test_predictions.csv", index=False)
    reliability_plot(run_dir / "test_reliability.png", conf_raw, correct, ece_raw, conf_cal, correct, ece_cal, T)

    print(f"  test photos {len(test_y)}: top-1 {metrics['top1_accuracy']:.4f}, macro F1 {metrics['macro_f1']:.4f}")
    print(f"  temperature T = {T:.3f} (fitted on {len(val_y)} validation photos)")
    print(f"  ECE (15 bins) on test: before {ece_raw:.4f}, after {ece_cal:.4f}   "
          f"NLL on test: before {metrics['nll_test_before']:.4f}, after {metrics['nll_test_after']:.4f}")
    print(f"  lowest recall: " + ", ".join(f"{classes[i]} {rec[i]:.2f}" for i in np.argsort(rec)[:3]))
    print(f"  saved in {run_dir}")
    return out


def paired_comparison(a_name, b_name, a, b):
    """a, b: per-photo prediction frames from evaluate_run. Compares accuracy(a) - accuracy(b)."""
    m = a[["observation_id", "user_id", "correct"]].merge(
        b[["observation_id", "correct"]], on="observation_id", suffixes=("_a", "_b"), validate="one_to_one")
    assert len(m) == len(a) == len(b), "the two runs were not evaluated on the same photos"
    ca, cb = m["correct_a"].values, m["correct_b"].values
    n = len(m)
    only_a, only_b = int(((ca == 1) & (cb == 0)).sum()), int(((ca == 0) & (cb == 1)).sum())
    both, neither = int(((ca == 1) & (cb == 1)).sum()), int(((ca == 0) & (cb == 0)).sum())
    disc = only_a + only_b
    p = float(binomtest(only_a, disc, 0.5).pvalue) if disc else 1.0     # exact McNemar test

    d = ca - cb
    rng = np.random.default_rng(SEED)
    photo_idx = rng.integers(0, n, size=(N_BOOT, n))
    photo_diff = d[photo_idx].mean(axis=1)
    users, inv = np.unique(m["user_id"].values, return_inverse=True)
    sum_d = np.bincount(inv, weights=d, minlength=len(users))
    cnt = np.bincount(inv, minlength=len(users)).astype(float)
    uidx = rng.integers(0, len(users), size=(N_BOOT, len(users)))
    user_diff = sum_d[uidx].sum(axis=1) / cnt[uidx].sum(axis=1)

    res = {
        "a": a_name, "b": b_name, "photos": n, "observers": int(len(users)),
        "accuracy_a": float(ca.mean()), "accuracy_b": float(cb.mean()), "difference_a_minus_b": float(d.mean()),
        "contingency": {"both_correct": both, "only_a_correct": only_a, "only_b_correct": only_b,
                        "both_wrong": neither},
        "mcnemar_exact_p_two_sided": p,
        "bootstrap_95ci_by_observer": [float(np.percentile(user_diff, 2.5)), float(np.percentile(user_diff, 97.5))],
        "bootstrap_95ci_by_photo": [float(np.percentile(photo_diff, 2.5)), float(np.percentile(photo_diff, 97.5))],
        "bootstrap": {"resamples": N_BOOT, "seed": SEED, "paired": True},
    }
    out_dir = common.ROOT / "results" / "comparisons"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{a_name}_vs_{b_name}.json"
    path.write_text(json.dumps(res, indent=1), encoding="utf-8")

    lo, hi = res["bootstrap_95ci_by_observer"]
    plo, phi = res["bootstrap_95ci_by_photo"]
    print(f"\n=== Paired comparison: {a_name} (A) against {b_name} (B), {n} test photos, {len(users)} observers")
    print(f"  accuracy A {ca.mean():.4f}, B {cb.mean():.4f}, difference A - B {d.mean():+.4f}")
    print(f"  both right {both}, only A right {only_a}, only B right {only_b}, both wrong {neither}")
    print(f"  McNemar exact test p = {p:.4g}")
    print(f"  bootstrap 95% interval of A - B: by observer [{lo:+.4f}, {hi:+.4f}]; by photo [{plo:+.4f}, {phi:+.4f}]")
    print(f"  saved {path}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="+", help="one run name, or two for a paired comparison (first = A)")
    ap.add_argument("--splits", default=None,
                    help="splits file, relative to the project root. Default: the one named in the run's config.json")
    args = ap.parse_args()
    if len(args.runs) > 2:
        ap.error("give one or two run names")

    splits_path = common.splits_for_runs(args.runs, args.splits)
    splits_name = common.splits_label(splits_path)
    for r in args.runs:
        common.check_run_splits(common.RUNS_DIR / r, splits_path)

    device = torch.device("cuda")
    common.set_seed(SEED)
    classes = common.get_classes(splits_path)
    df = common.load_frame(splits=("val", "test"), splits_path=splits_path)   # the only script that loads the full test split
    print(f"Splits file: {splits_name}")
    print(f"Seed {SEED}. Validation {int((df['split'] == 'val').sum())} photos (used only to fit the "
          f"temperature), test {int((df['split'] == 'test').sum())} photos.")
    loader = common.make_loader(df, common.eval_transform(), 64, shuffle=False, num_workers=4)

    preds = [evaluate_run(r, classes, df, loader, device, splits_name) for r in args.runs]
    if len(args.runs) == 2:
        paired_comparison(args.runs[0], args.runs[1], preds[0], preds[1])


if __name__ == "__main__":
    main()
