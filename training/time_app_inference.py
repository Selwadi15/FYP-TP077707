"""How long the web app's CPU path takes for one photo, using the app's own code (bundle app/model/r50_ft40_s42).
Run: python training/time_app_inference.py [--force]. Close heavy programs first. Report: results/inference_speed.txt.
Timed per photo: decode, preprocess, forward pass, softmax and decision, and the total (the HTTP part of Flask is not
included). The parts inside Classifier.predict() are timed by wrapping the model, transform and to_rgb from here;
nothing in app/ is edited. 55 test photos of data/splits_40.csv (seed 42), 5 warm-up, 50 timed twice, with 1 torch
thread and with all threads. The stored photos are at most 512 px, while the page sends up to 1280 px, so decode and
preprocess here are a little faster than for a real upload.
"""

import argparse
import os
import platform
import random
import subprocess
import sys
import time
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = "-1"        # CPU only: a training run may be using the GPU

import numpy as np
import pandas as pd
import psutil
import torch
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import images, inference  # noqa: E402
from app.config import load_config  # noqa: E402

SEED = 42
BUNDLE = ROOT / "app" / "model" / "r50_ft40_s42"
SPLITS = ROOT / "data" / "splits_40.csv"
MANIFEST = ROOT / "data" / "manifest_clean.csv"
REPORT = ROOT / "results" / "inference_speed.txt"
N_WARMUP, N_TIMED, PASSES = 5, 50, 2
PARTS = ("decode", "preprocess", "forward", "softmax+decision", "total")


class Parts:
    """Seconds spent in the wrapped pieces during one predict() call."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.to_rgb = self.transform = self.forward = 0.0


def install_timers(clf, parts):
    """Wrap the instance's model and transform and the module's to_rgb so predict() reports its parts."""
    model, transform, to_rgb = clf.model, clf._transform, inference.to_rgb

    class TimedModel:
        def __call__(self, x):
            t0 = time.perf_counter()
            out = model(x)
            parts.forward += time.perf_counter() - t0
            return out

    def timed_transform(img):
        t0 = time.perf_counter()
        out = transform(img)
        parts.transform += time.perf_counter() - t0
        return out

    def timed_to_rgb(img):
        t0 = time.perf_counter()
        out = to_rgb(img)
        parts.to_rgb += time.perf_counter() - t0
        return out

    clf.model, clf._transform, inference.to_rgb = TimedModel(), timed_transform, timed_to_rgb


def one_photo(clf, parts, data, max_pixels):
    """Returns the five timings in ms and the status."""
    t0 = time.perf_counter()
    img = images.decode_upload(data, max_pixels)
    t_decode = time.perf_counter() - t0
    parts.reset()
    t1 = time.perf_counter()
    out = clf.predict(img, top_k=3)
    t_predict = time.perf_counter() - t1
    prep = parts.to_rgb + parts.transform
    post = t_predict - prep - parts.forward
    ms = np.array([t_decode, prep, parts.forward, post, t_decode + t_predict]) * 1000.0
    return ms, out["status"]


def stats(values):
    v = np.asarray(values)
    return v.mean(), float(np.median(v)), float(np.percentile(v, 95))


def measure(clf, parts, warmup, timed, max_pixels, threads):
    torch.set_num_threads(threads)
    for data in warmup:
        one_photo(clf, parts, data, max_pixels)
    rows, per_pass, confirmed = [], [], 0
    for _ in range(PASSES):
        pass_rows = []
        for data in timed:
            ms, status = one_photo(clf, parts, data, max_pixels)
            pass_rows.append(ms)
            confirmed += status == "confirmed"
        rows += pass_rows
        per_pass.append(float(np.mean([r[4] for r in pass_rows])))
    return np.array(rows), per_pass, confirmed


def cpu_name():
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).Name"],
                             capture_output=True, text=True, timeout=20).stdout.strip()
        if out:
            return out.splitlines()[0].strip()
    except Exception:
        pass
    return platform.processor() or "unknown"


def peak_memory_mb():
    p = psutil.Process()
    info = p.memory_info()
    peak = getattr(info, "peak_wset", None)                     # Windows: peak working set
    if peak is None:
        try:
            import resource
            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        except Exception:
            peak = info.rss
    return peak / 2 ** 20, info.rss / 2 ** 20


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true", help="overwrite results/inference_speed.txt")
    args = ap.parse_args()
    if REPORT.exists() and not args.force:
        sys.exit(f"{REPORT} already exists. Use --force to overwrite it.")
    if torch.cuda.is_available():
        sys.exit("CUDA is visible; this script must run on the CPU only.")

    load = psutil.cpu_percent(interval=3)
    print(f"CPU load over the last 3 s: {load:.0f}%. Close other heavy programs if this is high.")

    # 55 test photos of splits_40.csv, seed 42
    splits = pd.read_csv(SPLITS, dtype=str, keep_default_na=False)
    clean = pd.read_csv(MANIFEST, dtype=str, keep_default_na=False)[["observation_id", "local_path"]]
    test = splits[splits["split"] == "test"].merge(clean, on="observation_id", validate="one_to_one")
    test = test.sort_values("observation_id", key=lambda s: s.astype(int)).reset_index(drop=True)
    pick = random.Random(SEED).sample(range(len(test)), N_WARMUP + N_TIMED)
    chosen = test.iloc[pick]
    blobs = [(ROOT / p).read_bytes() for p in chosen["local_path"]]
    warmup, timed = blobs[:N_WARMUP], blobs[N_WARMUP:]
    sizes = []
    for p in chosen["local_path"].iloc[N_WARMUP:]:
        with Image.open(ROOT / p) as im:
            sizes.append(max(im.size))
    kb = np.mean([len(b) for b in timed]) / 1024

    max_pixels = load_config()["MAX_IMAGE_PIXELS"]
    clf = inference.Classifier(BUNDLE)
    parts = Parts()
    install_timers(clf, parts)
    logical = os.cpu_count()
    print(f"Bundle {clf.version}: {len(clf.classes)} classes. {N_TIMED} timed photos x {PASSES} passes, "
          f"{N_WARMUP} warm-up photos per setting.")

    results = {}
    for label, threads in (("1 torch thread", 1), (f"all {logical} logical CPU threads", logical)):
        print(f"Timing with {label}...")
        results[label] = measure(clf, parts, warmup, timed, max_pixels, threads)

    peak, rss = peak_memory_mb()
    vm = psutil.virtual_memory()
    lines = [
        "Inference speed of the web app's CPU path, one photo",
        f"Bundle {clf.version} ({clf.arch}, {len(clf.classes)} classes), temperature {clf.temperature:.6f}, "
        f"threshold {clf.threshold:.6f}",
        f"Photos: {N_TIMED} test photos of {SPLITS.name}, seed {SEED}; {N_WARMUP} warm-up photos not counted; "
        f"each timed photo is run {PASSES} times (n = {N_TIMED * PASSES} timings per setting).",
        f"Photo size: median long side {int(np.median(sizes))} px, mean file {kb:.0f} KB (stored size in data/raw; "
        "uploads from the page are shrunk to at most 1280 px).",
        "",
        "Machine",
        f"  CPU: {cpu_name()}",
        f"  Cores: {psutil.cpu_count(logical=False)} physical, {logical} logical",
        f"  RAM: {vm.total / 2 ** 30:.1f} GB total, {vm.available / 2 ** 30:.1f} GB free at the end",
        f"  OS: {platform.platform()}",
        f"  Python {platform.python_version()}, torch {torch.__version__} (CUDA not used)",
        f"  CPU load before the run: {load:.0f}%",
        f"  Peak memory of this process (both settings, model loaded): {peak:.0f} MB; in use at the end: {rss:.0f} MB",
        "",
        "Time per photo in milliseconds. total = decode + Classifier.predict().",
    ]
    for label, (rows, per_pass, confirmed) in results.items():
        lines += ["", f"{label}", f"  {'part':<18} {'mean':>9} {'median':>9} {'95th pct':>9}"]
        for j, name in enumerate(PARTS):
            m, med, p95 = stats(rows[:, j])
            lines.append(f"  {name:<18} {m:>9.1f} {med:>9.1f} {p95:>9.1f}")
        lines.append(f"  mean total per pass: " + ", ".join(f"{x:.1f}" for x in per_pass)
                     + f" | confirmed {confirmed} of {N_TIMED * PASSES}")
    lines += ["", "NFR-02 asks for a result within 5 seconds; compare the total column with 5000 ms."]
    text = "\n".join(lines) + "\n"
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(text, encoding="utf-8")
    print("\n" + text)
    print(f"Saved {REPORT}")


if __name__ == "__main__":
    main()
