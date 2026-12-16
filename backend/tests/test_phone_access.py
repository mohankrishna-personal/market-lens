"""Phone access (decision 94): the phone door needs the pairing key, refuses a few routes, locks out guessing,
and the Mac's own door is unchanged. The listener is simulated (no real network port is opened in tests)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"


@pytest.fixture()
def phone_on(fresh_db, tmp_path, monkeypatch):
    from marketlens.services import phone

    monkeypatch.setenv("MARKETLENS_SECRETS_FILE", str(tmp_path / "secrets.json"))
    phone._state.__init__()                                    # a clean slate for every test
    key = phone.key(create=True)
    phone._state.server, phone._state.port = SimpleNamespace(should_exit=False), phone.PORT     # as if the listener were running
    monkeypatch.setattr(phone, "addresses", lambda: [{"host": "192.168.0.4", "kind": "Wi-Fi or network"}])
    yield key
    phone._state.__init__()


def _clients():
    from fastapi.testclient import TestClient

    from marketlens.app import create_app

    app = create_app("mac-token", schedule=False)
    mac = TestClient(app, base_url="http://127.0.0.1:47819")
    handset = TestClient(app, base_url="http://192.168.0.4:47820")
    return mac, handset


def test_the_phone_door_needs_the_pairing_key_and_the_mac_door_is_unchanged(phone_on):
    mac, handset = _clients()
    with mac, handset:
        assert mac.get("/api/meta/status", headers={"X-ML-Token": "mac-token"}).status_code == 200
        assert mac.get("/api/meta/status", headers={"X-ML-Token": phone_on}).status_code == 401        # the key is phone-only
        r = handset.get("/api/meta/status")
        assert r.status_code == 401 and r.json()["detail"]["phone"] is True and "Phone access" in r.json()["detail"]["message"]
        assert handset.get("/api/meta/status", headers={"X-ML-Token": "mac-token"}).status_code == 401  # the Mac's token is not a key
        ok = handset.get("/api/meta/status", headers={"X-ML-Token": phone_on, "User-Agent": IPHONE})
        assert ok.status_code == 200
        assert handset.get("/health").status_code == 200
        # A phone cannot take a backup, restore, manage phone access, or act on the Mac.
        h = {"X-ML-Token": phone_on, "User-Agent": IPHONE}
        for path in ("/api/backup", "/api/phone", "/api/phone/qr.svg", "/api/native/menubar"):
            assert handset.get(path, headers=h).status_code == 403, path
        assert handset.post("/api/documents/abc/open", headers=h).status_code == 403
        assert handset.put("/api/ai/model", headers=h, json={"model": "x"}).status_code == 403
        status = mac.get("/api/phone", headers={"X-ML-Token": "mac-token"}).json()
        assert status["listening"] and status["clients"][0]["device"] == "iPhone, Safari" and status["clients"][0]["ip"]


def test_guessing_is_locked_out_and_a_reset_unpairs_every_phone(phone_on):
    from marketlens.services import phone

    mac, handset = _clients()
    with mac, handset:
        for _ in range(phone.FAIL_LIMIT - 1):
            assert handset.get("/api/meta/status", headers={"X-ML-Token": "guess"}).status_code == 401
        assert handset.get("/api/meta/status", headers={"X-ML-Token": "guess"}).status_code == 401      # the limit is reached
        locked = handset.get("/api/meta/status", headers={"X-ML-Token": phone_on})
        assert locked.status_code == 429                                                         # even the right key, for a while
        phone._state.locked.clear()
        new = mac.post("/api/phone/reset-key", headers={"X-ML-Token": "mac-token"}).json()
        assert new["paired_key"] and new["clients"] == []
        assert handset.get("/api/meta/status", headers={"X-ML-Token": phone_on}).status_code == 401  # old phones must re-pair
        assert handset.get("/api/meta/status", headers={"X-ML-Token": phone.key()}).status_code == 200


def test_settings_turn_it_on_and_off_and_draw_the_pairing_code(fresh_db, tmp_path, monkeypatch):
    from marketlens.services import phone

    monkeypatch.setenv("MARKETLENS_SECRETS_FILE", str(tmp_path / "secrets.json"))
    phone._state.__init__()
    started = []

    def fake_start(app):
        phone.key(create=True)
        phone._state.server, phone._state.port = SimpleNamespace(should_exit=False), phone.PORT
        started.append(True)
        return phone.status()

    monkeypatch.setattr(phone, "start", fake_start)
    monkeypatch.setattr(phone, "addresses", lambda: [{"host": "192.168.0.4", "kind": "Wi-Fi or network"},
                                                     {"host": "my-mac.local", "kind": "This Mac's name on the network"}])
    mac, _ = _clients()
    h = {"X-ML-Token": "mac-token"}
    with mac:
        off = mac.get("/api/phone", headers=h).json()
        assert off["enabled"] is False and off["listening"] is False and off["addresses"] == []
        assert mac.get("/api/phone/qr.svg", headers=h).status_code == 409
        on = mac.put("/api/phone", headers=h, json={"enabled": True, "keep_awake": False}).json()
        assert started and on["enabled"] and on["listening"] and on["port"] == phone.PORT and on["keep_awake"] is False
        assert [a["url"] for a in on["addresses"]] == ["http://192.168.0.4:47820/", "http://my-mac.local:47820/"]
        svg = mac.get("/api/phone/qr.svg", headers=h)
        assert svg.status_code == 200 and svg.headers["content-type"].startswith("image/svg+xml") and b"<svg" in svg.content
        link = mac.get("/api/phone/link", headers=h).json()["url"]
        assert link == f"http://192.168.0.4:47820/#token={phone.key()}"
        assert mac.get("/api/phone/link", headers=h, params={"host": "my-mac.local"}).json()["url"].startswith("http://my-mac.local:47820/")
        assert phone.settings() == {"enabled": True, "keep_awake": False}                       # remembered for the next launch
        off = mac.put("/api/phone", headers=h, json={"enabled": False}).json()
        assert off["enabled"] is False and off["listening"] is False
    phone._state.__init__()


def test_the_key_lives_in_the_secret_store_not_the_database(fresh_db, tmp_path, monkeypatch):
    import json

    from marketlens.db import sqlite
    from marketlens.services import phone

    store = tmp_path / "secrets.json"
    monkeypatch.setenv("MARKETLENS_SECRETS_FILE", str(store))
    phone._state.__init__()
    k = phone.key(create=True)
    assert len(k) >= 40 and json.loads(store.read_text())[phone.KEY_NAME] == k
    phone._save(True, True)
    assert k not in json.dumps(sqlite.get_setting(phone.SETTING))
    phone._state.__init__()
