#!/usr/bin/env python3
r"""Measure real detector and API latency on the configured GPU.

No artificial delay is inserted. All numbers are wall-clock ``perf_counter``
measurements. This script does not change the serving checkpoint, thresholds,
dataset, or any config file; provider overrides are process-local only.

Usage:
    .\.venv\Scripts\python.exe scripts\accuracy\benchmark_latency.py
    .\.venv\Scripts\python.exe scripts\accuracy\benchmark_latency.py --out reports/accuracy/latency_benchmark.json
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent.parent
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

PY = WORKSPACE_ROOT / ".venv" / "Scripts" / "python.exe"
RUN_APP = WORKSPACE_ROOT / "scripts" / "run_app.py"
PAYLOAD = {
    "origin": {"latitude": 12.9716, "longitude": 77.5946},
    "destination": {"latitude": 12.9352, "longitude": 77.6245},
}


def _post_json(url: str, payload: Dict[str, Any], timeout: float = 180.0) -> Dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _get_json(url: str, timeout: float = 180.0) -> Dict[str, Any]:
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def benchmark_detector(image_path: Path) -> Dict[str, Any]:
    """Cold load, cold first inference, warmup, and post-warmup inference."""
    from src.detection.detector import HazardDetector

    result: Dict[str, Any] = {"image": str(image_path.relative_to(WORKSPACE_ROOT))}

    # Phase A: the real cost of loading YOLO and running the first inference
    # with NO warmup. This is the cost that used to land on the first request.
    started = time.perf_counter()
    cold_detector = HazardDetector()
    result["cold_load_ms"] = round((time.perf_counter() - started) * 1000.0, 1)

    started = time.perf_counter()
    cold = cold_detector.detect(image_path)
    result["cold_first_detect_ms"] = round((time.perf_counter() - started) * 1000.0, 1)
    result["cold_first_status"] = cold.status.value
    result["cold_first_stage_ms"] = cold.timing_ms

    # Phase B: a fresh detector instance, warmed BEFORE any user inference.
    # This is what create_server() now does at startup.
    del cold_detector
    started = time.perf_counter()
    detector = HazardDetector()
    result["warm_path_load_ms"] = round((time.perf_counter() - started) * 1000.0, 1)
    result["cold_warmup_ms"] = detector.warmup()
    result["warmup_ms"] = result["cold_warmup_ms"]  # backwards-compatible key
    warm_samples = []
    for _ in range(3):
        started = time.perf_counter()
        warm = detector.detect(image_path)
        warm_samples.append(round((time.perf_counter() - started) * 1000.0, 1))
    result["warm_detect_ms"] = warm_samples
    result["warm_detect_mean_ms"] = round(sum(warm_samples) / len(warm_samples), 1)
    result["warm_status"] = warm.status.value
    result["warm_last_stage_ms"] = warm.timing_ms
    result["device"] = detector.device
    result["checkpoint"] = str(detector.checkpoint_path)
    result["model_status"] = detector.model_status
    return result


def benchmark_server(port: int) -> Dict[str, Any]:
    """Start the real app, wait for health, then issue two /api/analyze calls."""
    env = os.environ.copy()
    # Process-local overrides: no fake route/hazard evidence, no LLM wait, no
    # token requirement. They do not edit config/app.yaml or any project file.
    env.update({
        "SAFEROUTE_ROUTING_PROVIDER": "mock",
        "SAFEROUTE_IMAGERY_SOURCE": "workspace_dashcam_v1",
        "SAFEROUTE_IMAGERY_DEMO_MODE": "0",
        "SAFEROUTE_FACILITIES_PROVIDER": "overpass",
        "SAFEROUTE_LLM_ENABLED": "0",
        "SAFEROUTE_PORT": str(port),
    })
    cmd = [str(PY), str(RUN_APP), "--no-browser", "--port", str(port)]
    base = f"http://127.0.0.1:{port}"
    started = time.perf_counter()
    proc = subprocess.Popen(
        cmd,
        cwd=str(WORKSPACE_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    health: Dict[str, Any] = {}
    startup_ms = None
    health_error = None
    deadline = started + 240.0
    while time.perf_counter() < deadline:
        if proc.poll() is not None:
            health_error = f"server exited early with code {proc.returncode}"
            break
        try:
            health = _get_json(f"{base}/api/health", timeout=5.0)
            startup_ms = round((time.perf_counter() - started) * 1000.0, 1)
            break
        except (urllib.error.URLError, TimeoutError, OSError):
            time.sleep(0.1)

    result: Dict[str, Any] = {
        "port": port,
        "startup_to_health_ms": startup_ms,
        "health_error": health_error,
        "detector_warmup_ms": health.get("detector_warmup_ms"),
        "model_status": health.get("model_status"),
        "detection_validated": health.get("detection_validated"),
        "analyze": [],
    }

    if startup_ms is not None:
        for i in (1, 2):
            t0 = time.perf_counter()
            rec = _post_json(f"{base}/api/analyze", PAYLOAD)
            client_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            result["analyze"].append({
                "request": i,
                "client_wall_ms": client_ms,
                "server_total_ms": (rec.get("timings_ms") or {}).get("total_ms"),
                "status": rec.get("status"),
                "routes": len(rec.get("routes") or []),
            })

    if proc.poll() is None:
        proc.terminate()
    try:
        output, _ = proc.communicate(timeout=10.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        output, _ = proc.communicate()
    result["server_log"] = [
        line.strip() for line in output.splitlines()
        if line.strip() and ("warmup" in line.lower() or "running" in line.lower()
                             or "listening" in line.lower())
    ]
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="reports/accuracy/latency_benchmark.json")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--image", default=None, help="image for detector benchmark")
    args = parser.parse_args()

    if not PY.is_file():
        raise SystemExit(f"Missing interpreter: {PY}")

    if args.image:
        image_path = Path(args.image)
    else:
        candidates = sorted((WORKSPACE_ROOT / "data" / "derived_2class" / "images").glob("*.jpg"))
        if not candidates:
            raise SystemExit("No derived image found; pass --image explicitly")
        image_path = candidates[0]

    report = {
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "note": "Real perf_counter measurements; no artificial delay or fabricated timing.",
        "detector_note": (
            "Detector phases share one Python process, so the CUDA context created "
            "in Phase A can speed Phase B. Use server.detector_warmup_ms for a "
            "genuinely cold-process warmup measurement."
        ),
        "server_note": (
            "Separate process. startup_to_health_ms includes imports, checkpoint "
            "load and startup warmup. Analyze requests use mock routing, no "
            "imagery and no LLM, so they measure server overhead only — not a "
            "live Mapillary route or detector inference."
        ),
        "detector": benchmark_detector(image_path),
        "server": benchmark_server(args.port),
    }

    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = WORKSPACE_ROOT / out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(report, indent=2))
    print(f"\nWrote {out_path.relative_to(WORKSPACE_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
