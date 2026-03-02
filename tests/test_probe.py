from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

PKG_NAME = "asp882a_probe_testpkg"
PKG_PATH = Path(__file__).resolve().parents[1] / "custom_components" / "asp882a"

pkg = types.ModuleType(PKG_NAME)
pkg.__path__ = [str(PKG_PATH)]
sys.modules[PKG_NAME] = pkg

probe_spec = importlib.util.spec_from_file_location(f"{PKG_NAME}.probe", PKG_PATH / "probe.py")
probe_module = importlib.util.module_from_spec(probe_spec)
sys.modules[f"{PKG_NAME}.probe"] = probe_module
assert probe_spec and probe_spec.loader
probe_spec.loader.exec_module(probe_module)

BackoffProbe = probe_module.BackoffProbe


def test_probe_respects_min_interval() -> None:
    probe = BackoffProbe(max_attempts=3, min_interval_s=60.0)

    assert probe.should_attempt(0.0)
    probe.record_attempt(0.0)

    assert not probe.should_attempt(59.9)
    assert probe.should_attempt(60.0)


def test_probe_stops_after_max_attempts() -> None:
    probe = BackoffProbe(max_attempts=3, min_interval_s=0.0)

    for attempt in range(3):
        assert probe.should_attempt(float(attempt))
        probe.record_attempt(float(attempt))
        probe.record_failure()

    assert probe.exhausted
    assert not probe.should_attempt(10.0)


def test_probe_success_halts_future_attempts() -> None:
    probe = BackoffProbe(max_attempts=3, min_interval_s=0.0)

    assert probe.should_attempt(1.0)
    probe.record_attempt(1.0)
    probe.record_success()

    assert probe.succeeded
    assert not probe.should_attempt(2.0)
