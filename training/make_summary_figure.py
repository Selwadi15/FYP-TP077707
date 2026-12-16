"""Build summary.png from a fine-tuning evidence folder (default results/finetune_evidence; for 40 species use
--dir results/finetune_evidence_40 --batch results/eval_batch_stage2.csv). It reads comparison.csv, tsne_B.png and
tsne_D.png and writes summary.png in the same folder. Run finetune_evidence.py first.
"""

import argparse

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.image import imread

ROOT = Path(__file__).resolve().parents[1]
LABELS = {"B": "B  Pretrained backbone, new untrained output layer (before)",
          "C": "C  Backbone frozen, only the output layer trained",
          "D": "D  Fine-tuned model (after)"}


def without_title(path):
    """Load a t-SNE png and cut off the title strip above the plot frame (the new titles replace it)."""
    img = imread(path)
    dark = (img[..., :3].mean(axis=2) < 0.3).mean(axis=1)       # share of dark pixels per row
    frame_top = int(np.argmax(dark > 0.5))                      # first row of the plot frame line
    return img[max(frame_top - 6, 0):]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", default="results/finetune_evidence", help="evidence folder, relative to the project root")
    ap.add_argument("--batch", default="results/eval_batch.csv", help="the batch behind comparison.csv")
    args = ap.parse_args()
    D = ROOT / args.dir
    comp = pd.read_csv(D / "comparison.csv", index_col="metric")
    batch = pd.read_csv(ROOT / args.batch, dtype=str)                           # the batch behind comparison.csv
    n_photos, n_species = len(batch), batch["species"].nunique()
    per = batch.groupby("species").size().unique().tolist()
    per_text = f"{per[0]} per species" if len(per) == 1 else "unequal numbers per species"
    cells = [[LABELS[s], f"{comp.loc['top-1 accuracy', s]:.3f}", f"{comp.loc['macro F1', s]:.3f}"] for s in "BCD"]

    fig = plt.figure(figsize=(16, 8.6), facecolor="white")
    gs = fig.add_gridspec(2, 2, height_ratios=[1.0, 5.2], hspace=0.0, wspace=0.02,
                          left=0.02, right=0.98, top=0.97, bottom=0.03)

    ax_t = fig.add_subplot(gs[0, :])
    ax_t.axis("off")
    tbl = ax_t.table(cellText=cells, colLabels=["Stage", "Top-1 accuracy", "Macro F1"],
                     colWidths=[0.58, 0.16, 0.16], cellLoc="left", loc="center")
    tbl.auto_set_font_size(False)
    tbl.set_fontsize(14)
    tbl.scale(1, 1.9)
    for (r, c), cell in tbl.get_celld().items():
        cell.set_edgecolor("#999999")
        cell.set_linewidth(0.8)
        cell.set_facecolor("white")
        if r == 0:
            cell.set_text_props(fontweight="bold")
        if c == 0:
            cell.set_text_props(ha="left")
            cell._loc = "left"
        if c > 0:
            cell.set_text_props(ha="right")
            cell._loc = "right"
    ax_t.set_title(f"Same {n_photos} test photos ({per_text}, {n_species} species), same preprocessing; "
                   f"chance is {1 / n_species:.3g}", fontsize=13, pad=2)

    for col, (stage, title) in enumerate([("B", "Before fine-tuning"), ("D", "After fine-tuning")]):
        ax = fig.add_subplot(gs[1, col])
        ax.imshow(without_title(D / f"tsne_{stage}.png"))
        ax.axis("off")
        ax.set_title(title, fontsize=18, fontweight="bold", pad=6)

    fig.text(0.5, 0.005, f"t-SNE of the 2048-dimension features of the same {n_photos} photos. Each colour is one species.",
             ha="center", fontsize=12)
    fig.savefig(D / "summary.png", dpi=130, facecolor="white")
    print("saved", D / "summary.png")


if __name__ == "__main__":
    main()
