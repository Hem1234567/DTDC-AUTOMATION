from __future__ import annotations

import json

import pytest

from office import credentials
from office.credentials import CredentialError, clear_credentials, credential_status, load_credentials, save_credentials


@pytest.fixture(autouse=True)
def isolated_store(tmp_path, monkeypatch):
    target = tmp_path / ".secrets" / "dtdc_credentials.json"
    monkeypatch.setattr(credentials, "CREDENTIALS_FILE", target)
    monkeypatch.setattr(credentials, "SECRETS_DIR", target.parent)
    clear_credentials()
    yield target
    clear_credentials()


def test_save_load_status_without_password(isolated_store):
    saved = save_credentials("Dtdcexp\\cf1962", "Sep@2026", auto_login=True)
    assert saved.username == "Dtdcexp\\cf1962"
    loaded = load_credentials()
    assert loaded is not None
    assert loaded.username == "Dtdcexp\\cf1962"
    assert loaded.password == "Sep@2026"
    assert loaded.auto_login is True
    status = credential_status()
    assert status["configured"] is True
    assert status["username"] == "Dtdcexp\\cf1962"
    assert "password" not in status
    assert "Sep@2026" not in json.dumps(status)
    raw = isolated_store.read_text(encoding="utf-8")
    assert "Sep@2026" not in raw
    assert "Dtdcexp" not in raw


def test_blank_password_keeps_existing(isolated_store):
    save_credentials("user", "first-password")
    save_credentials("user", "", auto_login=False)
    loaded = load_credentials()
    assert loaded.password == "first-password"
    assert loaded.auto_login is False


def test_first_save_requires_password():
    with pytest.raises(CredentialError):
        save_credentials("user", "")


def test_clear_removes_credentials(isolated_store):
    save_credentials("user", "password")
    clear_credentials()
    assert load_credentials() is None
    assert credential_status()["configured"] is False
    assert not isolated_store.exists()
