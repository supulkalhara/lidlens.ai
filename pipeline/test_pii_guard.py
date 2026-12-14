"""The PII guard must fail closed: no path may send unmasked text to a cloud model by accident.

Run from the repo root: uv run --with pytest pytest pipeline/test_pii_guard.py
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))  # pipeline modules use flat imports
import pii_guard  # noqa: E402


def _config(enabled):
    return lambda: {"pii_guard": {"enabled": enabled}}


def test_enabled_without_llm_guard_refuses(monkeypatch):
    monkeypatch.setattr(pii_guard, "get_config", _config(True))
    monkeypatch.setattr(pii_guard, "_guard_available", False)
    with pytest.raises(RuntimeError):
        pii_guard.PIIGuard()


def test_on_by_default_when_config_is_silent(monkeypatch):
    monkeypatch.setattr(pii_guard, "get_config", lambda: {})
    monkeypatch.setattr(pii_guard, "_guard_available", False)
    with pytest.raises(RuntimeError):
        pii_guard.PIIGuard()


def test_scan_error_blocks_the_text():
    guard = pii_guard.PIIGuard.__new__(pii_guard.PIIGuard)
    guard.enabled = True

    class BrokenScanner:
        def scan(self, *_):
            raise ValueError("scanner down")

    guard._input_scanner = BrokenScanner()
    with pytest.raises(RuntimeError):
        guard.sanitize_input("Card 4111 1111 1111 1111, Supul")


def test_explicit_opt_out_passes_text_through(monkeypatch):
    monkeypatch.setattr(pii_guard, "get_config", _config(False))
    assert pii_guard.PIIGuard().sanitize_input("raw") == "raw"
