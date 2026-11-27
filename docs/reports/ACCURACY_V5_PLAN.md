# SafeRoute AI — Accuracy candidate v5 plan

> **Status:** PLAN frozen before training; **result: NOT PROMOTABLE**. This was
> a second attempt on the same leakage-controlled split with the **same
> acceptance thresholds** as v4 (`docs/reports/ACCURACY_V4_PLAN.md`). Those
> thresholds were fixed before any candidate result was observed and were NOT
> relaxed after v4 or v5 failed. Rule 14 governs. Measured outcome:
> `docs/reports/ACCURACY_V5_RESULTS.md`.

## 1. What changes

| Item | v4 | v5 |
|---|---|---|
| Base weights | `yolo11n.pt` (local, hash recorded in v4 plan) | `weights/yolo26n.pt` (local, 80-class detection weights, SHA-256 `9B09CC8B…4FEF`; provenance and licence previously audited as **unverified**) |
| Rest of recipe | 768 px, batch 12, 60 epochs, patience 20, AdamW, seed 42, workers 0, CUDA 0 | identical |
| Dataset | `data/dataset_clean.yaml` (837/138/601, zero overlap) | identical |

No download, no original/derived dataset edit, no serving checkpoint or config
change. The v4 candidate and its reports remain untouched. Because the base file's
provenance/licence is unresolved, any v5 result is **research evidence only** and
cannot support a licensed or production release claim.

## 2. Acceptance (unchanged, pre-registered)

Primary operating point: application pipeline, conf 0.25, IoU 0.5, 601-image
leakage-controlled clean test, identical harness for every candidate.

1. overall micro F1 @ 0.25 > **0.327** (historical v2 best),
2. overall precision @ 0.25 >= **0.300**,
3. background-only clean rate @ 0.25 >= **0.148**,
4. pothole/crack F1 not below v2's 0.373/0.298 by more than 0.02,
5. integrity check (checkpoint hash + label Merkle) unchanged.

Failure means the candidate is reported as measured negative evidence and is
not promoted. No threshold will be changed to manufacture a pass.

## 3. Commands

```powershell
.\.venv\Scripts\python.exe scripts\accuracy\train_clean_candidate.py config/training_v5_yolo26n.yaml
.\.venv\Scripts\python.exe scripts\accuracy\evaluate_clean_holdout.py --checkpoint models/training/_tmp_v5_yolo26n/candidate_v5/weights/best.pt --tag v5 --scope full --device cuda
.\.venv\Scripts\python.exe scripts\accuracy\compare_candidates.py
```
