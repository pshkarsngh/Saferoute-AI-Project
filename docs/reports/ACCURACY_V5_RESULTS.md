# SafeRoute AI — Accuracy run v5: measured results

> **Status: COMPLETE — NOT PROMOTABLE.** v5 used the locally present
> `weights/yolo26n.pt` under the **same frozen thresholds** as v4
> (`docs/reports/ACCURACY_V4_PLAN.md`, reused by `ACCURACY_V5_PLAN.md`). It did
> not attain F1 > 0.327, and per-class guardrails also failed. No threshold was
> relaxed and no serving checkpoint/config was changed.

## 1. Run identity

| Item | Value |
|---|---|
| Candidate | `saferoute-yolo26n-v5-clean` |
| Config | `config/training_v5_yolo26n.yaml` |
| Base weights | `weights/yolo26n.pt`, SHA-256 `9B09CC8BF347F0FC8A5F7657480587F25DB09B34BF33B0652110FB03A8AD4FEF` |
| Base provenance/licence | **UNVERIFIED** in prior audits (R4/F-32); no licence claim is made |
| GPU | NVIDIA GeForce RTX 5050 Laptop GPU, CUDA 13.0, torch 2.13.0+cu130 |
| Split manifest | `reports/accuracy/clean_split_manifest.json` — 837 train / 138 val / 601 test, zero overlap |
| Start / finish (UTC) | `2026-11-27T17:41:05Z` / `2026-11-27T18:28:57Z` |
| Elapsed | **2871.55 s** |
| Git commit at start | `ef69972f10ae0827c7f8d61c832a8a22e7cfeca4` |

`reports/accuracy/v5_training_run.json` records `best_checkpoint` as
`weights/yolo26n.pt` (the base file), following the same Ultralytics
`model.ckpt_path` quirk seen in v4. The trainer log states that the best weights
were saved as `best.pt`, and that is the artifact explicitly evaluated here:

`models/training/_tmp_v5_yolo26n/candidate_v5/weights/best.pt`, SHA-256
`919A3075FFDCBED84157BA9B18117ACC4CF9C281C809072282527E70DD97F800`.

The config was corrected **after training started** to remove an unsupported
licence claim. `v5_training_run.json` therefore records the pre-correction
config hash `60C2CFFB…FDC5652`; the current corrected file hashes to
`9DF8C87F…AFD7B2`. Training hyperparameters, dataset, splits and weights were
not changed by that documentation-only correction.

A separate workspace file `config/training_v5_clean.yaml` (hash
`04550203…F139CD`) was **not** the config used for this YOLO26n run; its hash
does not appear in `reports/accuracy/v5_training_run.json`. It was executed
later for a different YOLO11s 120-epoch experiment, documented in
`docs/reports/ACCURACY_V5_CLEAN_120EP_RESULTS.md`. It is excluded from this
YOLO26n evidence set.

## 2. Training outcome

Resumed training was not needed. Early stopping selected **epoch 28** after 48
epochs of the 60-epoch schedule (`status=COMPLETED`).

| Validation metric (Ultralytics, 138 images) | Value |
|---|---:|
| Precision | 0.2827 |
| Recall | 0.2572 |
| mAP50 | 0.2052 |
| mAP50-95 | 0.0669 |

## 3. Clean holdout — production pipeline (authoritative)

Evaluated with `scripts/accuracy/evaluate_clean_holdout.py` on all 601 derived
images whose stems were in the ORIGINAL val/test splits, application pipeline
`preprocess-v1` → `config/detection.yaml` → candidate weights, matching IoU 0.5,
confidence floor 0.05, primary operating point conf **0.25**. Report:
`reports/accuracy/v5_full_clean_holdout.json`.

| Metric | Value |
|---|---:|
| Images | 601 |
| Precision @ 0.25 | 0.3892 |
| Recall @ 0.25 | 0.1849 |
| Micro F1 @ 0.25 | **0.2507** |
| TP / FP / FN | 188 / 295 / 829 |
| Pothole P/R/F1 | 0.4865 / 0.1989 / 0.2824 |
| Crack P/R/F1 | 0.3463 / 0.1771 / 0.2343 |
| Background clean rate | 0.7181 (107/149) |
| Sweep optimum | conf 0.15, F1 0.2836 (still below 0.327) |
| Ultralytics mAP50 / mAP50-95 @ 640 | 0.1901 / 0.0650 |
| Model status | `UNVERIFIED_MODEL` |

## 4. Frozen-threshold decision

From `reports/accuracy/candidate_comparison.json`:

| Check | Result |
|---|---|
| F1 > 0.327 | **FAIL** (0.2507) |
| Precision >= 0.300 | PASS (0.3892) |
| Background clean rate >= 0.148 | PASS (0.7181) |
| Pothole F1 >= 0.353 (v2 0.373 − 0.02) | **FAIL** (0.2824) |
| Crack F1 >= 0.278 (v2 0.298 − 0.02) | **FAIL** (0.2343) |
| Integrity unchanged | PASS |
| **Overall** | **NOT PROMOTABLE** |

v5 did not improve on v4's full-holdout F1 (0.251 vs 0.256). It did improve on
the 40 images unseen by v3 (F1 0.192 vs v3's 0.101), but that scope is small and
does not alter the frozen decision.

| Run | Scope | P | R | F1 | Report |
|---|---|---:|---:|---:|---|
| v5 final | 601 | 0.389 | 0.185 | 0.251 | `reports/accuracy/v5_full_clean_holdout.json` |
| v5 final | 40 (unseen by v3) | 0.531 | 0.117 | 0.192 | `reports/accuracy/v5_v3_unseen_clean_holdout.json` |
| v4 final | 601 | 0.386 | 0.192 | 0.256 | `reports/accuracy/v4_full_clean_holdout.json` |
| v4 final | same 40 | 0.426 | 0.179 | 0.252 | `reports/accuracy/v4_v3_unseen_clean_holdout.json` |
| v3 candidate | same 40 | 0.571 | 0.055 | 0.101 | `reports/accuracy/v3_v3_unseen_clean_holdout.json` |
| serving smoke substitute | 601 | 0.806 | 0.057 | 0.106 | `reports/accuracy/smoke_full_clean_holdout.json` |
| reported v2 | 601 | 0.312 | 0.343 | 0.327 | Phase 24F report (REPORTED) |

## 5. What these results cannot show

* These are **same-source** metrics. `docs/datasets/sources.yaml` still has
  `approved_count: 0`; there is no `data/independent/` dataset.
* There are no named reviewers/adjudications and no route ground truth, so no
  FP/km or independent-generalisation claim can be made.
* The base weights' provenance and licence are unresolved, so v5 is research
  evidence only and cannot support a licensed or production release claim.
* `config/detection.yaml` still points to the P0 smoke substitute
  (`SMOKE_SUBSTITUTE`, `detection_validated=false`). No candidate was promoted.
* See `docs/reports/LATENCY_BENCHMARK.md` for measured startup/request timing;
  it does not change any accuracy claim.
