"""Fine-tuning evidence: one fixed batch of test photos (default results/eval_batch.csv, 200
photos) through every stage with the same evaluation transform. Run: python training/finetune_evidence.py
The 40 species version: --batch results/eval_batch_stage2.csv --splits data/splits_40.csv --head-run r50_head40_s42
--ft-run r50_ft40_s42 --out results/finetune_evidence_40. It stops if the output already has a comparison.csv (--force
overwrites), if a batch photo is not in the test split, or if a run used another splits file.
  A pretrained ResNet50 unchanged (top-5 ImageNet predictions, qualitative)
  B pretrained backbone with a new untrained output layer (seed 42), the numeric "before"
  C head-only run, D fine-tuned run
Output in --out: per-photo predictions per stage, comparison.csv (accuracy, macro F1, per-class recall), confusion
matrices, an exact McNemar test of C against D, 2048-d features and t-SNE plots of B and D. No training, float32.
"""

import argparse
import copy
import json
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import torch
from scipy.stats import binomtest
from sklearn.manifold import TSNE
from sklearn.metrics import confusion_matrix, f1_score, recall_score
from torch import nn
from torchvision import models

import common

SEED = 42
# 40 distinct colours for up to 40 species (tab20 alone has 20; the first 20 are the same colours as before)
PALETTE = list(plt.get_cmap("tab20").colors) + list(plt.get_cmap("tab20b").colors)


@torch.no_grad()
def run_model(model, loader, device):
    """Return (logits, features_2048). The 2048-d feature is the input of the output layer (global-pooled)."""
    feat_model = copy.deepcopy(model)
    feat_model.fc = nn.Identity()
    model.eval()
    feat_model.eval()
    logits, feats = [], []
    for x, _ in loader:
        x = x.to(device)
        f = feat_model(x)
        logits.append(model.fc(f).cpu())          # same numbers as model(x), reusing the features
        feats.append(f.cpu())
    return torch.cat(logits).numpy(), torch.cat(feats).numpy()


def softmax(z):
    z = z - z.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


def load_trained(run_name, classes, device):
    ck = torch.load(common.RUNS_DIR / run_name / "best.pt", map_location="cpu", weights_only=False)
    assert ck["arch"] == "resnet50" and ck["classes"] == classes, f"{run_name}: checkpoint does not match"
    model = common.build_model("resnet50", len(classes), pretrained=False)
    model.load_state_dict(ck["model"])
    print(f"  loaded {run_name}: best epoch {ck['epoch']}, val macro F1 {ck['val_macro_f1']:.4f}")
    return model.to(device)


def stage_csv(batch, classes, logits, path):
    probs = softmax(logits)
    pred = probs.argmax(1)
    out = batch[["observation_id", "species", "label", "local_path"]].rename(columns={"label": "true_label"}).copy()
    out["pred_label"] = pred
    out["pred_species"] = [classes[i] for i in pred]
    out["confidence"] = probs.max(1)
    out["correct"] = (pred == out["true_label"].astype(int).values).astype(int)
    for i, c in enumerate(classes):
        out[f"p_{c}"] = probs[:, i]
    out.to_csv(path, index=False)
    return pred


def tsne_plot(features, batch, classes, title, path):
    xy = TSNE(n_components=2, perplexity=30, init="pca", random_state=SEED).fit_transform(features)
    many = len(classes) > 20
    fig, ax = plt.subplots(figsize=(12.5, 8) if many else (10, 7.5))
    for i, c in enumerate(classes):
        m = (batch["species"] == c).values
        ax.scatter(xy[m, 0], xy[m, 1], s=28, color=PALETTE[i], label=c, edgecolors="none")
    ax.set_title(title)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.legend(loc="center left", bbox_to_anchor=(1.0, 0.5), fontsize=8, frameon=False, ncol=2 if many else 1)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--batch", default="results/eval_batch.csv", help="evaluation batch (default: the stage 1 batch)")
    ap.add_argument("--splits", default=common.DEFAULT_SPLITS, help="splits file the head-only and fine-tuned runs used")
    ap.add_argument("--head-run", default="r50_head_s42")
    ap.add_argument("--ft-run", default="r50_ft_s42")
    ap.add_argument("--out", default="results/finetune_evidence", help="output folder, relative to the project root")
    ap.add_argument("--force", action="store_true", help="overwrite an existing comparison.csv in --out")
    args = ap.parse_args()
    global OUT
    OUT = common.ROOT / args.out
    if (OUT / "comparison.csv").exists() and not args.force:
        sys.exit(f"{OUT / 'comparison.csv'} already exists. Use another --out, or --force to overwrite it.")
    splits_path = common.resolve_splits(args.splits)
    for run in (args.head_run, args.ft_run):
        common.check_run_splits(common.RUNS_DIR / run, splits_path)
    OUT.mkdir(parents=True, exist_ok=True)
    device = torch.device("cuda")
    classes = common.get_classes(splits_path)
    batch = common.load_eval_batch(args.batch, splits_path)

    # every batch photo must be a test photo of the splits file, so none was seen in training or validation
    where = batch[["observation_id"]].merge(pd.read_csv(splits_path, dtype=str)[["observation_id", "split"]],
                                            on="observation_id", how="left")["split"].fillna("not in splits file")
    counts = where.value_counts().to_dict()
    print(f"Split of the batch photos in {common.splits_label(splits_path)}: {counts}")
    if set(counts) != {"test"}:
        sys.exit("some batch photos are not in the test split of the splits file; nothing was run")
    print(f"Seed {SEED}. Evaluation batch: {len(batch)} photos, {batch['species'].nunique()} species, "
          f"{batch.groupby('species').size().unique().tolist()} per species.")
    loader = common.make_loader(batch, common.eval_transform(), 50, shuffle=False, num_workers=0)
    y_true = batch["label"].astype(int).values

    # Stage A: unchanged pretrained model, ImageNet top-5
    print("Stage A: pretrained ResNet50, ImageNet top-5")
    weights = models.ResNet50_Weights.IMAGENET1K_V1
    names = weights.meta["categories"]
    model_a = models.resnet50(weights=weights).to(device).eval()
    logits_a, _ = run_model(model_a, loader, device)
    probs_a = softmax(logits_a)
    top5 = np.argsort(-probs_a, axis=1)[:, :5]
    a = batch[["observation_id", "species", "local_path"]].copy()
    for k in range(5):
        a[f"top{k + 1}_class"] = [names[i] for i in top5[:, k]]
        a[f"top{k + 1}_prob"] = probs_a[np.arange(len(a)), top5[:, k]]
    a.to_csv(OUT / "stage_A_top5.csv", index=False)
    del model_a

    # Stage B: pretrained backbone, new untrained output layer
    print(f"Stage B: pretrained backbone + untrained {len(classes)}-class layer")
    common.set_seed(SEED)
    model_b = common.build_model("resnet50", len(classes), pretrained=True).to(device)
    logits_b, feats_b = run_model(model_b, loader, device)

    # Stages C and D: trained weights
    print("Stages C and D: trained weights")
    model_c = load_trained(args.head_run, classes, device)
    logits_c, _ = run_model(model_c, loader, device)
    model_d = load_trained(args.ft_run, classes, device)
    logits_d, feats_d = run_model(model_d, loader, device)

    # per-photo files, metrics
    stages = {"B": logits_b, "C": logits_c, "D": logits_d}
    labels_all = list(range(len(classes)))
    table, preds = {}, {}
    for s, logits in stages.items():
        pred = stage_csv(batch, classes, logits, OUT / f"stage_{s}.csv")
        preds[s] = pred
        col = {"top-1 accuracy": float((pred == y_true).mean()),
               "macro F1": float(f1_score(y_true, pred, average="macro", labels=labels_all, zero_division=0))}
        rec = recall_score(y_true, pred, average=None, labels=labels_all, zero_division=0)
        for c, r in zip(classes, rec):
            col[f"recall: {c}"] = float(r)
        table[s] = col
        cm = confusion_matrix(y_true, pred, labels=labels_all)
        pd.DataFrame(cm, index=[f"true {c}" for c in classes], columns=[f"pred {c}" for c in classes]) \
            .to_csv(OUT / f"confusion_{s}.csv")
    comp = pd.DataFrame(table)
    comp.index.name = "metric"
    comp.to_csv(OUT / "comparison.csv")

    # exact McNemar test, C (head only) against D (fine-tuned), on the same photos
    right_c, right_d = preds["C"] == y_true, preds["D"] == y_true
    only_d, only_c = int((right_d & ~right_c).sum()), int((right_c & ~right_d).sum())
    p_mc = float(binomtest(only_d, only_c + only_d, 0.5).pvalue) if only_c + only_d else 1.0
    mc = {"photos": int(len(y_true)), "accuracy_C": float(right_c.mean()), "accuracy_D": float(right_d.mean()),
          "both_correct": int((right_c & right_d).sum()), "only_D_correct": only_d, "only_C_correct": only_c,
          "both_wrong": int((~right_c & ~right_d).sum()), "mcnemar_exact_p_two_sided": p_mc,
          "head_run": args.head_run, "ft_run": args.ft_run}
    (OUT / "mcnemar_C_vs_D.json").write_text(json.dumps(mc, indent=1), encoding="utf-8")

    print(f"\nComparison on the same {len(batch)} photos (chance for {len(classes)} classes = {1 / len(classes):.3g})")
    with pd.option_context("display.float_format", "{:.3f}".format, "display.width", 120):
        print(comp.to_string())

    # features and t-SNE (B = before, D = after fine-tuning)
    np.save(OUT / "features_B.npy", feats_b)
    np.save(OUT / "features_D.npy", feats_d)
    print(f"\nMcNemar exact test, C against D: only D right {only_d}, only C right {only_c}, p = {p_mc:.4g}")
    print(f"\nFeatures: B {feats_b.shape}, D {feats_d.shape}")
    tsne_plot(feats_b, batch, classes, f"Stage B: pretrained backbone, before fine-tuning (t-SNE, {len(batch)} test photos)",
              OUT / "tsne_B.png")
    tsne_plot(feats_d, batch, classes, f"Stage D: after fine-tuning (t-SNE, same {len(batch)} test photos)", OUT / "tsne_D.png")
    print(f"Saved everything in {OUT}")


if __name__ == "__main__":
    main()
