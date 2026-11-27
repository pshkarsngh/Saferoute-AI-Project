#!/usr/bin/env python3
"""Evaluate ANY checkpoint on the leakage-controlled clean holdout.

This is a parameterized version of ``scripts/audit/phase24f_clean_holdout.py``:
the scoring code is imported from the audited Phase 24E/24F modules, so metrics
are directly comparable with the historical v1/v2 numbers. This script performs
NO training and writes NO checkpoint/config/dataset changes.

Scopes
------
``full``      all derived images whose stems are in the ORIGINAL val/test splits
              (601 images with derived two-class labels). Unseen by v1, v2 and v4.
``v3_unseen`` the 40 of those images that are in derived ``val``; the only ones
              the v3 candidate never trained on. Use for v3 comparisons.

Usage:
    .\\.venv\\Scripts\\python.exe scripts\\accuracy\\evaluate_clean_holdout.py \
        --checkpoint models/training/_tmp_v4_clean/candidate_v4/weights/best.pt \
        --tag v4 --scope full --device cuda
"""

from __future__ import annotations

import argparse
import csv
import json
import platform
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts" / "audit"))
import phase24e_real_image_detection as p24e  # noqa: E402
import phase24f_confidence_sweep as p24f  # noqa: E402

OUT_DIR = ROOT / "reports" / "accuracy"
LABELS_DIR = ROOT / "data" / "derived_2class" / "labels"
DERIVED_SPLITS = ROOT / "data" / "splits_v2"
ORIGINAL_SPLITS = ROOT / "data" / "splits"
CONFIG_FLOOR = 0.05
MATCH_IOU = 0.5
GRID = [round(0.05 + 0.05 * i, 2) for i in range(18)]
CLS_INV = {v: k for k, v in p24f.CLASS_NAMES.items()}


def stems_of(path: Path) -> set:
    return {Path(line.strip()).stem for line in path.read_text(encoding="utf-8").splitlines() if line.strip()}


def derived_entries() -> List[str]:
    out: List[str] = []
    for name in ("train", "val", "test"):
        out.extend(
            line.strip()
            for line in (DERIVED_SPLITS / f"{name}.txt").read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
    return out


def select_images(scope: str) -> List[Path]:
    unseen = stems_of(ORIGINAL_SPLITS / "val.txt") | stems_of(ORIGINAL_SPLITS / "test.txt")
    derived_val = stems_of(DERIVED_SPLITS / "val.txt")
    paths: List[Path] = []
    for entry in derived_entries():
        stem = Path(entry).stem
        if stem not in unseen:
            continue
        if scope == "v3_unseen" and stem not in derived_val:
            continue
        path = ROOT / entry
        if not path.is_file() or not (LABELS_DIR / f"{stem}.txt").is_file():
            continue
        paths.append(path)
    return sorted(paths, key=lambda p: p.stem)


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--checkpoint", required=True)
    ap.add_argument("--tag", required=True, help="short label used in the report filename")
    ap.add_argument("--scope", choices=["full", "v3_unseen"], default="full")
    ap.add_argument("--device", default="auto", choices=["auto", "cpu", "cuda"])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--no-per-image", action="store_true")
    args = ap.parse_args(argv)

    checkpoint = Path(args.checkpoint)
    if not checkpoint.is_absolute():
        checkpoint = ROOT / checkpoint
    try:
        checkpoint.resolve().relative_to(ROOT.resolve())
    except ValueError:
        raise SystemExit(f"Rule 1 violation: checkpoint outside workspace: {checkpoint}")
    if not checkpoint.is_file():
        raise SystemExit(f"checkpoint not found: {checkpoint}")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    ckpt_before = p24e.sha256_file(checkpoint)
    images = select_images(args.scope)
    if args.limit > 0:
        images = images[: args.limit]
    if not images:
        raise SystemExit("no images selected; check scope and dataset paths")
    label_files = [LABELS_DIR / f"{p.stem}.txt" for p in images]
    merkle_before = p24e.merkle_of_files(label_files)

    device, device_reason = p24e.select_device(args.device)
    print(f"[ACCURACY-EVAL] tag={args.tag} scope={args.scope} images={len(images)} device={device} ({device_reason})")

    from src.detection.detector import HazardDetector

    detector = HazardDetector(checkpoint_path=str(checkpoint), device=device)
    print(f"  detector_status={getattr(detector, 'model_status', '?')} imgsz={detector.imgsz} "
          f"iou={detector.iou_threshold} max_det={detector.max_det} conf_floor={CONFIG_FLOOR}")

    import cv2

    preds_by_image: Dict[str, List[Dict[str, Any]]] = {}
    gt_by_image: Dict[str, List[Dict[str, Any]]] = {}
    for idx, path in enumerate(images, start=1):
        stem = path.stem
        img = cv2.imread(str(path))
        if img is None:
            raise RuntimeError(f"cannot read {path}")
        h, w = img.shape[:2]
        gt_by_image[stem] = p24e.load_gt_boxes(LABELS_DIR / f"{stem}.txt", w, h)
        result = detector.detect(str(path), image_id=stem, conf=CONFIG_FLOOR)
        preds_by_image[stem] = [
            {"cls": CLS_INV[d.hazard_class], "conf": float(d.confidence),
             "bbox": [float(v) for v in d.bbox_xyxy]}
            for d in result.detections if d.hazard_class in CLS_INV
        ]
        if idx % 100 == 0 or idx == len(images):
            print(f"    processed {idx}/{len(images)} ...")

    image_ids = [p.stem for p in images]
    sweep: List[Dict[str, Any]] = []
    for threshold in GRID:
        agg = p24f.aggregate(preds_by_image, gt_by_image, {0: threshold, 1: threshold}, MATCH_IOU, image_ids)
        agg["threshold"] = threshold
        sweep.append(agg)

    at_conf = next(row for row in sweep if abs(row["threshold"] - 0.25) < 1e-9)
    ckpt_after = p24e.sha256_file(checkpoint)
    merkle_after = p24e.merkle_of_files(label_files)

    gt_counts = {
        name: sum(1 for boxes in gt_by_image.values() for box in boxes if box["cls"] == cid)
        for cid, name in p24f.CLASS_NAMES.items()
    }
    background = sum(1 for boxes in gt_by_image.values() if not boxes)
    smoke_marker = None
    for parent in (checkpoint.parent, checkpoint.parent.parent):
        for name in ("P0_SMOKE_SUBSTITUTE.json", "P0_SMOKE_MODEL.json"):
            if (parent / name).is_file():
                smoke_marker = (parent / name).relative_to(ROOT).as_posix()

    record: Dict[str, Any] = {
        "phase": "ACCURACY-CLEAN-EVAL",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "tag": args.tag,
        "mode": "evaluation-only (application detector, leakage-controlled holdout)",
        "checkpoint": {
            "path": checkpoint.relative_to(ROOT).as_posix(),
            "sha256_before": ckpt_before,
            "sha256_after": ckpt_after,
            "bytes": checkpoint.stat().st_size,
            "smoke_marker": smoke_marker,
            "is_smoke_substitute": smoke_marker is not None,
            "model_status": getattr(detector, "model_status", None),
            "detection_validated": getattr(detector, "detection_validated", None),
        },
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "numpy": np.__version__,
            "detector_version": getattr(detector, "detector_version", None),
            "device": str(device),
            "device_reason": device_reason,
        },
        "scope": {
            "name": args.scope,
            "definition": (
                "derived images whose stems are in ORIGINAL val/test"
                if args.scope == "full"
                else "subset of the above that is in derived val (unseen by v3 candidate)"
            ),
            "images": len(images),
            "gt_boxes_total": sum(gt_counts.values()),
            "gt_by_class": gt_counts,
            "background_only_images": background,
            "original_split_hashes": {
                n: p24e.sha256_file(ORIGINAL_SPLITS / f"{n}.txt") for n in ("train", "val", "test")
            },
        },
        "application_detector": {
            "module": "src.detection.detector.HazardDetector",
            "imgsz": detector.imgsz,
            "iou_nms": detector.iou_threshold,
            "max_det": detector.max_det,
            "conf_floor": CONFIG_FLOOR,
            "match_iou": MATCH_IOU,
            "source": "config/detection.yaml (unchanged by this evaluation)",
        },
        "global_sweep": sweep,
        "at_configured_conf_0_25": at_conf,
        "integrity": {
            "checkpoint_sha256_unchanged": ckpt_before == ckpt_after,
            "labels_merkle_before": merkle_before,
            "labels_merkle_after": merkle_after,
            "content_unchanged": ckpt_before == ckpt_after and merkle_before == merkle_after,
        },
        "limitations": [
            "Same-source internal holdout; not an independent licensed dataset.",
            "Only pothole and crack are scored; unsupported classes are excluded, not relabelled.",
            "No route ground truth exists; FP/km is not measured.",
        ],
    }
    if not args.no_per_image:
        record["per_image"] = [
            {
                "image_id": stem,
                "gt": {name: sum(1 for b in gt_by_image[stem] if b["cls"] == cid)
                       for cid, name in p24f.CLASS_NAMES.items()},
                "candidates": [
                    {"class": p24f.CLASS_NAMES[p["cls"]], "confidence": round(p["conf"], 4)}
                    for p in preds_by_image[stem]
                ],
            }
            for stem in image_ids
        ]

    out_json = OUT_DIR / f"{args.tag}_{args.scope}_clean_holdout.json"
    out_csv = OUT_DIR / f"{args.tag}_{args.scope}_operating_points.csv"
    out_json.write_text(json.dumps(record, indent=2), encoding="utf-8")
    with out_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["threshold", "overall_tp", "overall_fp", "overall_fn", "overall_p", "overall_r", "overall_f1",
                         "pothole_tp", "pothole_fp", "pothole_fn", "pothole_p", "pothole_r", "pothole_f1",
                         "crack_tp", "crack_fp", "crack_fn", "crack_p", "crack_r", "crack_f1"])
        for row in sweep:
            writer.writerow([row["threshold"], row["overall"]["tp"], row["overall"]["fp"], row["overall"]["fn"],
                             row["overall"]["precision"], row["overall"]["recall"], row["overall"]["f1"],
                             row["pothole"]["tp"], row["pothole"]["fp"], row["pothole"]["fn"],
                             row["pothole"]["precision"], row["pothole"]["recall"], row["pothole"]["f1"],
                             row["crack"]["tp"], row["crack"]["fp"], row["crack"]["fn"],
                             row["crack"]["precision"], row["crack"]["recall"], row["crack"]["f1"]])

    overall = at_conf["overall"]
    print(f"\n[{args.tag}/{args.scope}] images={len(images)} P={overall['precision']:.3f} "
          f"R={overall['recall']:.3f} F1={overall['f1']:.3f} "
          f"(TP={overall['tp']} FP={overall['fp']} FN={overall['fn']})")
    bg = at_conf.get("background_only", {})
    if bg:
        print(f"  background clean rate={bg.get('clean_rate')} ({bg.get('images_clean')}/{bg.get('images')})")
    print(f"  integrity={record['integrity']['content_unchanged']} elapsed={time.perf_counter() - t0:.1f}s")
    print(f"  wrote {out_json.relative_to(ROOT)}")
    return 0 if record["integrity"]["content_unchanged"] else 4


if __name__ == "__main__":
    raise SystemExit(main())
