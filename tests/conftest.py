"""Shared pytest configuration."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _api_mode_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep unit tests from binding the Wyoming port; all-mode tests opt in."""
    monkeypatch.setenv("SERVER_MODE", "api")
