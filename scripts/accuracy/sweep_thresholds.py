"""Grid sweep script to evaluate PR curves and F1/F2 scores across confidence & IoU thresholds.

Evaluates on the holdout test set data/dataset_3class.yaml.
"""
from __future__ import annotations

import json
from pathlib import Path
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parents[2]

def run_sweep():
    model_path = ROOT / "models/training/saferoute-yolo11-v2/weights/best.pt"
    data_path = ROOT / "data/dataset_3class.yaml"
    model = YOLO(str(model_path))

    conf_candidates = [0.15, 0.20, 0.25, 0.30, 0.35]
    iou_candidates = [0.40, 0.45, 0.50]

    sweep_results = []

    for conf in conf_candidates:
        for iou in iou_candidates:
            print(f"Testing conf={conf}, iou={iou}...")
            metrics = model.val(
                data=str(data_path),
                split="test",
                conf=conf,
                iou=iou,
                workers=0,
                plots=False,
                verbose=False,
            )
            p = float(metrics.box.mp)
            r = float(metrics.box.mr)
            map50 = float(metrics.box.map50)
            map_all = float(metrics.box.map)

            f1 = (2 * p * r / (p + r)) if (p + r) > 0 else 0.0
            # F2-score gives 2x weight to recall: (1 + 2^2) * (P * R) / (2^2 * P + R)
            f2 = (5 * p * r / (4 * p + r)) if (4 * p + r) > 0 else 0.0

            per_class_map50 = {
                model.names[i]: float(metrics.box.maps[i]) for i in range(len(model.names))
            }

            record = {
                "conf": conf,
                "iou": iou,
                "precision": round(p, 4),
                "recall": round(r, 4),
                "f1": round(f1, 4),
                "f2": round(f2, 4),
                "map50": round(map50, 4),
                "map50_95": round(map_all, 4),
                "per_class_map50": per_class_map50,
            }
            sweep_results.append(record)
            print(f" -> P={p:.3f}, R={r:.3f}, F1={f1:.3f}, F2={f2:.3f}, mAP50={map50:.3f}")

    # Sort by F2 (recall-weighted) and F1
    sweep_results.sort(key=lambda x: (x["f2"], x["f1"]), reverse=True)

    output_path = ROOT / "reports/accuracy/threshold_sweep_results.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(sweep_results, indent=2), encoding="utf-8")
    print(f"\n[BEST OPERATING POINT FOR RECALL (F2)]: conf={sweep_results[0]['conf']}, iou={sweep_results[0]['iou']} (F2={sweep_results[0]['f2']}, F1={sweep_results[0]['f1']}, Recall={sweep_results[0]['recall']})")

if __name__ == "__main__":
    run_sweep()
