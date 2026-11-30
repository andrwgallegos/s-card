"""Exercise the same /api mount, browser origins and cookie path as the showcase."""
import json
import secrets

from fastapi.testclient import TestClient
import pytest

from scripts.serve_showcase import public_api, site
from app.presenter import COOKIE, EXAMPLE_NOTES, SESSION_SECONDS

BASE = "/api/presenter"


@pytest.fixture
def password(monkeypatch):
    monkeypatch.delenv("SCARD_PRESENTER_NOTES_FILE", raising=False)
    secret = secrets.token_urlsafe(32)
    monkeypatch.setenv("SCARD_PRESENTER_PASSWORD", secret)
    monkeypatch.setenv("SCARD_PUBLIC_DB", "sqlite")
    return secret


def login(client, password, **options):
    return client.post(BASE + "/login", json={"password": password}, **options)


def test_session_lifecycle_through_public_origin(password):
    host = "showcase.example:8443"
    # TLS terminates at the tunnel. The application sees HTTP plus the public host.
    with TestClient(site, base_url="http://" + host, headers={"X-Forwarded-Proto": "https"}) as client:
        assert client.get(BASE + "/notes").status_code == 401
        assert client.get("/presenter_notes.json").status_code == 404
        assert login(client, password, headers={"Origin": "https://other.example"}).status_code == 403
        assert login(client, password, headers={"Origin": "http://" + host}).status_code == 403
        wrong = login(client, "incorrect")
        assert wrong.status_code == 401 and "topics" not in wrong.text
        response = login(client, password, headers={"Origin": "https://" + host})
        header = response.headers["set-cookie"]
        assert response.status_code == 204 and "no-store" in response.headers["cache-control"]
        assert "Path=/api/presenter" in header and "Secure" in header
        assert "HttpOnly" in header and "SameSite=strict" in header
        token = response.cookies[COOKIE]
        # The downstream browser only sends its Secure cookie on an HTTPS request.
        assert client.get(BASE + "/notes").status_code == 401
        public_url = "https://" + host + BASE
        notes = client.get(public_url + "/notes")
        assert notes.status_code == 200 and "no-store" in notes.headers["cache-control"]
        assert notes.json()["topics"] == json.loads(EXAMPLE_NOTES.read_text(encoding="utf-8"))
        assert "Public example pitch" in notes.text
        assert 0 < notes.json()["expires_in"] <= SESSION_SECONDS
        assert client.post(public_url + "/logout", headers={"Origin": "https://other.example"}).status_code == 403
        assert client.post(public_url + "/logout").status_code == 204
        assert client.get(public_url + "/notes", headers={"Cookie": f"{COOKIE}={token}"}).status_code == 401


def test_localhost_and_host_threshold(password, monkeypatch):
    with TestClient(site, base_url="http://127.0.0.1:8695") as client:
        assert login(client, password, headers={"Origin": "http://127.0.0.1:8695"}).status_code == 204
        assert client.get(BASE + "/notes").status_code == 200
        assert login(client, password, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
        assert login(client, password, headers={"Origin": "http://127.0.0.1:5000"}).status_code == 403
    with TestClient(site, base_url="http://192.0.2.10:8680") as client:
        assert login(client, password).status_code == 403
        assert client.get("/api/health").status_code == 200
    for secret in ("", "short", "x" * 6, "x" * 257, " " * 20):
        monkeypatch.setenv("SCARD_PRESENTER_PASSWORD", secret)
        with TestClient(site, base_url="http://localhost") as client:
            disabled = client.get(BASE + "/notes")
            assert disabled.status_code == 503 and "no-store" in disabled.headers["cache-control"]
            assert login(client, password).status_code == 503
            assert client.get("/api/health").status_code == 200


def test_expiry_throttle_and_restart(password):
    with TestClient(site, base_url="http://localhost") as client:
        t = [1000]
        public_api.state.presenter.clock = lambda: t[0]
        for _ in range(10):
            assert login(client, "incorrect").status_code == 401
        blocked = login(client, password)
        assert blocked.status_code == 429 and blocked.headers["retry-after"] == "60"
        t[0] += 60
        assert login(client, password).status_code == 204
        t[0] += SESSION_SECONDS - 5
        assert client.get(BASE + "/notes").json()["expires_in"] == 5
        t[0] += 5
        assert client.get(BASE + "/notes").status_code == 401
        token = login(client, password).cookies[COOKIE]
    with TestClient(site, base_url="http://localhost") as restarted:
        assert restarted.get(BASE + "/notes", headers={"Cookie": f"{COOKIE}={token}"}).status_code == 401


def test_host_password_rotation(monkeypatch):
    # Both values are short credentials entered on the host during this test.
    first, replacement = (secrets.token_hex(4)[:7] for _ in range(2))
    monkeypatch.setenv("SCARD_PUBLIC_DB", "sqlite")
    monkeypatch.setenv("SCARD_PRESENTER_PASSWORD", first)
    with TestClient(site, base_url="http://localhost") as client:
        token = login(client, first).cookies[COOKIE]
    monkeypatch.setenv("SCARD_PRESENTER_PASSWORD", replacement)
    with TestClient(site, base_url="http://localhost") as client:
        assert client.get(BASE + "/notes", headers={"Cookie": f"{COOKIE}={token}"}).status_code == 401
        assert login(client, first).status_code == 401
        assert login(client, replacement).status_code == 204
        assert client.get(BASE + "/notes").status_code == 200


def test_malformed_credentials_do_not_echo_input(password):
    with TestClient(site, base_url="http://localhost") as client:
        assert client.post(BASE + "/login", data={"password": password}).status_code == 415
        assert login(client, "x" * 4096).status_code == 413
        for body in ([], {"password": [password]}, {"password": ""}):
            response = client.post(BASE + "/login", json=body)
            assert response.status_code == 400 and password not in response.text
            assert "no-store" in response.headers["cache-control"]


def test_host_notes_are_private_and_replace_the_public_sample(password, monkeypatch, tmp_path):
    path = tmp_path / "presenter_notes.json"
    sample = json.loads(EXAMPLE_NOTES.read_text(encoding="utf-8"))
    local_marker = secrets.token_hex(16)
    sample[0]["title"] = local_marker
    path.write_text(json.dumps(sample), encoding="utf-8")
    monkeypatch.setenv("SCARD_PRESENTER_NOTES_FILE", str(path))
    with TestClient(site, base_url="http://localhost") as client:
        for url in ("/", "/data/private/presenter_notes.json", "/public/presenter_notes.json", BASE + "/notes"):
            response = client.get(url)
            assert local_marker not in response.text
        assert login(client, password).status_code == 204
        assert client.get(BASE + "/notes").json()["topics"] == sample
        assert client.post(BASE + "/logout").status_code == 204
        assert client.get(BASE + "/notes").status_code == 401


def test_bad_local_notes_leave_the_public_site_available(password, monkeypatch, tmp_path):
    path = tmp_path / "presenter_notes.json"
    monkeypatch.setenv("SCARD_PRESENTER_NOTES_FILE", str(path))
    with TestClient(site, base_url="http://localhost") as client:
        assert login(client, password).status_code == 204
        for content in (None, "broken JSON", "{}", "[]", "[null]"):
            if content is not None:
                path.write_text(content, encoding="utf-8")
            response = client.get(BASE + "/notes")
            assert response.status_code == 503
            assert "topics" not in response.json()
            assert str(path) not in response.text
            assert client.get("/api/ready").status_code == 200
