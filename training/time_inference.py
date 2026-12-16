"""Measure inference speed of the fine-tuned ResNet50 (r50_ft_s42) and MobileNetV3-Large (mnv3_ft30_s42). No training.
Run: python training/time_inference.py (close other heavy programs first). Per model: parameters, file size and time per
image at batch size 1 on GPU float32, GPU float16 and CPU float32. Only the forward pass is timed (the input is already
on the device); preprocessing is timed once, separately. 20 warm-up passes, 200 timed, median and 95th percentile in ms.
Output: results/inference_timing.csv
"""

import io
import os
import time

import numpy as np
import pandas as pd
import torch
from PIL import Image
from torchvision import transforms

import common

SEED = 42
WARMUP = 20
PASSES = 200
MODELS = [("resnet50", "r50_ft_s42"), ("mobilenet_v3_large", "mnv3_ft30_s42")]
OUT = common.ROOT / "results" / "inference_timing.csv"


def stats(times_s):
    ms = np.asarray(times_s) * 1000.0
    return float(np.median(ms)), float(np.percentile(ms, 95))


def time_preprocessing(paths):
    """Per-image time of each preprocessing step, cycling through the photos. Bytes are read beforehand."""
    blobs = [p.read_bytes() for p in paths]
    resize = transforms.Compose([transforms.Resize(256), transforms.CenterCrop(224)])
    normalise = transforms.Compose([transforms.ToTensor(),
                                    transforms.Normalize(common.IMAGENET_MEAN, common.IMAGENET_STD)])
    dec, rsz, nrm = [], [], []
    for i in range(WARMUP + PASSES):
        blob = blobs[i % len(blobs)]
        t0 = time.perf_counter()
        with Image.open(io.BytesIO(blob)) as im:
            img = im.convert("RGB")
        t1 = time.perf_counter()
        img = resize(img)
        t2 = time.perf_counter()
        normalise(img)
        t3 = time.perf_counter()
        if i >= WARMUP:
            dec.append(t1 - t0)
            rsz.append(t2 - t1)
            nrm.append(t3 - t2)
    total = [a + b + c for a, b, c in zip(dec, rsz, nrm)]
    return {"decode": dec, "resize_and_centre_crop": rsz, "to_tensor_and_normalise": nrm, "preprocessing_total": total}


def time_model(model, x, device, autocast):
    gpu = device.type == "cuda"
    with torch.inference_mode():
        for _ in range(WARMUP):
            with torch.autocast("cuda", dtype=torch.float16, enabled=autocast):
                model(x)
        times = []
        for _ in range(PASSES):
            if gpu:
                torch.cuda.synchronize()
            t0 = time.perf_counter()
            with torch.autocast("cuda", dtype=torch.float16, enabled=autocast):
                model(x)
            if gpu:
                torch.cuda.synchronize()
            times.append(time.perf_counter() - t0)
    return times


def main():
    common.set_seed(SEED)
    torch.backends.cudnn.benchmark = False
    batch = common.load_eval_batch()
    paths = [common.ROOT / p for p in batch["local_path"]]
    gpu_name = torch.cuda.get_device_name(0)
    threads = torch.get_num_threads()
    print(f"Seed {SEED}. torch {torch.__version__}, GPU {gpu_name}, CPU threads used by torch: {threads}")
    print(f"{WARMUP} warm-up passes, {PASSES} timed passes, batch size 1, forward pass only.\n")

    rows = []

    def add(model_name, params, size_mib, what, device_detail, times):
        med, p95 = stats(times)
        rows.append({"model": model_name, "parameters": params, "weights_file_mib": size_mib, "measurement": what,
                     "device": device_detail, "median_ms": round(med, 3), "p95_ms": round(p95, 3),
                     "warmup_passes": WARMUP, "timed_passes": len(times)})
        print(f"  {model_name:<20} {what:<26} median {med:8.3f} ms   p95 {p95:8.3f} ms")

    print("Preprocessing (same for both models, per image, CPU)")
    for step, times in time_preprocessing(paths).items():
        add("(both)", "", "", step, f"CPU, PIL + torchvision, {threads} threads", times)

    # one real, preprocessed photo as the input (values do not change the speed)
    with Image.open(paths[0]) as im:
        x_cpu = common.eval_transform()(im.convert("RGB")).unsqueeze(0)

    for arch, run in MODELS:
        weights = common.RUNS_DIR / run / "best.pt"
        ck = torch.load(weights, map_location="cpu", weights_only=False)
        assert ck["arch"] == arch, f"{run}: expected {arch}, found {ck['arch']}"
        model = common.build_model(arch, len(ck["classes"]), pretrained=False)
        model.load_state_dict(ck["model"])
        model.eval()
        params = sum(p.numel() for p in model.parameters())
        size_mib = round(os.path.getsize(weights) / 2 ** 20, 2)
        print(f"\n{arch} ({run}): {params:,} parameters, weights file {size_mib} MiB")

        gpu_dev = torch.device("cuda")
        model = model.to(gpu_dev)
        x = x_cpu.to(gpu_dev)
        add(arch, params, size_mib, "model, batch 1, float32", f"GPU {gpu_name}", time_model(model, x, gpu_dev, False))
        add(arch, params, size_mib, "model, batch 1, float16", f"GPU {gpu_name} (autocast)",
            time_model(model, x, gpu_dev, True))

        model = model.cpu()
        add(arch, params, size_mib, "model, batch 1, float32", f"CPU, {threads} threads",
            time_model(model, x_cpu, torch.device("cpu"), False))
        del model
        torch.cuda.empty_cache()

    pd.DataFrame(rows).to_csv(OUT, index=False)
    print(f"\nSaved {OUT}")


if __name__ == "__main__":
    main()
