"""Startup warmup must be real, opt-in for production only, and never fabricated."""

import tempfile
import unittest
from pathlib import Path

from src.api.app import SafeRouteAPI
from src.api.pipeline import SafetyAnalysisPipeline
from src.api.store import AnalysisStore
from src.geocoding.mock_geocoder import MockGeocoder


class WarmupDetector:
    def __init__(self):
        self.calls = 0

    def warmup(self):
        self.calls += 1
        return 12.5


class NoWarmupDetector:
    pass


class TestDetectorWarmup(unittest.TestCase):
    def test_injected_detector_is_not_touched(self):
        detector = WarmupDetector()
        pipeline = SafetyAnalysisPipeline(detector=detector)
        # Injected detectors (tests) are not the production detector, so startup
        # warmup deliberately does not touch them.
        self.assertIsNone(pipeline.warmup_detector())
        self.assertEqual(detector.calls, 0)

    def test_missing_warmup_is_not_an_error(self):
        pipeline = SafetyAnalysisPipeline(detector=NoWarmupDetector())
        self.assertIsNone(pipeline.warmup_detector())

    def test_health_and_config_disclose_warmup_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            pipeline = SafetyAnalysisPipeline(detector=NoWarmupDetector())
            store = AnalysisStore(db_path=str(Path(tmp) / "warmup_test.db"))
            api = SafeRouteAPI(pipeline=pipeline, store=store, geocoder=MockGeocoder())
            for endpoint in (api.health(), api.config()):
                code, payload = endpoint
                self.assertEqual(code, 200)
                self.assertIn("detector_warmup_ms", payload)
                self.assertIsNone(payload["detector_warmup_ms"])


if __name__ == "__main__":
    unittest.main()
