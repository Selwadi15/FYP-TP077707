"""Shared code for training and evaluation: classes, dataset, transforms, model builder. Importing it has no side
effects. The classes file of a splits file is written the first time get_classes() runs."""

import json
import random
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from PIL import Image
from torch import nn
from torch.utils.data import DataLoader, Dataset
from torchvision import models, transforms

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_CLEAN = ROOT / "data" / "manifest_clean.csv"
SPLITS = ROOT / "data" / "splits.csv"
EVAL_BATCH = ROOT / "results" / "eval_batch.csv"
CLASSES_JSON = ROOT / "results" / "classes.json"
RUNS_DIR = ROOT / "results" / "runs"

IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)
ARCHITECTURES = ("resnet50", "mobilenet_v3_large")


def set_seed(seed):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)


# classes and data

def classes_json_path(splits_path=None):
    """results/classes.json for data/splits.csv (kept exactly as it is);
    results/classes_<stem of the splits file>.json for any other splits file, for example classes_splits_40.json."""
    if splits_path is None or Path(splits_path).resolve() == SPLITS.resolve():
        return CLASSES_JSON
    return CLASSES_JSON.with_name(f"classes_{Path(splits_path).stem}.json")


def get_classes(splits_path=None):
    """Species sorted alphabetically, taken from the splits file (default data/splits.csv), so the list does not
    change when manifest_clean.csv gains species that are not in the splits file yet. The list is saved to the
    classes file of that splits file on first use (see classes_json_path); later calls check it matches."""
    splits_path = Path(splits_path) if splits_path else SPLITS
    classes = sorted(pd.read_csv(splits_path, dtype=str, keep_default_na=False)["species"].unique())
    json_path = classes_json_path(splits_path)
    if json_path.exists():
        saved = json.loads(json_path.read_text(encoding="utf-8"))
        if saved != classes:
            raise RuntimeError(f"{json_path} does not match the species in {splits_path.name}")
    else:
        json_path.parent.mkdir(exist_ok=True)
        json_path.write_text(json.dumps(classes, indent=1), encoding="utf-8")
    return classes


DEFAULT_SPLITS = "data/splits.csv"


def resolve_splits(arg=DEFAULT_SPLITS):
    """Path of a splits file. A relative path is taken from the project root."""
    p = Path(arg)
    p = p if p.is_absolute() else ROOT / p
    if not p.is_file():
        raise SystemExit(f"Splits file not found: {p}")
    return p.resolve()


def splits_label(path):
    """Short name stored in config.json and result files, e.g. 'data/splits.csv'."""
    try:
        return Path(path).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def splits_sha256(path):
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run_splits_label(run_dir):
    """The splits file a run was trained with (runs made before --splits existed used data/splits.csv)."""
    cfg = json.loads((Path(run_dir) / "config.json").read_text(encoding="utf-8"))
    return cfg.get("splits", DEFAULT_SPLITS)


def splits_for_runs(run_names, arg=None):
    """The splits file for evaluating finished runs. Without an argument it is the file named in each run's
    config.json (all runs must name the same one). An explicit argument is used as given; check_run_splits() then
    stops if it is not the file a run was trained with."""
    if arg is not None:
        return resolve_splits(arg)
    labels = {run_splits_label(RUNS_DIR / r) for r in run_names}
    if len(labels) != 1:
        raise SystemExit("the runs were trained with different splits files (" + ", ".join(sorted(labels)) + "); "
                         "evaluate them one at a time")
    return resolve_splits(labels.pop())


def check_run_splits(run_dir, splits_path):
    """Stop if a run is used with a different splits file than it was trained on: its 'test' photos could
    then be photos it was trained on."""
    saved, given = run_splits_label(run_dir), splits_label(splits_path)
    if saved != given:
        raise SystemExit(f"{Path(run_dir).name} was trained with {saved} but --splits is {given}. "
                         "Use the splits file the run was trained with.")


def load_frame(splits=("train", "val"), splits_path=None):
    """manifest_clean.csv joined to a splits file (default data/splits.csv), keeping only the named splits.
    Adds an integer 'label'.

    train.py asks for train and val only, so the test split is never loaded during training.
    """
    splits_path = splits_path or SPLITS
    classes = get_classes(splits_path)
    manifest = pd.read_csv(MANIFEST_CLEAN, dtype=str, keep_default_na=False)
    split_df = pd.read_csv(splits_path, dtype=str, keep_default_na=False)[["observation_id", "split"]]
    df = manifest.merge(split_df, on="observation_id", how="inner", validate="one_to_one")
    df = df[df["split"].isin(splits)].reset_index(drop=True)
    df["label"] = df["species"].map({c: i for i, c in enumerate(classes)})
    return df


def load_eval_batch(path=None, splits_path=None):
    """The photos of an evaluation batch, in file order, with integer labels. The default is the fixed 200 photos in
    results/eval_batch.csv (stage 1). For another batch, for example results/eval_batch_stage2.csv, pass its path
    and the splits file of the model whose classes the labels refer to (default data/splits.csv)."""
    classes = get_classes(splits_path)
    path = Path(path) if path else EVAL_BATCH
    df = pd.read_csv(path if path.is_absolute() else ROOT / path, dtype=str, keep_default_na=False)
    df["label"] = df["species"].map({c: i for i, c in enumerate(classes)})
    return df


def eval_transform():
    """Resize to 256, centre crop 224, ImageNet normalisation. Used for validation, test and the evidence batch."""
    return transforms.Compose([
        transforms.Resize(256),
        transforms.CenterCrop(224),
        transforms.ToTensor(),
        transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD),
    ])


def train_transform():
    """Random resized crop 224 (scale 0.6 to 1), horizontal flip, mild colour jitter, ImageNet normalisation."""
    return transforms.Compose([
        transforms.RandomResizedCrop(224, scale=(0.6, 1.0)),
        transforms.RandomHorizontalFlip(),
        transforms.ColorJitter(brightness=0.2, contrast=0.2, saturation=0.2, hue=0.02),
        transforms.ToTensor(),
        transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD),
    ])


class PhotoDataset(Dataset):
    """Returns (image tensor, integer label). Row order of the DataFrame is kept."""

    def __init__(self, df, transform):
        self.paths = [ROOT / p for p in df["local_path"]]
        self.labels = df["label"].astype(int).tolist()
        self.transform = transform

    def __len__(self):
        return len(self.paths)

    def __getitem__(self, i):
        with Image.open(self.paths[i]) as im:
            img = im.convert("RGB")
        return self.transform(img), self.labels[i]


def make_loader(df, transform, batch_size, shuffle, num_workers=4, generator=None, drop_last=False):
    """DataLoader with persistent workers (worker start-up is slow on Windows).

    Call this only from code under `if __name__ == "__main__":` when num_workers > 0.
    """
    return DataLoader(
        PhotoDataset(df, transform), batch_size=batch_size, shuffle=shuffle, num_workers=num_workers,
        pin_memory=torch.cuda.is_available(), persistent_workers=num_workers > 0,
        generator=generator, drop_last=drop_last,
    )


# model

def build_model(arch="resnet50", num_classes=None, pretrained=True):
    """Pretrained ImageNet backbone (torchvision IMAGENET1K_V1 weights, made for the 256/224 transform)
    with a new, randomly initialised output layer of num_classes (required: len(get_classes())).
    Seed before calling for a repeatable layer."""
    if num_classes is None:
        raise ValueError("num_classes is required, for example len(common.get_classes(splits_path))")
    if arch == "resnet50":
        w = models.ResNet50_Weights.IMAGENET1K_V1 if pretrained else None
        model = models.resnet50(weights=w)
        model.fc = nn.Linear(model.fc.in_features, num_classes)
    elif arch == "mobilenet_v3_large":
        w = models.MobileNet_V3_Large_Weights.IMAGENET1K_V1 if pretrained else None
        model = models.mobilenet_v3_large(weights=w)
        model.classifier[3] = nn.Linear(model.classifier[3].in_features, num_classes)
    else:
        raise ValueError(f"arch must be one of {ARCHITECTURES}")
    return model


def head_module(model, arch):
    """The new output layer."""
    return model.fc if arch == "resnet50" else model.classifier[3]


def split_parameters(model, arch):
    """(backbone parameters, head parameters). The head is only the new output layer."""
    head = list(head_module(model, arch).parameters())
    head_ids = {id(p) for p in head}
    backbone = [p for p in model.parameters() if id(p) not in head_ids]
    return backbone, head
