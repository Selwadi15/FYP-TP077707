"""Bar chart of head-only against fine-tuned accuracy for each seed, from results/comparisons/seeds_standard40.csv.
Run: python training/plot_seeds_gain.py
Writes results/finetune_evidence_40/seeds_gain.png. Test split only (2,813 photos). It changes nothing else.
"""

import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CSV = ROOT / "results" / "comparisons" / "seeds_standard40.csv"
OUT = ROOT / "results" / "finetune_evidence_40" / "seeds_gain.png"

# light grey with hatching and dark blue, so the two bars also differ in black and white
HEAD_COLOUR = "#d0d0d0"
TUNED_COLOUR = "#2b4c7e"

df = pd.read_csv(CSV)
seeds = df[df["seed"].isin(["42", "43", "44"])]
if len(seeds) != 3:
    sys.exit(f"expected the rows for seeds 42, 43 and 44 in {CSV}")
mean = df[df["seed"] == "mean"].iloc[0]

head = seeds["acc_baseline"].astype(float).tolist()
tuned = seeds["acc_treatment"].astype(float).tolist()
gain = [g * 100 for g in seeds["acc_difference"].astype(float)]   # in points
mean_gain = float(mean["acc_difference"]) * 100

fig, ax = plt.subplots(figsize=(6, 4.2), facecolor="white")
w = 0.36
xs = range(len(seeds))
b1 = ax.bar([x - w / 2 for x in xs], head, w, color=HEAD_COLOUR, edgecolor="black", hatch="//", label="Head-only")
b2 = ax.bar([x + w / 2 for x in xs], tuned, w, color=TUNED_COLOUR, edgecolor="black", label="Fine-tuned")

# value on each bar, 3 decimals
for bars in (b1, b2):
    for bar in bars:
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.003, f"{bar.get_height():.3f}",
                ha="center", va="bottom", fontsize=10)

# gain in points above each group
top = max(tuned) + 0.03    # same height for all three
for x, g in zip(xs, gain):
    ax.text(x, top, f"+{g:.1f}", ha="center", va="bottom", fontsize=12, fontweight="bold")

ax.set_ylim(0.6, 0.92)
ax.set_ylabel("Top-1 accuracy", fontsize=11)
ax.set_xticks(list(xs))
ax.set_xticklabels([f"Seed {s}" for s in seeds["seed"]], fontsize=11)
ax.tick_params(axis="y", labelsize=10)
ax.set_title(f"Fine-tuning gain on the 40-species test split (mean +{mean_gain:.1f} points)", fontsize=11)
ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.09), ncol=2, fontsize=10, frameon=False)   # under the axis, bars fill the inside
ax.spines[["top", "right"]].set_visible(False)
fig.text(0.5, 0.01, "2,813 test photos, 3 seeds. The y axis starts at 0.6, so bar heights are not proportional.",
         ha="center", fontsize=8.5)
fig.tight_layout(rect=(0, 0.05, 1, 1))
OUT.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(OUT, dpi=150, facecolor="white")
plt.close(fig)
print("saved", OUT)
