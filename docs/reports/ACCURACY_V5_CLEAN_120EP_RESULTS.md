# SafeRoute AI — Accuracy run v5-clean (YOLO11s, 120 epochs): measured results

> **Status: COMPLETE — NOT PROMOTABLE.** This was a separate 120-epoch YOLO11s
> experiment resumed from an earlier 60-epoch checkpoint. It was evaluated with
> the **same frozen thresholds** and the **same 601-image clean holdout** as v4
> and the YOLO26n v5 run. F1 improved, but still did not reach the pre-registered
> `0.327` target; precision and per-class guardrails also failed. No serving
> checkpoint or config was changed.

## 1. Run identity

| Item | Value |
|---|---|
| Candidate | `saferoute-yolo11s-v5-clean` |
| Config | `config/training_v5_clean.yaml`, SHA-256 `045502032B8A21ACC6870A7E8C3B2AD3E575A7607F6C37A3DA211B78F4A139CD` |
| Base weights | `yolo11s.pt`, SHA-256 `85A76FE86DD8AFE384648546B56A7A78580C7CB7B404FC595F97969322D502D5` (19,313,732 bytes) |
| Licence note | The config carries the project's existing `AGPL-3.0 / Enterprise` claim; this run added no separate licence file or new provenance evidence |
| Resumed from | `models/training/_tmp_v5_clean/candidate_v5/weights/last.pt` at epoch 60, SHA-256 `74F9E790F8AA9703F8E511643E2962C33AAC51DD5EDD4008FBD4E3D4F4C013D7` |
| GPU | NVIDIA GeForce RTX 5050 Laptop GPU, CUDA 13.0, torch 2.13.0+cu130 |
| Split manifest | 837 train / 138 val / 601 test, zero overlap (`split_isolation` all 0) |
| Start / finish (UTC) | `2026-11-27T18:55:00Z` / `2026-11-27T19:32:15Z` |
| Elapsed | **2235.1 s** |
| Git commit at start | `a7407eab56ce38955d38f0bbba91bc325647e4f3` |

The run originally wrote `reports/accuracy/v5_training_run.json`, overwriting the
earlier YOLO26n run record. Both records were preserved before evaluation: this
run is now `reports/accuracy/v5_clean_120ep_training_run.json`, and the YOLO26n
record was restored to `reports/accuracy/v5_training_run.json`.

`v5_clean_120ep_training_run.json` records `best_checkpoint` as `last.pt`,
another Ultralytics `model.ckpt_path` quirk. The trainer saved `best.pt`, and
that is the artifact explicitly evaluated here:
`models/training/_tmp_v5_clean/candidate_v5/weights/best.pt`, SHA-256
`9AF95669C142600440968D9ACDEDE321B6871B38CB680E5CC24FF4F53BE10824`, 19,163,674
bytes.

## 2. Training outcome

Training resumed at epoch 60 and completed all **120 / 120** epochs
(`results.csv` ends at epoch 120; `args.yaml` records `epochs: 120`).

| Validation metric (Ultralytics, 138 images) | Value |
|---|---:|
| Precision | 0.3155 |
| Recall | 0.2836 |
| mAP50 | 0.2365 |
| mAP50-95 | 0.0786 |

## 3. Clean holdout — production pipeline (authoritative)

Evaluated with `scripts/accuracy/evaluate_clean_holdout.py` on all 601 derived
images whose stems were in the ORIGINAL val/test splits, application pipeline
`preprocess-v1` → `config/detection.yaml` → candidate weights, matching IoU 0.5,
confidence floor 0.05, primary operating point conf **0.25**. Report:
`reports/accuracy/v5_clean_120ep_full_clean_holdout.json`.

| Metric | Value |
|---|---:|
| Images | 601 |
| Precision @ 0.25 | 0.2995 |
| Recall @ 0.25 | 0.2812 |
| Micro F1 @ 0.25 | **0.2901** |
| TP / FP / FN | 286 / 669 / 731 |
| Pothole P/R/F1 | 0.3881 / 0.3066 / 0.3426 |
| Crack P/R/F1 | 0.2616 / 0.2672 / 0.2644 |
| Background clean rate | 0.4832 (72/149) |
| Sweep optimum | conf 0.25, F1 0.2901 (still below 0.327) |
| Ultralytics mAP50 / mAP50-95 @ 640 | 0.2099 / 0.0703 |
| Model status | `UNVERIFIED_MODEL` |

The 120-epoch model finds more hazards than the earlier candidates (recall
0.281 vs 0.192/0.185), but it also produces many more false positives (669 FP)
and 77 of 149 background-only images have at least one detection.

## 4. Frozen-threshold decision

From `reports/accuracy/candidate_comparison.json`:

| Check | Result |
|---|---|
| F1 > 0.327 | **FAIL** (0.2901) |
| Precision >= 0.300 | **FAIL** (0.2995) |
| Background clean rate >= 0.148 | PASS (0.4832) |
| Pothole F1 >= 0.353 (v2 0.373 − 0.02) | **FAIL** (0.3426) |
| Crack F1 >= 0.278 (v2 0.298 − 0.02) | **FAIL** (0.2644) |
| Integrity unchanged | PASS |
| **Overall** | **NOT PROMOTABLE** |

| Run | Scope | P | R | F1 | Report |
|---|---|---:|---:|---:|---|
| v5-clean 120ep | 601 | 0.299 | 0.281 | 0.290 | `reports/accuracy/v5_clean_120ep_full_clean_holdout.json` |
| v5-clean 120ep | 40 (unseen by v3) | 0.284 | 0.159 | 0.203 | `reports/accuracy/v5_clean_120ep_v3_unseen_clean_holdout.json` |
| v4 YOLO11n | 601 | 0.386 | 0.192 | 0.256 | `reports/accuracy/v4_full_clean_holdout.json` |
| v5 YOLO26n | 601 | 0.389 | 0.185 | 0.251 | `reports/accuracy/v5_full_clean_holdout.json` |
| serving smoke substitute | 601 | 0.806 | 0.057 | 0.106 | `reports/accuracy/smoke_full_clean_holdout.json` |
| reported v2 | 601 | 0.312 | 0.343 | 0.327 | Phase 24F report (REPORTED) |

This is a real improvement in recall, not a pass. The truthful conclusion is
**“better, but still not accurate enough under the pre-registered criteria.”**

## 5. What this run cannot show

* These are same-source metrics; there is still no `data/independent/` dataset
  and `docs/datasets/sources.yaml` still has `approved_count: 0`.
* No named reviewers/adjudication and no route ground truth exist, so no
  FP/km or independent-generalisation claim can be made.
* The config's licence field is inherited from earlier project documentation;
  no new licence evidence was added by this run.
* `config/detection.yaml` still points to the P0 smoke substitute. No candidate
  was promoted, and no safety claim is enabled.
* Ultralytics reported 2.7 ms preprocess, 4.2 ms inference and 3.2 ms
  postprocess per image on the 601-image validator. Speed does not imply
  accuracy.
