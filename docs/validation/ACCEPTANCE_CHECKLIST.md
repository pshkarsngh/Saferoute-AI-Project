# SafeRoute AI — Validation Acceptance Checklist

> **Status: BLOCKED.** This document is a **procedure**, not evidence. No independent
> dataset, genuine model checkpoint, named reviewers, or route ground truth are present
> in the workspace at the time of writing. Do not mark a gate complete without an
> artifact path and a recorded command output (Rules 14 and 20).

## Governing constraints

- Only pothole and crack are supported detector classes (Rule 5).
- Only `DeterministicRiskEngine` produces safety scores; the LLM never does (Rules 7, 12).
- Missing, stale, inaccessible, demo, or insufficient evidence is never "safe" (Rule 9).
- Original datasets are never relabelled or modified (Rule 15).
- No downloads, installs, training, dataset edits, or commits without explicit approval (Rule 19).
- The protected risk formula, thresholds, and protected file hashes are never changed to improve a result.
- Never fabricate weights, licences, annotations, reviewers, ground truth, tests, or metrics.

## Gate 0 — Required inputs

| Resource | Required location | Acceptance evidence | Current state |
|---|---|---|---|
| Genuine v2 checkpoint | `models/training/saferoute-yolo11-v2/weights/best.pt` | SHA-256 `B6354A562FDAF4B0A1498FDE2976930A94EAC8184083D0DD30342205DF8800BA`, or a documented new verified identity | **Absent** — file is a P0 smoke substitute (`19619F99…916D0`) |
| Independent images + labels | `data/independent/` with `dataset.yaml` | Licence/permission evidence, ≥12 verified capture sessions, no leakage against the reference corpus | **Absent** |
| Source approval | `docs/datasets/sources.yaml` | Human licence decision; `approved_count >= 1` and `acquisition_allowed: true` | **Absent** — currently `approved_count: 0` |
| Human review | `docs/datasets/templates/annotation_review.csv`, `adjudication.csv` | Two distinct reviewers plus adjudicator per image | **Absent** |
| Route ground truth | `data/ground_truth/` | Documented schema for distances and hazard locations used by replay/FP-per-km | **Absent** |

## Gate 1 — Environment

```powershell
.\.venv\Scripts\python.exe -c "import torch; print(torch.__version__, hasattr(torch, '_utils'))"
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

Record the exact test count and result. A first-run Torch DLL error (`WinError 4551` on
`shm.dll`) was observed once in this workspace and disappeared on rerun; rerun before
trusting a failure. Baseline at the time of writing: **469 tests, OK**. Latest run
after the accuracy, warmup and 120-epoch candidate additions: **478 tests, OK** (evidence row 1).

## Gate 2 — Dataset governance

```powershell
.\.venv\Scripts\python.exe scripts/phase43/audit_sources.py
.\.venv\Scripts\python.exe scripts/phase43/build_reference_registry.py
.\.venv\Scripts\python.exe scripts/phase43/preflight_dataset.py
.\.venv\Scripts\python.exe scripts/phase43/freeze_dataset.py
```

Required: a human-approved source, a **verified** session registry (filename-date proxy
is not sufficient), preflight `PASS` or `CONDITIONAL`, and a freeze manifest. `FAIL` or
`NOT_ASSESSED` blocks the release. Do not rewrite recorded provenance to force a pass.

## Gate 3 — Annotation quality

- Every image has two independent reviews plus adjudication.
- Empty label files are valid negatives only when verified as such.
- Same-person A/B review, undocumented images, and exact matches to the reference
  corpus are rejected by `tests/unit/test_phase43_governance.py`.

## Gate 4 — Model identity

`src.detection.model_identity.resolve_configured_identity()` must report
`VERIFIED_MODEL` with `validated=true`. `SMOKE_SUBSTITUTE`, `UNVERIFIED_MODEL`, and
`MODEL_UNAVAILABLE` all suppress recommendations. Do not rename a smoke checkpoint to
claim v2.

## Gate 5 — Independent evaluation

```powershell
.\.venv\Scripts\python.exe scripts/evaluate_independent.py `
  --dataset data/independent/dataset.yaml --split test `
  --output reports/independent_evaluation_final.json
```

- Stage A: official Ultralytics validator.
- Stage B: production pipeline (`preprocess-v1` → serving checkpoint → normalized boxes).
- Stage B is authoritative; `src/evaluation/artifact_audit.py` always returns
  `NOT_ASSESSED` and must never be cited as a detector result.
- Record mAP50/mAP50-95, micro precision/recall/F1 at conf `0.25`, Wilson intervals,
  and FP/km **only** when verified ground truth exists.
- Agree and write down numeric acceptance thresholds **before** running (Rule 14).
- Leakage audit must be clear; a contaminated or same-source test split is not evidence.

## Gate 6 — Runtime honesty

- `/api/health` and `/api/config` report `detection_validated=true`.
- Recommendations appear only when the comparability gate permits them; tied scores,
  stale/demo imagery, insufficient assessed length, or an unvalidated detector keep
  `recommendation=null`.
- Failures and provider limitations remain disclosed; no synthetic routes, hazards, or
  facility counts.
- Re-run the full suite after any code change.

## Gate 7 — Release

Production readiness still requires TLS, authentication, rate limiting, deployment
manifest, monitoring, and load/soak tests. None are present yet. A safety or accuracy
claim must not be published before Gates 0–6 all have recorded passing evidence.

`reports/phase44_bundle_manifest.json` and `reports/phase44_evidence/final_hashes.json`
are historical snapshots. `frontend/index.html` changed after P48/P49 (timing display),
so those recorded frontend hashes no longer match the current file; do not silently
rewrite them.

## Evidence register (fill as gates complete)

| Gate | Command | Output artifact | Result | Verified by | Date |
|---|---|---|---|---|---|
| 1 | `unittest discover -s tests` | console log | **478 OK** (after accuracy + warmup + 120-epoch candidate evidence) | — | 2026-11-28 |
| 1a | `python scripts/accuracy/build_clean_split.py` | `reports/accuracy/clean_split_manifest.json` | 837/138/601, zero overlap | — | 2026-11-27 |
| 1b | `python scripts/accuracy/train_clean_candidate.py config/training_v4_clean.yaml` | `reports/accuracy/v4_training_run.json` | interrupted at epoch 12; resumed from `last.pt`, completed at epoch 37 (see `docs/reports/ACCURACY_V4_RESULTS.md`) | — | 2026-11-27 |
| 1b2 | `python scripts/accuracy/train_clean_candidate.py config/training_v5_yolo26n.yaml` | `reports/accuracy/v5_training_run.json` | completed at epoch 28; elapsed 2871.55 s; base weights provenance/licence unverified (see `docs/reports/ACCURACY_V5_RESULTS.md`) | — | 2026-11-27 |
| 1b3 | `python scripts/accuracy/train_clean_candidate.py config/training_v5_clean.yaml --resume ...last.pt` | `reports/accuracy/v5_clean_120ep_training_run.json` | YOLO11s resumed from epoch 60 and completed 120/120; elapsed 2235.1 s; original run-record path collision preserved in a separate file (see `docs/reports/ACCURACY_V5_CLEAN_120EP_RESULTS.md`) | — | 2026-11-27 |
| 1c | `python scripts/accuracy/evaluate_clean_holdout.py ...` | `reports/accuracy/*_clean_holdout.json` | measured @0.25 on 601 images: v4 F1 0.256, v5-yolo26n F1 0.251, v5-clean-120ep F1 0.290; none meets the frozen 0.327 threshold | — | 2026-11-28 |
| 1d | `python scripts/accuracy/compare_candidates.py` | `reports/accuracy/candidate_comparison.json` | v4, v5-yolo26n and v5-clean-120ep all `NOT PROMOTABLE`; thresholds unchanged after results | — | 2026-11-28 |
| 1e | `python scripts/accuracy/benchmark_latency.py` | `reports/accuracy/latency_benchmark.json`, `docs/reports/LATENCY_BENCHMARK.md` | real timings: cold first detect 4966.1 ms, startup warmup 4954.4 ms, warmed detect mean 40.3 ms; no artificial delay | — | 2026-11-27 |
| 2 | — | — | — | — | — |
| 3 | — | — | — | — | — |
| 4 | — | — | — | — | — |
| 5 | — | — | — | — | — |
| 6 | — | — | — | — | — |
| 7 | — | — | — | — | — |
