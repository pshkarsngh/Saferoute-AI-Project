"""Tests for the leakage-controlled accuracy harness (no GPU, no training)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, relative: str):
    path = ROOT / relative
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestCleanSplitIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.split_dir = ROOT / "data" / "splits_clean"
        cls.manifest_path = ROOT / "reports" / "accuracy" / "clean_split_manifest.json"
        if not (cls.split_dir / "train.txt").is_file() or not cls.manifest_path.is_file():
            raise unittest.SkipTest("clean split artifacts are not generated in this checkout")
        cls.evaluator = _load("evaluate_clean_holdout_module", "scripts/accuracy/evaluate_clean_holdout.py")

    def _stems(self, name: str) -> set:
        path = self.split_dir / f"{name}.txt"
        return {Path(line.strip()).stem for line in path.read_text(encoding="utf-8").splitlines() if line.strip()}

    def test_no_split_overlap(self):
        train, val, test = (self._stems(n) for n in ("train", "val", "test"))
        self.assertFalse(train & val)
        self.assertFalse(train & test)
        self.assertFalse(val & test)

    def test_counts_match_manifest(self):
        manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        for name in ("train", "val", "test"):
            self.assertEqual(len(self._stems(name)), manifest["counts"][name])

    def test_test_set_is_original_val_test_only(self):
        def original_stems(name: str) -> set:
            path = ROOT / "data" / "splits" / f"{name}.txt"
            return {Path(line.strip()).stem for line in path.read_text(encoding="utf-8").splitlines() if line.strip()}

        unseen = original_stems("val") | original_stems("test")
        trained = original_stems("train")
        self.assertTrue(self._stems("test") <= unseen)
        self.assertTrue(self._stems("train") <= trained)
        self.assertTrue(self._stems("val") <= trained)
        self.assertFalse(self._stems("test") & trained)

    def test_evaluator_full_scope_matches_clean_test(self):
        selected = {p.stem for p in self.evaluator.select_images("full")}
        self.assertEqual(selected, self._stems("test"))

    def test_v3_unseen_scope_is_subset(self):
        full = {p.stem for p in self.evaluator.select_images("full")}
        subset = {p.stem for p in self.evaluator.select_images("v3_unseen")}
        self.assertTrue(subset < full)
        self.assertEqual(len(subset), 40)


if __name__ == "__main__":
    unittest.main()
