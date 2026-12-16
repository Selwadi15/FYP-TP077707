"""Per-species bias report for r50_ft_s42, r50_ft30_s43 and r50_ft30_s44. Read-only, reads test_predictions.csv.
Run: python training/class_bias.py. Output in results/audit/ (class_bias_*): per-species precision, recall and F1 (mean and
SD over the 3 runs), predicted against true counts, Spearman correlation of training photos with recall, top confusions,
a summary and a recall plot. The SD uses only 3 runs, so it is a rough guide.
"""

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.stats import spearmanr
from sklearn.metrics import confusion_matrix, f1_score, precision_recall_fscore_support

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results" / "audit"
RUNS = ["r50_ft_s42", "r50_ft30_s43", "r50_ft30_s44"]

lines = []


def say(text=""):
    print(text, flush=True)
    lines.append(str(text))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    classes = json.loads((ROOT / "results" / "classes.json").read_text(encoding="utf-8"))
    idx = {c: i for i, c in enumerate(classes)}
    K = len(classes)
    labels = list(range(K))

    # training photos per species
    manifest = pd.read_csv(ROOT / "data" / "manifest_clean.csv", dtype=str, keep_default_na=False)
    splits = pd.read_csv(ROOT / "data" / "splits.csv", dtype=str, keep_default_na=False)
    train_counts = (manifest.merge(splits[["observation_id", "split"]], on="observation_id")
                    .query("split == 'train'").groupby("species").size().reindex(classes).values)

    preds = {}
    for run in RUNS:
        p = pd.read_csv(ROOT / "results" / "runs" / run / "test_predictions.csv", dtype={"observation_id": str},
                        keep_default_na=False)
        preds[run] = p.set_index("observation_id")
    ids = set(preds[RUNS[0]].index)
    for run in RUNS[1:]:
        assert set(preds[run].index) == ids, "the runs were not evaluated on the same test photos"
    order = sorted(ids, key=int)
    y_true = np.array([idx[s] for s in preds[RUNS[0]].loc[order, "species"]])
    test_counts = np.bincount(y_true, minlength=K)
    say(f"Runs: {', '.join(RUNS)}. Test photos {len(order)}, species {K}. SD = sample SD over {len(RUNS)} runs.")

    y_pred, prec, rec, f1, pred_counts, cms = {}, {}, {}, {}, {}, {}
    for run in RUNS:
        y_pred[run] = np.array([idx[s] for s in preds[run].loc[order, "pred_species"]])
        prec[run], rec[run], f1[run], _ = precision_recall_fscore_support(
            y_true, y_pred[run], labels=labels, zero_division=0)
        pred_counts[run] = np.bincount(y_pred[run], minlength=K)
        cms[run] = confusion_matrix(y_true, y_pred[run], labels=labels)

    def mean_sd(d):
        a = np.vstack([d[r] for r in RUNS])
        return a.mean(axis=0), a.std(axis=0, ddof=1)

    # (1) per-species precision, recall, F1
    say("\n== 1. Per-species precision, recall, F1 (mean +/- SD over the runs), sorted by mean recall")
    pm, ps = mean_sd(prec)
    rm, rs = mean_sd(rec)
    fm, fs = mean_sd(f1)
    t1 = pd.DataFrame({"species": classes, "train_photos": train_counts, "test_photos": test_counts,
                       "precision_mean": pm, "precision_sd": ps, "recall_mean": rm, "recall_sd": rs,
                       "f1_mean": fm, "f1_sd": fs})
    for run in RUNS:
        t1[f"recall_{run}"] = rec[run]
    t1.to_csv(OUT / "class_bias_per_species.csv", index=False)
    say(f"  {'species':<28} {'train':>5} {'test':>4}  {'precision':>13} {'recall':>13} {'F1':>13}")
    for _, r in t1.sort_values("recall_mean").iterrows():
        say(f"  {r['species']:<28} {int(r['train_photos']):>5} {int(r['test_photos']):>4}  "
            f"{r['precision_mean']:.3f} +/- {r['precision_sd']:.3f} {r['recall_mean']:.3f} +/- {r['recall_sd']:.3f} "
            f"{r['f1_mean']:.3f} +/- {r['f1_sd']:.3f}")

    # (2) predictions against true counts
    say("\n== 2. Predictions per species against the true count in the test split")
    cm_, cs_ = mean_sd(pred_counts)
    t2 = pd.DataFrame({"species": classes, "true_count": test_counts, "predicted_mean": cm_, "predicted_sd": cs_,
                       "difference": cm_ - test_counts, "ratio_predicted_to_true": cm_ / test_counts})
    for run in RUNS:
        t2[f"predicted_{run}"] = pred_counts[run]
    t2.to_csv(OUT / "class_bias_prediction_counts.csv", index=False)
    say(f"  {'species':<28} {'true':>5} {'predicted':>10} {'diff':>7} {'ratio':>6}")
    for _, r in t2.sort_values("ratio_predicted_to_true", ascending=False).iterrows():
        say(f"  {r['species']:<28} {int(r['true_count']):>5} {r['predicted_mean']:>10.1f} {r['difference']:>+7.1f} "
            f"{r['ratio_predicted_to_true']:>6.2f}")
    over, under = t2.loc[t2["ratio_predicted_to_true"].idxmax()], t2.loc[t2["ratio_predicted_to_true"].idxmin()]
    say(f"  most over-predicted: {over['species']} (ratio {over['ratio_predicted_to_true']:.2f}); "
        f"most under-predicted: {under['species']} (ratio {under['ratio_predicted_to_true']:.2f})")

    # (3) Spearman: training photos against recall
    say("\n== 3. Spearman correlation between training photos per species and recall")
    rows = []
    for name, r in [*[(run, rec[run]) for run in RUNS], ("mean_recall", rm)]:
        rho, p = spearmanr(train_counts, r)
        rows.append({"run": name, "spearman_rho": float(rho), "p_value": float(p), "species": K})
        say(f"  {name:<14} rho {rho:+.3f}   p {p:.3f}   (n = {K} species)")
    pd.DataFrame(rows).to_csv(OUT / "class_bias_spearman.csv", index=False)
    say(f"  training photos per species range from {train_counts.min()} to {train_counts.max()}; "
        f"{int((train_counts >= train_counts.max() - 2).sum())} species sit at the cap, so many values are tied.")

    # (4) most frequent confusion pairs
    say("\n== 4. Ten most frequent confusions (true -> predicted), mean count over the runs")
    mean_cm = np.mean([cms[r] for r in RUNS], axis=0)
    np.fill_diagonal(mean_cm, 0)
    flat = np.argsort(-mean_cm, axis=None)[:10]
    rows = []
    for f in flat:
        i, j = divmod(int(f), K)
        row = {"true_species": classes[i], "predicted_species": classes[j], "mean_count": float(mean_cm[i, j]),
               "share_of_true_class_%": float(100 * mean_cm[i, j] / test_counts[i])}
        for run in RUNS:
            row[f"count_{run}"] = int(cms[run][i, j])
        rows.append(row)
    t4 = pd.DataFrame(rows)
    t4.to_csv(OUT / "class_bias_top_confusions.csv", index=False)
    for _, r in t4.iterrows():
        say(f"  {r['true_species']:<26} -> {r['predicted_species']:<26} mean {r['mean_count']:5.1f} "
            f"({r['share_of_true_class_%']:.1f}% of its test photos)   per run "
            + ", ".join(str(int(r[f'count_{run}'])) for run in RUNS))

    # (5) gap and macro F1 against accuracy
    say("\n== 5. Best against worst species recall, and macro F1 against accuracy")
    rows = []
    for name, r, acc, mf in [*[(run, rec[run], float((y_pred[run] == y_true).mean()),
                                float(f1_score(y_true, y_pred[run], average="macro", labels=labels, zero_division=0)))
                               for run in RUNS],
                             ("mean_of_runs", rm, float(np.mean([(y_pred[r] == y_true).mean() for r in RUNS])),
                              float(np.mean([f1_score(y_true, y_pred[r], average="macro", labels=labels,
                                                      zero_division=0) for r in RUNS])))]:
        b, w = int(np.argmax(r)), int(np.argmin(r))
        rows.append({"run": name, "best_species": classes[b], "best_recall": float(r[b]), "worst_species": classes[w],
                     "worst_recall": float(r[w]), "recall_gap": float(r[b] - r[w]), "accuracy": acc, "macro_f1": mf,
                     "accuracy_minus_macro_f1": acc - mf})
        say(f"  {name:<14} best {classes[b]} {r[b]:.3f} | worst {classes[w]} {r[w]:.3f} | gap {r[b] - r[w]:.3f} | "
            f"accuracy {acc:.4f}, macro F1 {mf:.4f}, difference {acc - mf:+.4f}")
    pd.DataFrame(rows).to_csv(OUT / "class_bias_summary.csv", index=False)
    say("  The test split has unequal species counts (see test column above), so accuracy and macro F1 can differ "
        "for that reason alone.")

    # figure
    t = t1.sort_values("recall_mean")
    fig, ax = plt.subplots(figsize=(9, 7.5), facecolor="white")
    y = np.arange(len(t))
    ax.barh(y, t["recall_mean"], xerr=t["recall_sd"], color="#9ecae1", edgecolor="#4c78a8",
            error_kw={"ecolor": "black", "capsize": 3, "lw": 1})
    for run, marker in zip(RUNS, ["o", "s", "^"]):
        ax.scatter(t[f"recall_{run}"], y, s=22, marker=marker, color="black", zorder=3, label=run)
    ax.set_yticks(y)
    ax.set_yticklabels([f"{s}  ({int(n)} train)" for s, n in zip(t["species"], t["train_photos"])], fontsize=9)
    ax.set_xlim(0, 1.05)
    ax.set_xlabel("recall on the test split (bar = mean of 3 runs, error bar = SD, dots = each run)")
    ax.set_title("Per-species recall")
    ax.axvline(0.8, color="red", ls="--", lw=1)
    ax.text(0.805, -0.9, "0.80", color="red", fontsize=8)
    ax.legend(loc="lower right", fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / "class_bias_recall.png", dpi=150, facecolor="white")
    plt.close(fig)

    (OUT / "class_bias_report.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    say(f"\nSaved tables, class_bias_recall.png and class_bias_report.txt in {OUT}")


if __name__ == "__main__":
    main()
