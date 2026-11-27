#!/usr/bin/env python3
"""Train a leakage-controlled YOLO11 accuracy candidate on the local GPU.

Read-only with respect to: originals, data/splits, data/splits_v2, serving
checkpoint, config/detection.yaml, risk formula and severity thresholds.

Usage:
    .\\.venv\\Scripts\\python.exe scripts\\accuracy\\train_clean_candidate.py config/training_v4_clean.yaml
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Ensure Ultralytics config is writable within the workspace root
os.environ.setdefault("YOLO_CONFIG_DIR", str(ROOT / "Ultralytics"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def inside(path: Path, label: str) -> Path:
    resolved = path.resolve()
    try:
        resolved.relative_to(ROOT.resolve())
    except ValueError:
        raise RuntimeError(f"Rule 1 violation: {label} outside workspace: {resolved}")
    return resolved


class Tee:
    def __init__(self, stream, path: Path):
        self.stream = stream
        self.file = path.open("a", encoding="utf-8")

    def write(self, data: str) -> None:
        self.stream.write(data)
        self.stream.flush()
        self.file.write(data)
        self.file.flush()

    def flush(self) -> None:
        self.stream.flush()
        self.file.flush()


def git_commit() -> str:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(ROOT), capture_output=True, text=True, check=True
        )
        return result.stdout.strip()
    except Exception as exc:  # noqa: BLE001 - provenance, not a control path
        return f"UNKNOWN: {exc}"


def main(argv=None) -> int:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("config", help="config/training_*.yaml")
    parser.add_argument("--resume", default=None, help="path to a previously saved last.pt")
    parsed = parser.parse_args(argv)
    config_path = inside(ROOT / parsed.config, "training config")
    if not config_path.is_file():
        raise SystemExit(f"training config not found: {config_path}")
    resume_path = inside(ROOT / parsed.resume, "resume checkpoint") if parsed.resume else None
    if resume_path is not None and not resume_path.is_file():
        raise SystemExit(f"resume checkpoint not found: {resume_path}")

    import yaml

    cfg = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    dataset_path = inside(ROOT / cfg["dataset"]["config_path"], "dataset config")
    dataset_cfg = yaml.safe_load(dataset_path.read_text(encoding="utf-8")) or {}
    pretrained = inside(ROOT / cfg["model"]["pretrained_weights"], "pretrained weights")

    log_dir = inside(ROOT / cfg["paths"]["log_dir"], "log directory")
    log_dir.mkdir(parents=True, exist_ok=True)
    result_path = inside(ROOT / cfg["paths"]["run_record"], "run record")
    result_path.parent.mkdir(parents=True, exist_ok=True)

    tee = Tee(sys.stdout, log_dir / "train.log")
    sys.stdout = tee
    sys.stderr = tee

    os.chdir(ROOT)  # dataset YAML paths are workspace-relative

    print("=" * 72)
    print("SafeRoute AI — leakage-controlled accuracy training")
    print(f"utc_start={datetime.now(timezone.utc).isoformat()} git={git_commit()}")
    print("=" * 72)

    split_paths = {n: inside(ROOT / dataset_cfg[n], f"{n} split") for n in ("train", "val", "test")}
    split_stems = {
        n: {Path(line).stem for line in p.read_text(encoding="utf-8").splitlines() if line.strip()}
        for n, p in split_paths.items()
    }
    for a, b in (("train", "val"), ("train", "test"), ("val", "test")):
        overlap = split_stems[a] & split_stems[b]
        if overlap:
            raise RuntimeError(f"split leakage {a}/{b}: {sorted(overlap)[:5]}")
    print(f"[VERIFIED] clean splits: " + ", ".join(f"{n}={len(split_stems[n])}" for n in ("train", "val", "test")))

    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA unavailable; this run must use the GPU (Rule 16)")
    device_id = int(cfg["hyperparameters"]["device"])
    device_name = torch.cuda.get_device_name(device_id)
    free_vram, total_vram = torch.cuda.mem_get_info(device_id)
    print(f"[VERIFIED] GPU={device_name} free={free_vram / 1024**3:.2f}GiB total={total_vram / 1024**3:.2f}GiB")
    print(f"[VERIFIED] torch={torch.__version__} cuda={torch.version.cuda} platform={platform.platform()}")

    artifact_hashes = {
        "training_config": sha256(config_path),
        "dataset_yaml": sha256(dataset_path),
        "pretrained_weights": sha256(pretrained),
        **{f"{n}_split": sha256(p) for n, p in split_paths.items()},
    }
    hp = cfg["hyperparameters"]
    aug = hp.get("augmentation", {})
    project = inside(ROOT / cfg["paths"]["project"], "project output")
    record = {
        "phase": cfg["experiment"].get("phase_id", "ACCURACY"),
        "experiment": cfg["experiment"]["name"],
        "model_version": cfg["experiment"]["model_version"],
        "git_commit": git_commit(),
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "resumed_from": str(resume_path.relative_to(ROOT)) if resume_path else None,
        "resumed_from_sha256": sha256(resume_path) if resume_path else None,
        "interruption_note": (
            "Initial run was terminated by an environment restart after epoch 12; "
            "this run resumes from its last.pt with the arguments frozen in args.yaml."
            if resume_path else None
        ),
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "torch": torch.__version__,
            "cuda": torch.version.cuda,
            "gpu": device_name,
            "gpu_vram_total_mb": round(total_vram / 1024**2, 2),
            "gpu_vram_free_start_mb": round(free_vram / 1024**2, 2),
        },
        "artifact_hashes": artifact_hashes,
        "split_counts": {n: len(v) for n, v in split_stems.items()},
        "split_isolation": {
            f"{a}_vs_{b}": len(split_stems[a] & split_stems[b])
            for a, b in (("train", "val"), ("train", "test"), ("val", "test"))
        },
        "hyperparameters": hp,
        "output": {"project": str(project.relative_to(ROOT)), "name": cfg["paths"]["name"]},
        "guardrails": {
            "serving_checkpoint_modified": False,
            "detection_config_modified": False,
            "original_dataset_modified": False,
            "risk_formula_modified": False,
        },
    }

    started = time.perf_counter()
    status = "FAILED"
    error = None
    try:
        from ultralytics import YOLO

        train_kwargs = dict(
            data=str(dataset_path),
            epochs=hp["epochs"],
            imgsz=hp["imgsz"],
            batch=hp["batch"],
            patience=hp["patience"],
            optimizer=hp["optimizer"],
            lr0=hp["lr0"],
            lrf=hp["lrf"],
            momentum=hp["momentum"],
            weight_decay=hp["weight_decay"],
            warmup_epochs=hp["warmup_epochs"],
            warmup_momentum=hp["warmup_momentum"],
            warmup_bias_lr=hp["warmup_bias_lr"],
            box=hp["box"],
            cls=hp["cls"],
            dfl=hp["dfl"],
            amp=hp["amp"],
            seed=hp["seed"],
            deterministic=hp["deterministic"],
            workers=hp["workers"],
            device=device_id,
            cos_lr=hp["cos_lr"],
            mosaic=aug.get("mosaic", 1.0),
            mixup=aug.get("mixup", 0.0),
            hsv_h=aug.get("hsv_h", 0.015),
            hsv_s=aug.get("hsv_s", 0.7),
            hsv_v=aug.get("hsv_v", 0.4),
            degrees=aug.get("degrees", 0.0),
            translate=aug.get("translate", 0.1),
            scale=aug.get("scale", 0.5),
            shear=aug.get("shear", 0.0),
            perspective=aug.get("perspective", 0.0),
            fliplr=aug.get("fliplr", 0.5),
            flipud=aug.get("flipud", 0.0),
            close_mosaic=aug.get("close_mosaic", 10),
            save_period=cfg["paths"].get("save_period", 10),
            project=str(project),
            name=cfg["paths"]["name"],
            exist_ok=True,
            val=True,
            plots=True,
            save=True,
        )
        if resume_path is not None:
            print(f"[RESUME] continuing from {resume_path.relative_to(ROOT)} (original args are in args.yaml)")
            model = YOLO(str(resume_path))
            results = model.train(resume=True)
        else:
            model = YOLO(str(pretrained))
            results = model.train(**train_kwargs)
        status = "COMPLETED"
        best = getattr(model, "ckpt_path", None)
        record["best_checkpoint"] = str(Path(best).relative_to(ROOT)) if best else None
        if best:
            record["best_checkpoint_sha256"] = sha256(Path(best))
        record["final_val_metrics"] = {
            k: float(results.results_dict.get(k, 0.0)) if hasattr(results, "results_dict") else None
            for k in ("metrics/precision(B)", "metrics/recall(B)", "metrics/mAP50(B)", "metrics/mAP50-95(B)")
        }
    except Exception as exc:  # noqa: BLE001 - record the real failure, do not hide it
        error = f"{type(exc).__name__}: {exc}"
        print(f"[FAILED] {error}")
    finally:
        record["status"] = status
        record["error"] = error
        record["finished_utc"] = datetime.now(timezone.utc).isoformat()
        record["elapsed_seconds"] = round(time.perf_counter() - started, 2)
        result_path.write_text(json.dumps(record, indent=2), encoding="utf-8")
        print(f"[RECORD] {result_path.relative_to(ROOT)} status={status} elapsed={record['elapsed_seconds']}s")
    return 0 if status == "COMPLETED" else 3


if __name__ == "__main__":
    raise SystemExit(main())
