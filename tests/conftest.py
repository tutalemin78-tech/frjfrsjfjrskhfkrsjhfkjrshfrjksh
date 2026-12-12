"""pytest: make `app` importable and keep the endurance guard from leaking between tests.

The guard is ON in the real app. For precision tests it is OFF (they measure the typing timeline);
tests/test_guard.py switches it on explicitly where it needs it.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.guard import guard_config  # noqa: E402


@pytest.fixture(autouse=True)
def _guard_defaults():
    guard_config.update(enabled=False, burst=20, per_minute=40)
    guard_config.reset_penalty()
    yield
    guard_config.update(enabled=False, burst=20, per_minute=40)
    guard_config.reset_penalty()
