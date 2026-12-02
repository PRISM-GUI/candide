import pytest


@pytest.fixture(autouse=True)
def _own_user_settings(tmp_path_factory, monkeypatch):
    """No test reads or writes the real user settings (the folders the user trusts)."""
    monkeypatch.setenv("CANDIDE_CONFIG_DIR", str(tmp_path_factory.mktemp("user-settings")))
