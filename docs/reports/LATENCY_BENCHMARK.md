# SafeRoute AI — measured startup and inference latency

> **Status: MEASURED.** All numbers come from `perf_counter` wall-clock calls in
> `scripts/accuracy/benchmark_latency.py`. No artificial delay was added and no
> timing was estimated. Raw evidence: `reports/accuracy/latency_benchmark.json`
> (generated `2026-11-27T18:33:53Z`, GPU `RTX 5050 Laptop GPU`, CUDA 13.0).

## 1. What was changed

`HazardDetector.warmup()` now runs one real YOLO/CUDA inference at server
startup. `create_server()` calls it only when the app creates its own production
pipeline; injected test detectors are untouched. The measured duration is
disclosed as `detector_warmup_ms` in both `/api/health` and `/api/config`.

This moves the one-time CUDA/kernel initialization out of the first user
request. It does **not** change thresholds, detections, dataset, or serving
checkpoint.

## 2. Detector timings (current serving SMOKE_SUBSTITUTE)

| Measurement | Real elapsed |
|---|---:|
| Cold `HazardDetector()` load | 5101.9 ms |
| Cold first `detect()` with no warmup | 4966.1 ms |
| └ inference stage within that call | 4957.7 ms |
| └ OpenCV preprocess stage | 0.7 ms |
| Warmed `detect()`, mean of 3 | **40.3 ms** |
| └ last warmed inference stage | 27.1 ms |
| └ last warmed OpenCV preprocess stage | 0.4 ms |

Interpretation: the dominant cold cost is YOLO/CUDA inference initialization,
not OpenCV preprocessing. After warmup, the same image takes about **40 ms**
end to end through validation, OpenCV letterbox preprocessing, YOLO inference,
and box rescaling.

## 3. Server timings (cold process)

| Measurement | Real elapsed |
|---|---:|
| Process start → successful `/api/health` | 10613.1 ms |
| `[warmup] detector ready` (reported by health) | 4954.4 ms |
| First `/api/analyze` client wall time | 26.4 ms |
| └ server `timings_ms.total_ms` | 6.9 ms |
| Second `/api/analyze` client wall time | 20.2 ms |
| └ server `timings_ms.total_ms` | 6.7 ms |

The startup figure includes Python imports, YOLO checkpoint load and the real
warmup. The first request after startup did **not** pay the ~4.95 s warmup cost.

## 4. Honest scope of the `/api/analyze` numbers

The benchmark launches the real server but sets process-local provider overrides:
mock routing, no Mapillary token/imagery, and LLM disabled. The two analyze
requests therefore measure **server/dispatch overhead**, not a live geocoded,
image-backed route assessment. No sample imagery or fabricated hazard is used,
and `recommendation` remains suppressed because `detection_validated=false`.

The detector timings in §2 are the evidence for real YOLO + OpenCV inference
speed; the request timings in §3 are the evidence that startup warmup removes
cold initialization from the first request. A live Mapillary/route timing would
also include network and provider latency and was not measured here.

## 5. Limitations

* Only one image and three warmed samples were used; this is a bounded smoke
  benchmark, not a load/soak test.
* The benchmark used the current serving **SMOKE_SUBSTITUTE** checkpoint, not a
  promoted candidate. Candidate accuracy evidence is in
  `docs/reports/ACCURACY_V4_RESULTS.md` and `ACCURACY_V5_RESULTS.md`.
* Release Gates 2–7 in `docs/validation/ACCEPTANCE_CHECKLIST.md` remain blocked;
  latency improvement does not imply validation or production readiness.
