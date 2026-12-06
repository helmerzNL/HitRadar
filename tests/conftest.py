import pytest


@pytest.fixture(autouse=True)
def disable_external_app_lookups(monkeypatch):
    monkeypatch.setenv("HITRADAR_ARTIST_LOOKUP", "false")
