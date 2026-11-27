# SafeRoute AI — Accuracy run v4: measured results

> **Status: COMPLETE — NOT PROMOTABLE.** Training was interrupted by an environment
> restart, resumed from `last.pt`, and completed with early stopping. Numbers below
> are **measured**, not estimates. The frozen acceptance criteria remain in
> `docs/reports/ACCURACY_V4_PLAN.md`; no threshold was changed after seeing results.

## 1. Run identity

| Item | Value |
|---|---|
| Candidate | `saferoute-yolo11-v4-clean` |
| Config | `config/training_v4_clean.yaml` |
| Base weights | `yolo11n.pt` SHA-256 `0EBBC80D4A7680D14987A577CD21342B65ECFD94632BD9A8DA63AE6417644EE1` |
| GPU | NVIDIA GeForce RTX 5050 Laptop GPU, CUDA 13.0, torch 2.13.0+cu130 |
| Split manifest | `reports/accuracy/clean_split_manifest.json` — 837 train / 138 val / 601 test, zero overlap |
| Start (UTC) | 2026-11-27T16:42:58.444302+00:00 |
| Git commit at start | `ef69972f10ae0827c7f8d61c832a8a22e7cfeca4` |

## 2. Interruption (truthful provenance)

The first training process was terminated by a host/service restart after
**epoch 12** (`results.csv` records epochs 1–12; `best.pt`, `epoch10.pt` and
`last.pt` were saved). No run-record JSON was written because the process did not
reach its `finally` block. This is recorded here rather than hidden.

The run was resumed with:

```
.\.venv\Scripts\python.exe scripts\accuracy\train_clean_candidate.py `
  config/training_v4_clean.yaml `
  --resume models/training/_tmp_v4_clean/candidate_v4/weights/last.pt
```

Ultralytics resumed from the arguments stored in the candidate's `args.yaml`;
the frozen config and split hashes remained unchanged. The resumed run completed
with status `COMPLETED` after 2071.12 s; see `reports/accuracy/v4_training_run.json`.

## 3. Measured partial checkpoint (interim, not the final candidate)

Evaluated with `scripts/accuracy/evaluate_clean_holdout.py` on the full 601-image
leakage-controlled set, application pipeline, conf 0.25, IoU 0.5. Report:
`reports/accuracy/v4_partial_full_clean_holdout.json`.

| Metric | Value |
|---|---|
| Checkpoint | `models/training/_tmp_v4_clean/candidate_v4/weights/best.pt` (epoch-10 selection) |
| Images | 601 |
| Precision | 0.465 |
| Recall | 0.072 |
| Micro F1 | 0.124 |
| TP / FP / FN | 73 / 84 / 944 |
| Background clean rate | 0.7584 (113/149) |
| Model status | `UNVERIFIED_MODEL` |
| Integrity (hash + label Merkle unchanged) | true |

Interpretation: the partial checkpoint is **high-precision but severely
under-recalling**, as expected for an early stopping point. It fails the frozen
F1 threshold (0.327) and is **not promotable**. It is retained only as evidence
of the interrupted run.

## 4. Final v4 candidate (measured)

Resumed run completed: `status=COMPLETED`, elapsed **2071.12 s**, early stopping
selected **epoch 37** (`reports/accuracy/v4_training_run.json`). Ultralytics set
`model.ckpt_path` to `last.pt` while the trainer log records the best weights as
`best.pt`; the evaluated artifact is explicitly
`models/training/_tmp_v4_clean/candidate_v4/weights/best.pt`, SHA-256
`9CA83543124FD4F235D55B8772A5DC1122B1BAF1B13563DE6785E8EFA4DDFB1E`.

| Metric | Value |
|---|---|
| Images | 601 |
| Precision @ 0.25 | 0.386 |
| Recall @ 0.25 | 0.192 |
| Micro F1 @ 0.25 | **0.256** |
| TP / FP / FN | 195 / 310 / 822 |
| Background clean rate | 0.7383 (110/149) |
| Sweep optimum | conf 0.15, F1 0.2946 (still below 0.327) |
| Ultralytics mAP50 / mAP50-95 @ 640 | 0.2012 / 0.0686 |
| Model status | `UNVERIFIED_MODEL` |

**Frozen-threshold decision: NOT PROMOTABLE.** F1 0.256 < 0.327, and pothole/crack
F1 also regress versus the reported v2 values. No threshold was changed after
seeing this result (`reports/accuracy/candidate_comparison.json`).

## 5. Comparator runs (measured)

| Run | Scope | P | R | F1 | Report |
|---|---|---:|---:|---:|---|
| serving smoke substitute | 601 | 0.806 | 0.057 | 0.106 | `reports/accuracy/smoke_full_clean_holdout.json` |
| v3 candidate | 40 (unseen by v3) | 0.571 | 0.055 | 0.101 | `reports/accuracy/v3_v3_unseen_clean_holdout.json` |
| v4 final | same 40 | 0.426 | 0.179 | 0.252 | `reports/accuracy/v4_v3_unseen_clean_holdout.json` |
| v4 final | 601 | 0.386 | 0.192 | 0.256 | `reports/accuracy/v4_full_clean_holdout.json` |
| reported v1 | 601 | 0.346 | 0.260 | 0.297 | Phase 24F report (REPORTED) |
| reported v2 | 601 | 0.312 | 0.343 | 0.327 | Phase 24F report (REPORTED) |

v4 is a real improvement over the serving smoke substitute and over v3 on the
same 40 unseen images, but it does not reach the pre-registered accuracy target.
It stays a candidate, not a promoted or validated model. Two further candidates
were trained under the **same** frozen criteria and also failed: YOLO26n v5
(`docs/reports/ACCURACY_V5_RESULTS.md`) and a 120-epoch YOLO11s run
(`docs/reports/ACCURACY_V5_CLEAN_120EP_RESULTS.md`). No candidate was promoted,
and no threshold was relaxed.

## 6. What these results cannot show

* No independent licensed dataset exists (`docs/datasets/sources.yaml` has
  `approved_count: 0`), so these are **same-source** metrics only.
* No named reviewer/adjudication or route ground truth exists; Phase 42/43 gates
  remain blocked and no FP/km claim can be made.
* Even a passing F1 does not make the detector independently validated. The
  truthful runtime status stays `UNVERIFIED_MODEL` / `detection_validated=false`.
* Promoting a candidate into `config/detection.yaml` would be a separate explicit
  decision with matching test and evidence updates; it is not implied by F1.
