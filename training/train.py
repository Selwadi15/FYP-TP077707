"""Train a classifier on the train split and keep the best epoch by validation macro F1. The test split is never loaded.
Examples: python training/train.py --arch resnet50 --mode finetune --seed 42 --run-name r50_ft_s42
          python training/train.py --run-name r50_ft_s42 --resume      (continue an interrupted run)
Ablations: --augment none, --unfreeze layer4, --unfreeze layer3_4.
Output in results/runs/<run name>/: config.json, log.csv, best.pt, last.pt (for --resume), summary.json.
"""

import argparse
import json
import random
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from sklearn.metrics import f1_score
from torch import nn
from tqdm import tqdm

import common

LOG_FIELDS = ["epoch", "train_loss", "train_acc", "val_loss", "val_acc", "val_macro_f1",
              "lr_backbone", "lr_head", "seconds", "is_best"]


def parse_args():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--arch", choices=common.ARCHITECTURES, default="resnet50")
    ap.add_argument("--mode", choices=["head_only", "finetune"], default="finetune")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--run-name", required=True)
    ap.add_argument("--resume", action="store_true", help="continue from results/runs/<run name>/last.pt")
    ap.add_argument("--batch-size", type=int, default=32)
    ap.add_argument("--lr-head", type=float, default=1e-3, help="learning rate of the new output layer")
    ap.add_argument("--lr-backbone", type=float, default=1e-4, help="learning rate of the pretrained layers (finetune)")
    ap.add_argument("--weight-decay", type=float, default=1e-4)
    ap.add_argument("--patience", type=int, default=5, help="stop after this many epochs without a better val macro F1")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--splits", default=common.DEFAULT_SPLITS,
                    help="splits file, relative to the project root (default data/splits.csv)")
    ap.add_argument("--augment", choices=["full", "none"], default="full",
                    help="full = the training transform (random crop, flip, colour jitter); none = only the "
                         "validation transform (resize 256, centre crop 224, normalisation)")
    ap.add_argument("--unfreeze", choices=["all", "layer4", "layer3_4"], default="all",
                    help="finetune mode, ResNet50 only: which stages train. The output layer always trains. "
                         "The backbone learning rate applies to the unfrozen stages")
    return ap.parse_args()


STAGES = {"layer4": ("layer4",), "layer3_4": ("layer3", "layer4")}      # ResNet50 stages that train for --unfreeze
ARG_DEFAULTS = {"augment": "full", "unfreeze": "all"}                    # for checkpoints made before these options


def freeze_stages(model, unfreeze):
    """ResNet50: turn off the gradients of every stage that --unfreeze does not name. The output layer (fc) is left
    alone and always trains. Returns the trainable backbone parameters and the BatchNorm layers of the frozen
    part, which set_train_mode() keeps in eval mode."""
    keep = STAGES[unfreeze]
    trainable = []
    for name, p in model.named_parameters():
        if name.startswith("fc."):
            continue
        if name.split(".")[0] in keep:
            trainable.append(p)
        else:
            p.requires_grad = False
    frozen_bn = [m for name, m in model.named_modules()
                 if isinstance(m, nn.BatchNorm2d) and name.split(".")[0] not in keep]
    return trainable, frozen_bn


def set_train_mode(model, mode, frozen_bn=()):
    if mode == "head_only":
        model.eval()          # frozen backbone: BatchNorm statistics and dropout stay as pretrained
    else:
        model.train()
        for m in frozen_bn:
            m.eval()          # BatchNorm of frozen stages keeps its pretrained statistics


def run_epoch(model, loader, criterion, device, num_classes, optimizer=None, scaler=None, mode="finetune",
              desc="", frozen_bn=()):
    """One pass. With an optimizer it trains, without it it evaluates. Returns loss, accuracy, macro F1.
    desc is the label of the progress bar. frozen_bn: BatchNorm layers that stay in eval mode while training."""
    training = optimizer is not None
    if training:
        set_train_mode(model, mode, frozen_bn)
    else:
        model.eval()
    total_loss, n = 0.0, 0
    preds, labels = [], []
    with torch.set_grad_enabled(training):
        bar = tqdm(loader, desc=desc, leave=False, dynamic_ncols=True)
        for x, y in bar:
            x = x.to(device, non_blocking=True).contiguous(memory_format=torch.channels_last)
            y = y.to(device, non_blocking=True)
            with torch.autocast("cuda", dtype=torch.float16):
                out = model(x)
                loss = criterion(out, y)
            if training:
                optimizer.zero_grad(set_to_none=True)
                scaler.scale(loss).backward()
                scaler.step(optimizer)
                scaler.update()
            total_loss += loss.item() * len(y)
            n += len(y)
            bar.set_postfix(loss=f"{total_loss / n:.3f}")
            preds.append(out.argmax(1).cpu())
            labels.append(y.cpu())
    preds, labels = torch.cat(preds).numpy(), torch.cat(labels).numpy()
    acc = float((preds == labels).mean())
    f1 = float(f1_score(labels, preds, average="macro", labels=list(range(num_classes)), zero_division=0))
    return total_loss / n, acc, f1


def rng_states():
    return {"python": random.getstate(), "numpy": np.random.get_state(),
            "torch": torch.get_rng_state(), "cuda": torch.cuda.get_rng_state_all()}


def restore_rng(states):
    random.setstate(states["python"])
    np.random.set_state(states["numpy"])
    torch.set_rng_state(states["torch"].cpu())
    torch.cuda.set_rng_state_all([s.cpu() for s in states["cuda"]])


def main():
    args = parse_args()
    if args.unfreeze != "all" and (args.mode != "finetune" or args.arch != "resnet50"):
        sys.exit("--unfreeze layer4 and layer3_4 need --mode finetune and --arch resnet50")
    run_start = time.time()
    run_dir =common.RUNS_DIR / args.run_name
    last_path, best_path = run_dir / "last.pt", run_dir / "best.pt"
    if run_dir.exists() and not args.resume:
        sys.exit(f"{run_dir} already exists. Use a new --run-name, or --resume to continue it.")
    if args.resume and not last_path.exists():
        sys.exit(f"Nothing to resume: {last_path} not found.")
    splits_path = common.resolve_splits(args.splits)
    if args.resume:
        common.check_run_splits(run_dir, splits_path)       # a resumed run keeps the splits it started with
    run_dir.mkdir(parents=True, exist_ok=True)

    device = torch.device("cuda")
    torch.backends.cudnn.benchmark = True
    common.set_seed(args.seed)
    classes = common.get_classes(splits_path)

    # data: train and val only
    df = common.load_frame(splits=("train", "val"), splits_path=splits_path)
    train_df, val_df = df[df["split"] == "train"], df[df["split"] == "val"]
    print(f"Splits file: {common.splits_label(splits_path)}")
    print(f"Seed {args.seed}. Train {len(train_df)} photos, val {len(val_df)} photos, {len(classes)} classes.")
    gen = torch.Generator()
    train_tf = common.train_transform() if args.augment == "full" else common.eval_transform()
    train_loader = common.make_loader(train_df, train_tf, args.batch_size, shuffle=True,
                                      num_workers=args.workers, generator=gen, drop_last=True)
    val_loader = common.make_loader(val_df, common.eval_transform(), 64, shuffle=False, num_workers=args.workers)

    # class-weighted cross entropy: weight = N / (K * n_class), from the training split only
    counts = np.bincount(train_df["label"].astype(int), minlength=len(classes))
    weights = torch.tensor(counts.sum() / (len(classes) * counts), dtype=torch.float32, device=device)
    criterion = nn.CrossEntropyLoss(weight=weights)

    # model and optimiser
    model = common.build_model(args.arch, len(classes), pretrained=True)
    backbone, head = common.split_parameters(model, args.arch)
    frozen_bn = []
    if args.mode == "head_only":
        for p in backbone:
            p.requires_grad = False
        groups = [{"params": head, "lr": args.lr_head}]
        trainable_stages = "output layer only"
    else:
        if args.unfreeze != "all":
            backbone, frozen_bn = freeze_stages(model, args.unfreeze)    # only the named stages go to the optimiser
        groups = [{"params": backbone, "lr": args.lr_backbone}, {"params": head, "lr": args.lr_head}]
        trainable_stages = ("all layers" if args.unfreeze == "all"
                            else ", ".join(STAGES[args.unfreeze]) + ", output layer")
    print(f"Augmentation: {args.augment}. Trainable: {trainable_stages}.")
    model = model.to(device).to(memory_format=torch.channels_last)
    optimizer = torch.optim.AdamW(groups, weight_decay=args.weight_decay)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.epochs)
    scaler = torch.amp.GradScaler("cuda")

    start_epoch, best_f1, best_epoch, bad_epochs = 1, -1.0, 0, 0
    seconds_before = 0.0                              # time used by earlier sessions of this run
    if args.resume:
        ck = torch.load(last_path, map_location=device, weights_only=False)
        for key in ("arch", "mode", "seed", "batch_size", "augment", "unfreeze"):
            saved = ck["config"].get(key, ARG_DEFAULTS.get(key))
            if saved != getattr(args, key):
                sys.exit(f"--resume: {key} differs from the saved run ({saved})")
        model.load_state_dict(ck["model"])
        optimizer.load_state_dict(ck["optimizer"])
        scheduler.load_state_dict(ck["scheduler"])
        scaler.load_state_dict(ck["scaler"])
        start_epoch, best_f1, best_epoch, bad_epochs = ck["epoch"] + 1, ck["best_f1"], ck["best_epoch"], ck["bad_epochs"]
        restore_rng(ck["rng"])
        seconds_before = float(ck.get("total_seconds", 0.0))
        print(f"Resumed after epoch {ck['epoch']} (best val macro F1 {best_f1:.4f} at epoch {best_epoch}).")
    else:
        config = {**vars(args), "splits": common.splits_label(splits_path),
                  "splits_sha256": common.splits_sha256(splits_path), "classes": classes, "train_photos": len(train_df), "val_photos": len(val_df),
                  "class_weights": [round(float(w), 4) for w in weights.cpu()],
                  "trainable_stages": trainable_stages,
                  "trainable_parameters": int(sum(p.numel() for p in model.parameters() if p.requires_grad)),
                  "torch": torch.__version__, "gpu": torch.cuda.get_device_name(0), "amp": "float16"}
        (run_dir / "config.json").write_text(json.dumps(config, indent=1), encoding="utf-8")
        pd.DataFrame(columns=LOG_FIELDS).to_csv(run_dir / "log.csv", index=False)

    config_small = {k: getattr(args, k) for k in ("arch", "mode", "seed", "batch_size", "augment", "unfreeze")}
    stopped = "reached the epoch limit"
    for epoch in range(start_epoch, args.epochs + 1):
        t0 = time.time()
        gen.manual_seed(args.seed + epoch)           # shuffle order depends only on seed and epoch
        tr_loss, tr_acc, _ = run_epoch(model, train_loader, criterion, device, len(classes),
                                       optimizer, scaler, args.mode, desc=f"epoch {epoch}/{args.epochs} train",
                                       frozen_bn=frozen_bn)
        va_loss, va_acc, va_f1 = run_epoch(model, val_loader, criterion, device, len(classes), desc="val")
        lrs = [g["lr"] for g in optimizer.param_groups]      # the rates used in this epoch, before the scheduler steps
        scheduler.step()

        is_best = va_f1 > best_f1
        if is_best:
            best_f1, best_epoch, bad_epochs = va_f1, epoch, 0
            torch.save({"model": model.state_dict(), "arch": args.arch, "classes": classes,
                        "epoch": epoch, "val_macro_f1": va_f1}, best_path)
        else:
            bad_epochs += 1

        row ={"epoch": epoch, "train_loss": tr_loss, "train_acc": tr_acc, "val_loss": va_loss, "val_acc": va_acc,
               "val_macro_f1": va_f1, "lr_backbone": lrs[0] if args.mode == "finetune" else 0.0,
               "lr_head": lrs[-1], "seconds": time.time() - t0, "is_best": int(is_best)}
        pd.DataFrame([row]).to_csv(run_dir / "log.csv", mode="a", header=False, index=False)
        print(f"epoch {epoch:>2}  train loss {tr_loss:.3f} acc {tr_acc:.3f} | val loss {va_loss:.3f} "
              f"acc {va_acc:.3f} macro F1 {va_f1:.4f}{'  *best*' if is_best else ''} | {row['seconds']:.0f}s")

        torch.save({"model": model.state_dict(), "optimizer": optimizer.state_dict(),
                    "scheduler": scheduler.state_dict(), "scaler": scaler.state_dict(), "epoch": epoch,
                    "best_f1": best_f1, "best_epoch": best_epoch, "bad_epochs": bad_epochs,
                    "rng": rng_states(), "config": config_small,
                    "total_seconds": seconds_before + time.time() - run_start}, last_path)

        if bad_epochs >= args.patience:
            stopped = f"early stop: no better val macro F1 for {args.patience} epochs"
            break

    total_seconds = seconds_before + time.time() - run_start
    summary = {"run_name": args.run_name, "best_epoch": best_epoch, "best_val_macro_f1": best_f1,
               "stopped": stopped, "seed": args.seed, "total_seconds": round(total_seconds, 1)}
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    hours, minutes = divmod(int(round(total_seconds / 60)), 60)
    print(f"Done ({stopped}). Best val macro F1 {best_f1:.4f} at epoch {best_epoch}. Weights: {best_path}. "
          f"Total training time {hours} h {minutes} min.")


if __name__ == "__main__":
    main()
