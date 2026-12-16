"""Build a model bundle for the web app from a finished run (CPU only).
Run: python tools/export_model_bundle.py --run r50_ft40_s42 [--version <name>]
Reads results/runs/<run>/best.pt, config.json and threshold.json (temperature and threshold fitted on VALIDATION only),
and the classes file of the run's splits file. Writes app/model/<version>/ with weights.pt (state_dict only),
classes.json and calibration.json. Test numbers are not copied. It refuses to overwrite a bundle.
A bundle belongs to one model. For a new model run threshold.py and export again, never reuse an older temperature
or threshold.
"""

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import torch

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "results" / "runs"
MODEL_DIR = ROOT / "app" / "model"
DEFAULT_SPLITS = "data/splits.csv"


def fail(msg):
    sys.exit(f"ERROR: {msg}")


def classes_file_for(splits_file):
    """The classes file that matches a splits file.
    data/splits.csv (20 species) goes with results/classes.json.
    Any other splits file X needs results/classes_<X stem>.json, for example results/classes_splits_40.json."""
    if splits_file == DEFAULT_SPLITS:
        return ROOT / "results" / "classes.json"
    return ROOT / "results" / f"classes_{Path(splits_file).stem}.json"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True, help="run folder name under results/runs/")
    ap.add_argument("--version", help="bundle folder name (default: the run name)")
    args = ap.parse_args()

    run_dir = RUNS / args.run
    version = args.version or args.run
    out = MODEL_DIR / version
    if out.exists():
        fail(f"{out} already exists. Use a new --version; a bundle is never overwritten.")
    for name in ("best.pt", "config.json", "threshold.json"):
        if not (run_dir / name).is_file():
            fail(f"{run_dir / name} not found (run training/threshold.py first for threshold.json)")

    cfg = json.loads((run_dir / "config.json").read_text(encoding="utf-8"))
    thr = json.loads((run_dir / "threshold.json").read_text(encoding="utf-8"))
    print("threshold.json keys:", ", ".join(thr.keys()))
    for key in ("run", "temperature", "threshold"):
        if key not in thr:
            fail(f"threshold.json has no key '{key}'")
    if thr["run"] != args.run:
        fail(f"threshold.json belongs to run '{thr['run']}', not '{args.run}'")
    if "splits" in thr and thr["splits"] != cfg.get("splits", DEFAULT_SPLITS):
        fail(f"threshold.json used splits {thr['splits']} but the run was trained with {cfg.get('splits')}")
    splits_file = cfg.get("splits", DEFAULT_SPLITS)

    classes_path = classes_file_for(splits_file)
    if not classes_path.is_file():
        fail(f"classes file {classes_path} not found for splits file {splits_file}")
    classes = json.loads(classes_path.read_text(encoding="utf-8"))

    ck = torch.load(run_dir / "best.pt", map_location="cpu", weights_only=True)
    if ck["classes"] != classes:
        fail(f"the class list in best.pt differs from {classes_path.name}")
    arch = ck["arch"]
    state = {k: v.detach().cpu().contiguous() for k, v in ck["model"].items()}
    head = "fc.weight" if arch == "resnet50" else "classifier.3.weight"
    if state[head].shape[0] != len(classes):
        fail(f"output layer has {state[head].shape[0]} outputs but there are {len(classes)} classes")

    out.mkdir(parents=True)
    torch.save(state, out / "weights.pt")
    (out / "classes.json").write_text(json.dumps(classes, indent=1), encoding="utf-8")
    calibration = {
        "temperature": float(thr["temperature"]),
        "threshold": float(thr["threshold"]),
        "source_run": args.run,
        "splits_file": splits_file,
        "arch": arch,
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "num_classes": len(classes),
        "target_accuracy_on_validation": thr.get("target_accuracy"),
        "best_epoch": ck.get("epoch"),
        "weights_sha256": hashlib.sha256((out / "weights.pt").read_bytes()).hexdigest(),
    }
    (out / "calibration.json").write_text(json.dumps(calibration, indent=1), encoding="utf-8")

    # the bundle must load the way the app loads it
    check = torch.load(out / "weights.pt", map_location="cpu", weights_only=True)
    assert set(check) == set(state)
    print(f"\nBundle written: {out}")
    print(f"  arch {arch}, {len(classes)} classes, splits {splits_file}, classes file {classes_path.name}")
    print(f"  temperature {calibration['temperature']:.6f}, threshold {calibration['threshold']:.6f}")
    print(f"  weights.pt {(out / 'weights.pt').stat().st_size / 2**20:.1f} MiB (state_dict only, weights_only=True loads it)")


if __name__ == "__main__":
    main()
