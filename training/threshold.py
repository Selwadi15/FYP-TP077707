"""Choose the "unconfirmed" threshold on the VALIDATION split, then apply it once to test. Run: python training/threshold.py --run <run>
Method (at least 95% accuracy on confirmed results): fit the temperature on validation (same
function as evaluate.py); for each validation confidence t take the coverage and accuracy of photos at or above t;
the threshold is the LOWEST t whose accuracy is at least 0.95. Test numbers are reported only and never change it.
Output in results/runs/<run>/: threshold_curve.csv and .png (validation only) and threshold.json. It refuses to run if
threshold.json exists, so the threshold cannot be re-chosen after seeing test.
"""

import argparse
import json
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import torch
from scipy.special import log_softmax

import common
import evaluate

SEED = 42


def accuracy_coverage_curve(conf, correct):
    """One row per distinct confidence value t: coverage and accuracy of the photos with confidence >= t."""
    order = np.argsort(-conf, kind="stable")
    sc, cc = conf[order], correct[order]
    n = np.arange(1, len(sc) + 1)
    cum = np.cumsum(cc)
    last_of_tie = np.append(sc[:-1] != sc[1:], True)            # take the full group of equal confidences
    curve = pd.DataFrame({
        "threshold": sc[last_of_tie],
        "coverage": n[last_of_tie] / len(sc),
        "accuracy_confirmed": cum[last_of_tie] / n[last_of_tie],
        "n_confirmed": n[last_of_tie],
        "n_correct": cum[last_of_tie],
    })
    return curve.sort_values("threshold").reset_index(drop=True)


def curve_plot(curve, chosen, target, path, run):
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(12, 4.8), facecolor="white")
    a1.plot(curve["coverage"], curve["accuracy_confirmed"], color="#4c78a8", lw=1.5)
    a1.axhline(target, color="red", ls="--", lw=1, label=f"target {target:.0%}")
    if chosen is not None:
        a1.plot(chosen["coverage"], chosen["accuracy_confirmed"], "o", color="black",
                label=f"chosen: threshold {chosen['threshold']:.3f}")
    a1.set_xlabel("coverage (share of photos confirmed)")
    a1.set_ylabel("accuracy among confirmed photos")
    a1.set_xlim(0, 1.0)
    a1.set_title("Accuracy against coverage")
    a1.legend(loc="lower left")
    a2.plot(curve["threshold"], curve["accuracy_confirmed"], color="#4c78a8", label="accuracy among confirmed")
    a2.plot(curve["threshold"], curve["coverage"], color="#f58518", label="coverage")
    a2.axhline(target, color="red", ls="--", lw=1)
    if chosen is not None:
        a2.axvline(chosen["threshold"], color="black", ls=":", lw=1)
    a2.set_xlabel("calibrated confidence threshold")
    a2.set_ylim(0, 1.02)
    a2.set_title("Both against the threshold")
    a2.legend(loc="center left")
    fig.suptitle(f"{run}: validation split only", fontsize=12)
    fig.tight_layout()
    fig.savefig(path, dpi=150, facecolor="white")
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", default="r50_ft_s42")
    ap.add_argument("--target", type=float, default=0.95, help="minimum accuracy among confirmed photos")
    ap.add_argument("--splits", default=None,
                    help="splits file, relative to the project root. Default: the one named in the run's config.json")
    args = ap.parse_args()

    run_dir = common.RUNS_DIR / args.run
    json_path = run_dir / "threshold.json"
    if json_path.exists():
        sys.exit(f"{json_path} already exists. The threshold is chosen once on validation and applied to test once.")
    splits_path = common.splits_for_runs([args.run], args.splits)
    common.check_run_splits(run_dir, splits_path)

    device = torch.device("cuda")
    common.set_seed(SEED)
    classes = common.get_classes(splits_path)
    df = common.load_frame(splits=("val", "test"), splits_path=splits_path)
    print(f"Splits file: {common.splits_label(splits_path)}")
    is_val, is_test = (df["split"] == "val").values, (df["split"] == "test").values
    print(f"Seed {SEED}. Run {args.run}. Validation {is_val.sum()} photos, test {is_test.sum()} photos.")

    ck = torch.load(run_dir / "best.pt", map_location="cpu", weights_only=False)
    assert ck["classes"] == classes
    model = common.build_model(ck["arch"], len(classes), pretrained=False)
    model.load_state_dict(ck["model"])
    model = model.to(device)
    loader = common.make_loader(df, common.eval_transform(), 64, shuffle=False, num_workers=4)
    logits = evaluate.get_logits(model, loader, device).astype(np.float64)
    y = df["label"].astype(int).values
    val_logits, val_y = logits[is_val], y[is_val]
    test_logits, test_y = logits[is_test], y[is_test]

    # temperature from validation only
    T = evaluate.fit_temperature(val_logits, val_y)
    saved = run_dir / "test_metrics.json"
    if saved.exists():
        T_saved = json.loads(saved.read_text(encoding="utf-8"))["temperature"]
        print(f"Temperature {T:.4f} (evaluate.py saved {T_saved:.4f}{'' if abs(T - T_saved) < 1e-3 else ', DIFFERENT'})")
    else:
        print(f"Temperature {T:.4f}")

    def calibrated(z):
        p = np.exp(log_softmax(z / T, axis=1))
        return p.max(axis=1), p.argmax(axis=1)

    val_conf, val_pred = calibrated(val_logits)
    val_correct = (val_pred == val_y).astype(float)
    curve = accuracy_coverage_curve(val_conf, val_correct)
    curve.to_csv(run_dir / "threshold_curve.csv", index=False)

    ok = curve[curve["accuracy_confirmed"] >= args.target]
    if ok.empty:
        curve_plot(curve, None, args.target, run_dir / "threshold_curve.png", args.run)
        sys.exit(f"No threshold reaches {args.target:.0%} accuracy on validation (best {curve['accuracy_confirmed'].max():.4f}). "
                 "Test was not touched.")
    chosen = ok.iloc[0]                                   # lowest threshold = highest coverage
    t = float(chosen["threshold"])
    curve_plot(curve, chosen, args.target, run_dir / "threshold_curve.png", args.run)
    print(f"\nValidation: lowest threshold with accuracy >= {args.target:.0%} is {t:.6f}")
    print(f"  coverage {chosen['coverage']:.4f}, accuracy among confirmed {chosen['accuracy_confirmed']:.4f}, "
          f"{int(chosen['n_confirmed'])} of {len(val_y)} photos confirmed")
    print(f"  (all validation photos confirmed would give accuracy {val_correct.mean():.4f})")

    # apply once to test
    test_conf, test_pred = calibrated(test_logits)
    confirmed = test_conf >= t
    correct = test_pred == test_y
    n_conf = int(confirmed.sum())
    result = {
        "run": args.run, "splits": common.splits_label(splits_path), "temperature": T, "target_accuracy": args.target, "seed": SEED,
        "threshold": t,
        "validation": {"photos": int(len(val_y)), "coverage": float(chosen["coverage"]),
                       "accuracy_confirmed": float(chosen["accuracy_confirmed"]),
                       "n_confirmed": int(chosen["n_confirmed"])},
        "test": {"photos": int(len(test_y)), "n_confirmed": n_conf, "n_unconfirmed": int(len(test_y) - n_conf),
                 "coverage": n_conf / len(test_y),
                 "accuracy_confirmed": float(correct[confirmed].mean()) if n_conf else None,
                 "accuracy_all_photos": float(correct.mean())},
    }
    rows = []
    for i, c in enumerate(classes):
        m = confirmed & (test_pred == i)
        k = int(m.sum())
        right = int((m & correct).sum())
        rows.append({"species": c, "confirmed_predictions": k, "correct": right,
                     "precision": (right / k) if k else None})
    result["per_species_test"] = rows
    json_path.write_text(json.dumps(result, indent=1), encoding="utf-8")

    r = result["test"]
    print(f"\nTest, threshold fixed at {t:.6f} (applied once):")
    print(f"  accuracy among confirmed {r['accuracy_confirmed']:.4f}, coverage {r['coverage']:.4f}, "
          f"confirmed {r['n_confirmed']}, unconfirmed {r['n_unconfirmed']} of {r['photos']}")
    print(f"  (accuracy over all test photos with no threshold: {r['accuracy_all_photos']:.4f})")
    print(f"\n  {'species':<30} {'confirmed':>9} {'correct':>8} {'precision':>10}")
    for row in rows:
        p = "n/a" if row["precision"] is None else f"{row['precision']:.3f}"
        print(f"  {row['species']:<30} {row['confirmed_predictions']:>9} {row['correct']:>8} {p:>10}")
    print(f"\nSaved threshold_curve.csv, threshold_curve.png and threshold.json in {run_dir}")


if __name__ == "__main__":
    main()
