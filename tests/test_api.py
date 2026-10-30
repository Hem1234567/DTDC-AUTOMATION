from __future__ import annotations

import io
import re

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app import create_app
from office.config import load_config


@pytest.fixture()
def api_client(tmp_path):
    cfg = load_config()
    cfg.update({"use_mock_site": True, "open_browser": False, "headless": True, "mapping_confirmed": True})
    app = create_app(cfg, runs_root=tmp_path / "runs", runtime_base_url="http://127.0.0.1:9999")
    token = app.state.token
    with TestClient(app) as client:
        response = client.get("/")
        assert response.status_code == 200
        client.headers.update({"X-Office-Token": token})
        yield client, token


def test_index_is_tokenized(api_client):
    client, token = api_client
    html = client.get("/").text
    assert "DTDC Office" in html
    assert token in html
    assert client.cookies.get("dtdc_office_token") == token


def test_health_is_public(api_client):
    client, _ = api_client
    client.cookies.clear()
    client.headers.clear()
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_api_rejects_missing_token(api_client):
    client, _ = api_client
    client.headers.clear()
    client.cookies.clear()
    assert client.get("/api/current").status_code == 401
    assert client.post("/api/parse", json={"text": "Acme\nD1234567890"}).status_code == 401


def test_parse_endpoint(api_client):
    client, _ = api_client
    response = client.post("/api/parse", json={"text": "Acme Ltd\nD1234567890,D1234567891"})
    assert response.status_code == 200
    data = response.json()
    assert data["company_count"] == 1
    assert data["unique_docket_count"] == 2
    assert data["companies"][0]["name"] == "Acme Ltd"


def test_parse_multisheet_xlsx_endpoint(api_client):
    client, _ = api_client
    wb = Workbook()
    ws = wb.active
    ws.title = "Axiogen"
    ws.append(["Docket Number"])
    ws.append(["C5001149110"])
    ws.append(["D1017241230", None])
    second = wb.create_sheet("Nuventyra")
    second.append(["V3501965655"])
    second.append(["V3502093027"])
    wb.create_sheet("Empty")
    stream = io.BytesIO()
    wb.save(stream)
    wb.close()

    response = client.post(
        "/api/parse-xlsx",
        files={
            "file": (
                "companies.xlsx",
                stream.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert [(c["name"], c["dockets"]) for c in data["preview"]["companies"]] == [
        ("Axiogen", ["C5001149110", "D1017241230"]),
        ("Nuventyra", ["V3501965655", "V3502093027"]),
    ]
    assert any("Empty" in warning for warning in data["preview"]["warnings"])
    assert data["resolutions"]


def test_parse_multisheet_xlsx_rejects_wrong_type(api_client):
    client, _ = api_client
    response = client.post(
        "/api/parse-xlsx",
        files={"file": ("companies.csv", b"Axiogen\nC5001149110", "text/csv")},
    )
    assert response.status_code == 400


def test_bootstrap_shape(api_client):
    client, _ = api_client
    data = client.get("/api/bootstrap").json()
    assert "current" in data
    assert "settings" in data
    assert len(data["agents"]) == 11
    assert len(data["step_rail"]) == 10
    assert data["required_columns"][0] == "S.No"


def test_settings_hides_demo_secrets(api_client):
    client, _ = api_client
    data = client.get("/api/settings").json()
    assert "mock_adfs_password" not in data
    assert data["ui"]["theme"]


def test_ui_state_round_trip(api_client, monkeypatch):
    client, _ = api_client
    import app as app_module

    stored = {}
    monkeypatch.setattr(app_module, "save_ui_state", lambda payload: {**stored, **payload})
    response = client.put("/api/ui-state", json={"last_view": "dashboard"})
    assert response.status_code == 200
    assert response.json()["last_view"] == "dashboard"


def test_mapping_without_request_returns_400(api_client):
    client, _ = api_client
    response = client.post("/api/mapping/confirm", json={"mapping": {}})
    assert response.status_code == 400


def test_websocket_snapshot(api_client):
    client, token = api_client
    with client.websocket_connect(f"/ws?token={token}") as ws:
        message = ws.receive_json()
        assert message["type"] == "snapshot"
        assert message["data"]["status"] == "idle"
        assert "step_rail" in message


def test_credentials_endpoints_never_return_password(api_client, tmp_path, monkeypatch):
    client, _ = api_client
    import office.credentials as credentials

    target = tmp_path / "secrets" / "dtdc_credentials.json"
    monkeypatch.setattr(credentials, "CREDENTIALS_FILE", target)
    credentials.clear_credentials()

    empty = client.get("/api/credentials").json()
    assert empty["configured"] is False

    response = client.put(
        "/api/credentials",
        json={"username": "Dtdcexp\\testuser", "password": "not-in-the-response", "auto_login": True},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["configured"] is True
    assert data["username"] == "Dtdcexp\\testuser"
    assert "not-in-the-response" not in response.text
    assert "password" not in data

    status = client.get("/api/credentials").json()
    assert status["configured"] is True
    assert "not-in-the-response" not in str(status)

    cleared = client.delete("/api/credentials")
    assert cleared.status_code == 200
    assert cleared.json()["configured"] is False
