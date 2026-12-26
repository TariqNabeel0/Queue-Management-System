"""Test processes use isolated analytics stores and cannot write production history."""
import pytest


@pytest.fixture(autouse=True)
def isolated_analytics_store(monkeypatch, tmp_path):
    monkeypatch.setenv("DASHBOARD_DB_PATH", str(tmp_path / "analytics.sqlite3"))
