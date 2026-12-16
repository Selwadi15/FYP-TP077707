"""How a finished model copes with poor photo conditions. Test split only, for the final report.
Run: python training/field_conditions.py [--limit 200] [--run <run>] [--splits data/splits_40.csv]

Each test photo is degraded as a PIL image, then goes through the normal evaluation transform. Nothing is retrained or
tuned: the temperature and threshold are the fixed ones in results/runs/<run>/threshold.json, and these results must
not be used to change them. Conditions (3 levels each, 2 for low_resolution): blur, low_light (darker plus noise),
occlusion (black rectangle), compression (JPEG quality), low_resolution. Each degradation is seeded from 42, the
observation ID, the condition and the level, so a rerun gives the same pixels.
Reports top-1, macro F1, ECE, the share confirmed and the accuracy among confirmed. Output in results/field/
(--limit adds a _limitN suffix so a quick check never replaces the full result).
"""

import argparse
import hashlib
import io
import json
import math
import random
import sys
import time
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import torch
from PIL import Image, ImageDraw, ImageFilter
from scipy.special import log_softmax
from sklearn.metrics import f1_score
from torch.utils.data import DataLoader, Dataset

import common
import evaluate

SEED = 42
N_BINS = 15
OUT_DIR = common.ROOT / "results" / "field"

# condition -> list of (level label, parameter). Level numbers are 1, 2, 3 in this order; 0 is the clean photo.
CONDITIONS = {
    "blur": [("sigma 1", 1.0), ("sigma 2", 2.0), ("sigma 4", 4.0)],
    "low_light": [("x0.5, noise 0.02", (0.5, 0.02)), ("x0.3, noise 0.03", (0.3, 0.03)), ("x0.15, noise 0.04", (0.15, 0.04))],
    "occlusion": [("10% of area", 0.10), ("25% of area", 0.25), ("40% of area", 0.40)],
    "compression": [("JPEG q50", 50), ("JPEG q20", 20), ("JPEG q10", 10)],
    "low_resolution": [("short side 128 px", 128), ("short side 64 px", 64)],
}


# degradations (PIL image in, PIL RGB image out)

def photo_seed(observation_id, condition, level):
    key = f"{SEED}|{observation_id}|{condition}|{level}".encode("utf-8")
    return int.from_bytes(hashlib.sha256(key).digest()[:8], "big")


def degrade_blur(img, sigma, rng):
    return img.filter(ImageFilter.GaussianBlur(radius=sigma))        # Pillow's radius is the standard deviation


def degrade_low_light(img, params, rng):
    factor, noise = params
    a = np.asarray(img, dtype=np.float32) / 255.0 * factor
    a = a + rng.normal(0.0, noise, a.shape).astype(np.float32)       # sensor noise, independent per pixel and channel
    return Image.fromarray(np.clip(np.rint(a * 255.0), 0, 255).astype(np.uint8))


def degrade_occlusion(img, fraction, rng):
    w_img, h_img = img.size
    aspect = float(np.exp(rng.uniform(np.log(0.5), np.log(2.0))))    # width / height of the rectangle
    w = math.sqrt(fraction * w_img * h_img * aspect)
    h = fraction * w_img * h_img / w
    if w > w_img:                                                    # keep the area when the photo is narrow or flat
        w, h = w_img, fraction * h_img
    if h > h_img:
        w, h = fraction * w_img, h_img
    w, h = max(1, round(w)), max(1, round(h))
    x = int(rng.integers(0, w_img - w + 1))
    y = int(rng.integers(0, h_img - h + 1))
    out = img.copy()
    out.paste((0, 0, 0), (x, y, x + w, y + h))
    return out


def degrade_compression(img, quality, rng):
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=int(quality))
    buf.seek(0)
    return Image.open(buf).convert("RGB")


def degrade_low_resolution(img, short_side, rng):
    w, h = img.size
    s = min(w, h)
    if s <= short_side:
        return img
    k = short_side / s
    small = img.resize((max(1, round(w * k)), max(1, round(h * k))), Image.Resampling.BICUBIC)
    return small.resize((w, h), Image.Resampling.BICUBIC)


DEGRADE = {"blur": degrade_blur, "low_light": degrade_low_light, "occlusion": degrade_occlusion,
           "compression": degrade_compression, "low_resolution": degrade_low_resolution}


def degrade(img, condition, level, param, observation_id):
    """img: RGB PIL image. condition 'clean' returns it unchanged."""
    if condition == "clean":
        return img
    rng = np.random.default_rng(photo_seed(observation_id, condition, level))
    return DEGRADE[condition](img, param, rng)


# data and metrics

class DegradedDataset(Dataset):
    """Like common.PhotoDataset, with a degradation between loading and the evaluation transform."""

    def __init__(self, df, condition, level, param, transform):
        self.paths = [common.ROOT / p for p in df["local_path"]]
        self.ids = df["observation_id"].tolist()
        self.labels = df["label"].astype(int).tolist()
        self.condition, self.level, self.param, self.transform = condition, level, param, transform

    def __len__(self):
        return len(self.paths)

    def __getitem__(self, i):
        with Image.open(self.paths[i]) as im:
            img = im.convert("RGB")
        img = degrade(img, self.condition, self.level, self.param, self.ids[i])
        return self.transform(img), self.labels[i]


def run_condition(model, df, condition, level, param, device, batch_size, workers):
    ds = DegradedDataset(df, condition, level, param, common.eval_transform())
    loader = DataLoader(ds, batch_size=batch_size, shuffle=False, num_workers=workers,
                        pin_memory=torch.cuda.is_available())
    return evaluate.get_logits(model, loader, device).astype(np.float64)


def summarise(logits, y, T, threshold, num_classes):
    p = np.exp(log_softmax(logits / T, axis=1))
    conf, pred = p.max(axis=1), p.argmax(axis=1)
    correct = (pred == y).astype(float)
    confirmed = conf >= threshold
    n_conf = int(confirmed.sum())
    ece, _ = evaluate.ece_bins(conf, correct, N_BINS)
    return {
        "n_photos": int(len(y)),
        "accuracy": float(correct.mean()),
        "macro_f1": float(f1_score(y, pred, average="macro", labels=list(range(num_classes)), zero_division=0)),
        "ece": ece,
        "mean_confidence": float(conf.mean()),
        "confirmed_share": n_conf / len(y),
        "n_confirmed": n_conf,
        "accuracy_confirmed": float(correct[confirmed].mean()) if n_conf else float("nan"),
    }


# figures

def accuracy_plot(table, path, run, n):
    names = list(CONDITIONS)
    clean = table[table["condition"] == "clean"].iloc[0]
    fig, axes = plt.subplots(2, 3, figsize=(15, 8), facecolor="white")
    axes = axes.ravel()
    for ax, name in zip(axes, names):
        sub = table[table["condition"] == name].sort_values("level")
        x = [0] + sub["level"].tolist()
        for col, label, color, style in (("accuracy", "top-1 accuracy, all photos", "#4c78a8", "-"),
                                         ("accuracy_confirmed", "accuracy among confirmed", "#54a24b", "-"),
                                         ("confirmed_share", "share confirmed", "#f58518", "--")):
            ax.plot(x, [clean[col]] + sub[col].tolist(), style, marker="o", color=color, label=label)
        ax.set_xticks(x)
        ax.set_xticklabels(["clean"] + sub["level_label"].tolist(), rotation=20, ha="right", fontsize=8)
        ax.set_ylim(0, 1.02)
        ax.set_title(name.replace("_", " "))
        ax.grid(alpha=0.3)
    axes[0].set_ylabel("fraction")
    axes[3].set_ylabel("fraction")
    ax = axes[5]
    for name in names:
        sub = table[table["condition"] == name].sort_values("level")
        ax.plot([0] + sub["level"].tolist(), [clean["accuracy"]] + sub["accuracy"].tolist(), marker="o", label=name.replace("_", " "))
    ax.set_xticks([0, 1, 2, 3])
    ax.set_xticklabels(["clean", "level 1", "level 2", "level 3"])
    ax.set_ylim(0, 1.02)
    ax.set_title("Top-1 accuracy, all conditions")
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8)
    h, lab = axes[0].get_legend_handles_labels()
    fig.legend(h, lab, loc="lower center", ncol=3, fontsize=9)
    fig.suptitle(f"{run}: test split ({n} photos), fixed temperature and threshold", fontsize=12)
    fig.tight_layout(rect=(0, 0.05, 1, 0.96))
    fig.savefig(path, dpi=150, facecolor="white")
    plt.close(fig)


def contact_sheet(example, rows, path, run):
    """rows: list of (title, PIL image, answer text). One tile per setting, 5 columns."""
    thumb, label_h, cols = 300, 52, 5
    n_rows = -(-len(rows) // cols)
    sheet = Image.new("RGB", (cols * thumb, n_rows * (thumb + label_h)), "white")
    draw = ImageDraw.Draw(sheet)
    for i, (title, img, answer) in enumerate(rows):
        x, y = (i % cols) * thumb, (i // cols) * (thumb + label_h)
        t = img.copy()
        t.thumbnail((thumb - 6, thumb - 6))
        sheet.paste(t, (x + (thumb - t.width) // 2, y + (thumb - t.height) // 2))
        draw.text((x + 6, y + thumb + 2), title, fill="black")
        draw.text((x + 6, y + thumb + 18), answer[0], fill="black")
        draw.text((x + 6, y + thumb + 34), answer[1], fill="#555555")
    sheet.save(path, quality=92)


# main

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", default="r50_ft_s42")
    ap.add_argument("--splits", default=None,
                    help="splits file, relative to the project root. Default: the one named in the run's config.json")
    ap.add_argument("--limit", type=int, default=None,
                    help="use only N test photos (random, seed 42) for a quick check; macro F1 is not comparable "
                         "with the full run because some species may be missing")
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--workers", type=int, default=4)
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

    device = torch.device("cuda")
    common.set_seed(SEED)
    classes = common.get_classes(splits_path)
    df = common.load_frame(splits=("test",), splits_path=splits_path)
    df = df.sort_values("observation_id", key=lambda s: s.astype(int)).reset_index(drop=True)
    if args.limit:
        keep = sorted(random.Random(SEED).sample(range(len(df)), min(args.limit, len(df))))
        df = df.iloc[keep].reset_index(drop=True)
    suffix = f"_limit{args.limit}" if args.limit else ""
    y = df["label"].astype(int).values
    print(f"Seed {SEED}. Run {args.run}, splits {common.splits_label(splits_path)}. Test photos {len(df)}"
          f"{' (limited)' if args.limit else ''}.")
    print(f"Fixed from threshold.json: temperature {T:.6f}, threshold {threshold:.6f}.")

    ck = torch.load(run_dir / "best.pt", map_location="cpu", weights_only=False)
    assert ck["classes"] == classes, "class list in best.pt differs from the classes of the splits file"
    model = common.build_model(ck["arch"], len(classes), pretrained=False)
    model.load_state_dict(ck["model"])
    model = model.to(device).eval()

    # one example photo for the contact sheet: fixed by the seed, among photos with both sides at least 300 px
    sizes = []
    for p in df["local_path"]:
        with Image.open(common.ROOT / p) as im:
            sizes.append(min(im.size))
    big = [i for i, s in enumerate(sizes) if s >= 300] or list(range(len(df)))
    example = random.Random(SEED).choice(big)

    settings = [("clean", 0, "clean", None)]
    for name, levels in CONDITIONS.items():
        settings += [(name, k + 1, label, param) for k, (label, param) in enumerate(levels)]

    rows, sheet_rows = [], []
    base = {"run": args.run, "splits": common.splits_label(splits_path), "temperature": T, "threshold": threshold,
            "seed": SEED, "limit": args.limit}
    t_all = time.time()
    for name, level, label, param in settings:
        t0 = time.time()
        logits = run_condition(model, df, name, level, param, device, args.batch_size, args.workers)
        s = summarise(logits, y, T, threshold, len(classes))
        rows.append({"condition": name, "level": level, "level_label": label, **s, **base})
        print(f"  {name:<15} {label:<20} acc {s['accuracy']:.4f}  F1 {s['macro_f1']:.4f}  ECE {s['ece']:.4f}  "
              f"confirmed {s['confirmed_share']:.3f}  acc confirmed {s['accuracy_confirmed']:.4f}  ({time.time() - t0:.0f}s)")
        # the example photo as the model saw it, with the model's answer
        p = np.exp(log_softmax(logits[example] / T))
        top = int(p.argmax())
        with Image.open(common.ROOT / df["local_path"][example]) as im:
            shown = degrade(im.convert("RGB"), name, level, param, df["observation_id"][example])
        status = "confirmed" if p[top] >= threshold else "unconfirmed"
        title = "clean" if name == "clean" else f"{name.replace('_', ' ')}: {label}"
        sheet_rows.append((title, shown, (f"{classes[top]} {p[top]:.2f}", f"{status}; true: {classes[y[example]]}")))
    print(f"Done in {time.time() - t_all:.0f} s.")

    table = pd.DataFrame(rows)
    clean_acc = table.loc[table["condition"] == "clean", "accuracy"].iloc[0]
    saved = run_dir / "test_metrics.json"
    if saved.exists() and not args.limit:
        ref = json.loads(saved.read_text(encoding="utf-8"))["top1_accuracy"]
        note = "matches" if abs(ref - clean_acc) < 1e-6 else "DIFFERS FROM"
        print(f"Clean accuracy {clean_acc:.6f} {note} test_metrics.json ({ref:.6f}).")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = OUT_DIR / f"field_conditions{suffix}.csv"
    table.to_csv(csv_path, index=False)
    accuracy_plot(table, OUT_DIR / f"field_conditions{suffix}.png", args.run, len(df))
    contact_sheet(df["observation_id"][example], sheet_rows, OUT_DIR / f"field_contact_sheet{suffix}.jpg", args.run)
    print(f"Example photo for the contact sheet: observation {df['observation_id'][example]} ({classes[y[example]]})")
    print(f"Saved {csv_path}, field_conditions{suffix}.png and field_contact_sheet{suffix}.jpg in {OUT_DIR}")


if __name__ == "__main__":
    main()
