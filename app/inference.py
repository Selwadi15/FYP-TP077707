"""Model loading and prediction, CPU only, loaded once.

The preprocessing is a copy of eval_transform() in training/common.py (the app must not import training/).
Change both together; tests/test_parity.py checks they agree.
"""

import json
import math
from pathlib import Path

import torch
from PIL import Image, ImageOps
from torch import nn
from torchvision import models, transforms

IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)
ARCHITECTURES = ("resnet50", "mobilenet_v3_large")


def eval_transform():
    return transforms.Compose([
        transforms.Resize(256),
        transforms.CenterCrop(224),
        transforms.ToTensor(),
        transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD),
    ])


def to_rgb(img):
    """Apply the EXIF orientation, then convert to RGB (drops alpha and palette modes)."""
    return ImageOps.exif_transpose(img).convert("RGB")


def _build(arch, num_classes):
    if arch == "resnet50":
        model = models.resnet50(weights=None)
        model.fc = nn.Linear(model.fc.in_features, num_classes)
    elif arch == "mobilenet_v3_large":
        model = models.mobilenet_v3_large(weights=None)
        model.classifier[3] = nn.Linear(model.classifier[3].in_features, num_classes)
    else:
        raise ValueError(f"unknown architecture {arch!r}; expected one of {ARCHITECTURES}")
    return model


class Classifier:
    """One model bundle: weights.pt, classes.json, calibration.json in a folder."""

    def __init__(self, bundle_dir):
        bundle_dir = Path(bundle_dir)
        for name in ("weights.pt", "classes.json", "calibration.json"):
            if not (bundle_dir / name).is_file():
                raise FileNotFoundError(f"model bundle incomplete: {bundle_dir / name} not found")
        self.version = bundle_dir.name
        self.classes = json.loads((bundle_dir / "classes.json").read_text(encoding="utf-8"))
        self.calibration = json.loads((bundle_dir / "calibration.json").read_text(encoding="utf-8"))
        self.temperature = float(self.calibration["temperature"])
        self.threshold = float(self.calibration["threshold"])
        self.arch = self.calibration["arch"]
        if self.temperature <= 0 or not (0 < self.threshold <= 1):
            raise ValueError("calibration.json has an invalid temperature or threshold")

        self.device = torch.device("cpu")
        model = _build(self.arch, len(self.classes))
        state = torch.load(bundle_dir / "weights.pt", map_location="cpu", weights_only=True)
        model.load_state_dict(state)
        self.model = model.to(self.device).eval()
        self._transform = eval_transform()

    def predict(self, img, top_k=3):
        """Dict with status, top_k, ood_score and entropy. Probabilities are softmax(logits / temperature). entropy is
        normalised: 0 means one species has everything, 1 means all are equal."""
        x = self._transform(to_rgb(img)).unsqueeze(0).to(self.device)
        with torch.no_grad():
            logits = self.model(x)[0].float()
        probs = torch.softmax(logits / self.temperature, dim=0)
        k = max(1, min(int(top_k), len(self.classes)))
        values, indices = probs.topk(k)
        top = [{"species": self.classes[i], "probability": float(v)} for v, i in zip(values.tolist(), indices.tolist())]
        status = "confirmed" if top[0]["probability"] >= self.threshold else "unconfirmed"
        entropy = float(-(probs * torch.log(probs.clamp_min(1e-12))).sum() / math.log(len(self.classes)))
        return {"status": status, "top_k": top, "threshold": self.threshold,
                "model_version": self.version, "ood_score": None,      # ood_score: hook for an unknown-species check
                "entropy": entropy}                                    # used by app/reasons.py, not sent to the client
