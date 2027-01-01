from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import Settings, settings
from app.main import app
from app.utils.user_agent import parse_user_agent

SEND = {"recipient_email": "jane@example.com", "subject": "Hi", "body": "Hello"}
BREVO = "app.api.v1.emails.send_email_via_brevo"


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def _create(client, **extra):
    resp = await client.post("/api/v1/emails/track", json={"recipient_email": "a@example.com", **extra})
    assert resp.status_code == 201
    return resp.json()


def test_database_url_keeps_name_when_ssl_params_removed():
    url = Settings.assemble_db_url("postgresql://u:p@h/db?sslmode=require&channel_binding=require")
    assert url == "postgresql+asyncpg://u:p@h/db"


async def test_api_key_protects_private_endpoints_only(client, monkeypatch):
    token = (await _create(client))["tracking_token"]
    monkeypatch.setattr(settings, "API_KEY", "secret")
    for path in ("/api/v1/emails", "/api/v1/stats/overview"):
        assert (await client.get(path)).status_code == 401
        assert (await client.get(path, headers={"X-API-Key": "wrong"})).status_code == 401
        assert (await client.get(path, headers={"X-API-Key": "secret"})).status_code == 200
    assert (await client.post("/api/v1/devices/register", json={"device_token": "x"})).status_code == 401
    assert (await client.post("/api/v1/emails/send", data=SEND)).status_code == 401
    assert (await client.get(f"/api/v1/track/open/{token}.gif")).status_code == 200


def test_websocket_requires_api_key(monkeypatch):
    monkeypatch.setattr(settings, "API_KEY", "secret")
    # Startup's background DB init would be cancelled mid-query by this short test
    monkeypatch.setattr("app.main.init_db", AsyncMock())
    with TestClient(app) as c:
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect("/ws/alerts"):
                pass
        with c.websocket_connect("/ws/alerts?api_key=secret") as ws:
            assert ws.receive_json()["event"] == "CONNECTED"


async def test_click_rejects_unknown_token_and_unsafe_scheme(client):
    token = (await _create(client))["tracking_token"]
    bad = await client.get(f"/api/v1/track/click/{token}", params={"url": "javascript:alert(1)"})
    assert bad.status_code == 400
    unknown = await client.get("/api/v1/track/click/nope", params={"url": "https://example.com"})
    assert unknown.status_code == 404


async def test_send_records_before_sending_and_marks_sent(client):
    async def fake_send(**kwargs):
        listed = (await client.get("/api/v1/emails")).json()
        assert [e["status"] for e in listed] == ["SENDING"]

    with patch(BREVO, side_effect=fake_send):
        resp = await client.post("/api/v1/emails/send", data=SEND)
    assert resp.status_code == 201
    assert resp.json()["status"] == "SENT"


@pytest.mark.parametrize("error,status,kept", [
    (HTTPException(502, "rejected"), 502, 0),
    (httpx.ConnectTimeout("x"), 502, 0),
    (httpx.ReadTimeout("x"), 504, 1),
])
async def test_send_failures(client, error, status, kept):
    with patch(BREVO, new_callable=AsyncMock, side_effect=error):
        resp = await client.post("/api/v1/emails/send", data=SEND)
    assert resp.status_code == status
    assert len((await client.get("/api/v1/emails")).json()) == kept


async def test_invalid_input_rejected_before_sending(client):
    with patch(BREVO, new_callable=AsyncMock) as send:
        for change in ({"subject": "x" * 501}, {"recipient_email": "not-an-email"}):
            resp = await client.post("/api/v1/emails/send", data={**SEND, **change})
            assert resp.status_code == 422
    send.assert_not_awaited()


async def test_device_registration_is_stored_once(client):
    for _ in range(2):
        resp = await client.post("/api/v1/devices/register", json={"device_token": "tok"})
    assert resp.json()["active_devices_count"] == 1


async def test_500_does_not_leak_details(monkeypatch):
    monkeypatch.setattr(settings, "DEBUG", False)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        with patch("app.api.v1.emails.generate_tracking_token", side_effect=RuntimeError("secret")):
            resp = await c.post("/api/v1/emails/track", json={"recipient_email": "a@example.com"})
    assert resp.status_code == 500 and "secret" not in resp.text


def test_apple_proxy_detection():
    assert parse_user_agent("Mozilla/5.0")["is_proxy"]
    assert not parse_user_agent("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)")["is_proxy"]
