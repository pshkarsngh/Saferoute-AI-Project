#!/usr/bin/env python3
"""Compare accuracy candidates against frozen thresholds and historical values.

Reads only JSON reports produced by the other accuracy scripts. Writes a new
comparison record; it never edits a checkpoint, config, dataset or earlier report.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports" / "accuracy"
OUT = REPORTS / "candidate_comparison.json"

# Historical values are REPORTED, not reproduced here. Source is the audited
# leakage-free 601-image sweep in docs/reports/PHASE_24F_CONFIDENCE_SWEEP.md.
HISTORICAL = {
    "v1@0.25": {"precision": 0.346, "recall": 0.260, "f1": 0.297,
                "pothole_f1": 0.352, "crack_f1": 0.261, "background_clean_rate": 0.282,
                "source": "docs/reports/PHASE_24F_CONFIDENCE_SWEEP.md (REPORTED)"},
    "v2@0.25": {"precision": 0.312, "recall": 0.343, "f1": 0.327,
                "pothole_f1": 0.373, "crack_f1": 0.298, "background_clean_rate": 0.148,
                "source": "docs/reports/PHASE_24F_CONFIDENCE_SWEEP.md (REPORTED)"},
}
THRESHOLDS = {
    "f1_gt": 0.327,
    "precision_min": 0.300,
    "background_clean_rate_min": 0.148,
    "per_class_max_regression": 0.020,
    "historical_pothole_f1": 0.373,
    "historical_crack_f1": 0.298,
    "source": "docs/reports/ACCURACY_V4_PLAN.md (frozen before training)",
}


def load(path: Path) -> Optional[Dict[str, Any]]:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def at025(record: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if record is None:
        return {}
    overall = record["at_configured_conf_0_25"]["overall"]
    bg = record["at_configured_conf_0_25"].get("background_only", {})
    return {
        "precision": overall["precision"],
        "recall": overall["recall"],
        "f1": overall["f1"],
        "pothole_f1": record["at_configured_conf_0_25"]["pothole"]["f1"],
        "crack_f1": record["at_configured_conf_0_25"]["crack"]["f1"],
        "background_clean_rate": bg.get("clean_rate"),
        "tp": overall["tp"], "fp": overall["fp"], "fn": overall["fn"],
        "checkpoint": record["checkpoint"]["path"],
        "sha256": record["checkpoint"]["sha256_after"],
        "images": record["scope"]["images"],
        "integrity_ok": record["integrity"]["content_unchanged"],
    }


def decide(metrics: Dict[str, Any]) -> Dict[str, Any]:
    if not metrics:
        return {"evaluated": False, "reason": "report not found"}
    checks = {
        "f1_gt_0.327": metrics["f1"] > THRESHOLDS["f1_gt"],
        "precision_ge_0.300": metrics["precision"] >= THRESHOLDS["precision_min"],
        "background_clean_ge_0.148": (
            metrics["background_clean_rate"] is not None
            and metrics["background_clean_rate"] >= THRESHOLDS["background_clean_rate_min"]
        ),
        "pothole_f1_no_regression": (
            metrics["pothole_f1"] >= THRESHOLDS["historical_pothole_f1"] - THRESHOLDS["per_class_max_regression"]
        ),
        "crack_f1_no_regression": (
            metrics["crack_f1"] >= THRESHOLDS["historical_crack_f1"] - THRESHOLDS["per_class_max_regression"]
        ),
        "integrity_ok": bool(metrics["integrity_ok"]),
    }
    return {"evaluated": True, "checks": checks, "all_pass": all(checks.values())}


def main() -> int:
    records = {
        "v4_full": load(REPORTS / "v4_full_clean_holdout.json"),
        "v4_v3_unseen": load(REPORTS / "v4_v3_unseen_clean_holdout.json"),
        "v5_full": load(REPORTS / "v5_full_clean_holdout.json"),
        "v5_v3_unseen": load(REPORTS / "v5_v3_unseen_clean_holdout.json"),
        "v5_clean120_full": load(REPORTS / "v5_clean_120ep_full_clean_holdout.json"),
        "v5_clean120_v3_unseen": load(REPORTS / "v5_clean_120ep_v3_unseen_clean_holdout.json"),
        "v3_v3_unseen": load(REPORTS / "v3_v3_unseen_clean_holdout.json"),
        "smoke_full": load(REPORTS / "smoke_full_clean_holdout.json"),
    }
    metrics = {name: at025(record) for name, record in records.items()}
    decisions = {
        "v4": decide(metrics["v4_full"]),
        # "v5" is the yolo26n run documented in ACCURACY_V5_RESULTS.md.
        "v5": decide(metrics["v5_full"]),
        "v5_clean120": decide(metrics["v5_clean120_full"]),
    }

    comparison: Dict[str, Any] = {
        "phase": "ACCURACY-COMPARE",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_of_truth": "measured JSON reports in reports/accuracy; historical values are REPORTED only",
        "historical_reported": HISTORICAL,
        "frozen_thresholds": THRESHOLDS,
        "measured": metrics,
        "candidate_decisions": decisions,
        # Backwards-compatible key used by earlier evidence; v4's decision is
        # unchanged by the addition of v5.
        "v4_decision": decisions["v4"],
        "limitations": [
            "v3 is evaluated only on the 40 images it never saw; its full 601-image metrics would be contaminated.",
            "No candidate is independently validated; UNVERIFIED_MODEL remains the truthful status.",
            "Promotion to the serving config is a separate explicit decision, not implied by this comparison.",
        ],
    }
    OUT.write_text(json.dumps(comparison, indent=2), encoding="utf-8")

    width = 22
    print(f"{'candidate':<{width}}{'P':>8}{'R':>8}{'F1':>8}{'bg-clean':>10}{'n':>7}")
    for name, m in metrics.items():
        if not m:
            continue
        bg = "n/a" if m["background_clean_rate"] is None else f"{m['background_clean_rate']:.3f}"
        print(f"{name:<{width}}{m['precision']:>8.3f}{m['recall']:>8.3f}{m['f1']:>8.3f}{bg:>10}{m['images']:>7}")
    for name in ("v1@0.25", "v2@0.25"):
        h = HISTORICAL[name]
        print(f"{name:<{width}}{h['precision']:>8.3f}{h['recall']:>8.3f}{h['f1']:>8.3f}"
              f"{h['background_clean_rate']:>10.3f}{601:>7}")
    print("-" * 68)
    for name, outcome in decisions.items():
        print(f"[{name}]")
        if not outcome["evaluated"]:
            print(f"  report not found ({outcome['reason']}); no decision made.")
            continue
        for key, passed in outcome["checks"].items():
            print(f"  {key}: {'PASS' if passed else 'FAIL'}")
        print(f"  overall: {'PROMOTABLE FOR FURTHER STUDY' if outcome['all_pass'] else 'NOT PROMOTABLE'}")
    print(f"Wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
