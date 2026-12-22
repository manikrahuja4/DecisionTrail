"""Shared test setup: a fixed "today", so deadlines in the test meetings do not become overdue as time passes."""
from datetime import date

import pytest

FIXED_TODAY = date(2026, 12, 14)


class FixedDate(date):
    @classmethod
    def today(cls):
        return FIXED_TODAY


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    # Only modules that use date for today's value, not as a type in API models.
    from backend.app import pipeline, worker
    for module in (pipeline, worker):
        monkeypatch.setattr(module, "date", FixedDate)
    return FIXED_TODAY
