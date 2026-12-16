"""Find out where the time goes in a training epoch. No training. Run: python training/profile_speed.py
Measures (a) 100 batches of 32 from the real DataLoader with 4 and then 8 workers, (b) 100 ResNet50 training steps on
a random GPU batch with mixed precision, (c) reading and decoding 200 photos in a loop. Report: results/profile_speed.txt
"""

import io
import os
import random
import time

import torch
from PIL import Image

import common

SEED = 42
BATCH = 32
N_BATCHES = 100
N_STEPS = 100
WARMUP_STEPS = 10
N_IMAGES = 200

lines = []


def say(text=""):
    print(text, flush=True)
    lines.append(str(text))


def profile_loader(train_df, workers):
    gen = torch.Generator()
    gen.manual_seed(SEED)
    loader = common.make_loader(train_df, common.train_transform(), BATCH, shuffle=True,
                                num_workers=workers, generator=gen, drop_last=True)
    t0 = time.perf_counter()
    it = iter(loader)
    next(it)
    first = time.perf_counter() - t0               # worker start-up + first batch
    t1 = time.perf_counter()
    for _ in range(N_BATCHES - 1):
        next(it)
    steady = time.perf_counter() - t1
    total = time.perf_counter() - t0
    say(f"  {workers} workers: first batch {first:.1f} s | next {N_BATCHES - 1} batches {steady:.1f} s "
        f"({steady / (N_BATCHES - 1) * 1000:.0f} ms/batch, {BATCH * (N_BATCHES - 1) / steady:.0f} images/s) "
        f"| all {N_BATCHES} batches {total:.1f} s")
    del it, loader
    return steady / (N_BATCHES - 1)


def profile_gpu(mode):
    device = torch.device("cuda")
    common.set_seed(SEED)
    torch.backends.cudnn.benchmark = True
    num_classes = len(common.get_classes())
    model = common.build_model("resnet50", num_classes, pretrained=True)
    backbone, head = common.split_parameters(model, "resnet50")
    if mode == "head_only":
        for p in backbone:
            p.requires_grad = False
        params = head
    else:
        params = backbone + head
    model = model.to(device).to(memory_format=torch.channels_last)
    model.eval() if mode == "head_only" else model.train()
    opt = torch.optim.AdamW(params, lr=1e-4)
    scaler = torch.amp.GradScaler("cuda")
    crit = torch.nn.CrossEntropyLoss()
    x = torch.randn(BATCH, 3, 224, 224, device=device).contiguous(memory_format=torch.channels_last)
    y = torch.randint(0, num_classes, (BATCH,), device=device)

    def step():
        with torch.autocast("cuda", dtype=torch.float16):
            loss = crit(model(x), y)
        opt.zero_grad(set_to_none=True)
        scaler.scale(loss).backward()
        scaler.step(opt)
        scaler.update()

    for _ in range(WARMUP_STEPS):                    # cudnn autotune, not counted
        step()
    torch.cuda.synchronize()
    t0 = time.perf_counter()
    for _ in range(N_STEPS):
        step()
    torch.cuda.synchronize()
    dt = time.perf_counter() - t0
    say(f"  {mode:<9}: {N_STEPS} steps {dt:.1f} s ({dt / N_STEPS * 1000:.0f} ms/step, "
        f"{BATCH * N_STEPS / dt:.0f} images/s)")
    del model, opt
    torch.cuda.empty_cache()
    return dt / N_STEPS


def profile_decode(train_df):
    paths = [common.ROOT / p for p in train_df["local_path"]]
    random.Random(SEED).shuffle(paths)
    paths = paths[:N_IMAGES]
    tf = common.train_transform()
    for label in ("first pass", "second pass (files now in the OS cache)"):
        t_read = t_decode = t_tf = 0.0
        total_bytes = 0
        for p in paths:
            t0 = time.perf_counter()
            data = p.read_bytes()
            t1 = time.perf_counter()
            with Image.open(io.BytesIO(data)) as im:
                img = im.convert("RGB")
            t2 = time.perf_counter()
            tf(img)
            t3 = time.perf_counter()
            t_read += t1 - t0
            t_decode += t2 - t1
            t_tf += t3 - t2
            total_bytes += len(data)
        n = len(paths)
        say(f"  {label}: per image read {t_read / n * 1000:.1f} ms, decode {t_decode / n * 1000:.1f} ms, "
            f"train transform {t_tf / n * 1000:.1f} ms | total {(t_read + t_decode + t_tf) / n * 1000:.1f} ms "
            f"(one core: {n / (t_read + t_decode + t_tf):.0f} images/s) | mean file {total_bytes / n / 1024:.0f} KB")


def main():
    common.set_seed(SEED)
    train_df = common.load_frame(splits=("train",))
    steps_per_epoch = len(train_df) // BATCH
    say(f"Seed {SEED}. Train photos {len(train_df)}, {steps_per_epoch} batches of {BATCH} per epoch.")
    say(f"CPU logical cores: {os.cpu_count()}   GPU: {torch.cuda.get_device_name(0)}   torch {torch.__version__}")

    say("\n(c) Read and decode in a plain loop, one process")
    profile_decode(train_df)

    say("\n(b) GPU only: random batch already on the GPU, mixed precision")
    gpu_ft = profile_gpu("finetune")
    gpu_head = profile_gpu("head_only")

    say("\n(a) DataLoader only, no model")
    load = {w: profile_loader(train_df, w) for w in (4, 8)}

    say("\nPer-epoch estimate from these numbers (train batches only, validation not included)")
    for w, t in load.items():
        say(f"  loading with {w} workers: {t * steps_per_epoch:.0f} s")
    say(f"  GPU compute, finetune: {gpu_ft * steps_per_epoch:.0f} s   head_only: {gpu_head * steps_per_epoch:.0f} s")
    say("  An epoch takes about the larger of loading and GPU compute when the two overlap.")

    (common.ROOT / "results" / "profile_speed.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
