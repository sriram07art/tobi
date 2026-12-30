"""Automated tests for StudyFlow's installable PWA setup and cache security.

Uses isolated temporary SQLite databases inside pytest `tmp_path`.
Never touches `instance/studyflow.db`.
"""

import re
import struct
from pathlib import Path

import pytest

from app import create_app


def _csrf(client, path="/login") -> str:
    res = client.get(path)
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', res.get_data(as_text=True))
    assert match, f"No CSRF token found at {path}"
    return match.group(1)


def _register_and_login(client, name="Asha Patel", email="asha@university.edu", password="Password1"):
    tok = _csrf(client, "/register")
    client.post(
        "/register",
        data={
            "csrf_token": tok,
            "full_name": name,
            "email": email,
            "password": password,
            "confirm_password": password,
        },
    )
    tok = _csrf(client, "/login")
    res = client.post(
        "/login",
        data={"csrf_token": tok, "email": email, "password": password},
        follow_redirects=False,
    )
    assert res.status_code == 302


def _png_dimensions(raw: bytes) -> tuple[int, int]:
    assert raw[:8] == b"\x89PNG\r\n\x1a\n", "Not a valid PNG file"
    width, height = struct.unpack(">II", raw[16:24])
    return width, height


@pytest.fixture
def app(tmp_path: Path):
    db_path = tmp_path / "test_pwa.db"
    return create_app("testing", config_override={"DATABASE_PATH": str(db_path)})


@pytest.fixture
def client(app):
    return app.test_client()


def test_manifest_json_valid_and_all_icons_accessible(client):
    res = client.get("/manifest.json")
    assert res.status_code == 200
    assert "application/manifest+json" in res.headers.get("Content-Type", "")

    data = res.get_json()
    assert data["name"] == "StudyFlow"
    assert data["short_name"] == "StudyFlow"
    assert data["start_url"] == "/"
    assert data["scope"] == "/"
    assert data["display"] == "standalone"
    assert data["theme_color"] == "#8B5CF6"
    assert data["background_color"] == "#F8FAFC"

    icons = data["icons"]
    assert len(icons) >= 3
    purposes = {(ic["sizes"], ic["purpose"]) for ic in icons}
    assert ("192x192", "any") in purposes
    assert ("512x512", "any") in purposes
    assert ("512x512", "maskable") in purposes

    for ic in icons:
        ic_res = client.get(ic["src"])
        assert ic_res.status_code == 200, f"Icon missing: {ic['src']}"
        assert ic_res.headers.get("Content-Type", "").startswith("image/png")
        w, h = _png_dimensions(ic_res.data)
        expected_w, expected_h = (int(x) for x in ic["sizes"].split("x"))
        assert (w, h) == (expected_w, expected_h)

    # Apple touch icon check (referenced in base.html)
    apple_res = client.get("/static/icons/apple-touch-icon.png")
    assert apple_res.status_code == 200
    assert _png_dimensions(apple_res.data) == (180, 180)


def test_service_worker_headers_and_secure_caching_rules(client):
    res = client.get("/sw.js")
    assert res.status_code == 200
    assert "javascript" in res.headers.get("Content-Type", "").lower()
    assert res.headers.get("Service-Worker-Allowed") == "/"

    cc = res.headers.get("Cache-Control", "").lower()
    assert "no-cache" in cc
    assert "no-store" in cc
    assert "must-revalidate" in cc

    js = res.get_data(as_text=True)
    # Critical security rules present in sw.js
    assert 'request.method !== "GET"' in js
    assert "url.origin !== self.location.origin" in js
    assert 'request.mode === "navigate"' in js
    assert 'cacheControl.includes("no-store")' in js
    assert 'OFFLINE_URL = "/offline"' in js
    # Must never precache private/auth routes or API endpoints
    precache_block = re.search(r"PRECACHE_ASSETS\s*=\s*\[(.*?)\];", js, re.DOTALL)
    assert precache_block, "Missing PRECACHE_ASSETS array"
    assert "OFFLINE_URL" in precache_block.group(1)
    precached_urls = ["/offline"] + re.findall(r'"(/[^"]*)"', precache_block.group(1))
    assert "/offline" in precached_urls
    for forbidden in ("/dashboard", "/login", "/register", "/logout", "/progress/data", "/focus/data", "/health"):
        assert forbidden not in precached_urls

    # Every precached URL must actually respond with HTTP 200.
    for url in precached_urls:
        r = client.get(url)
        assert r.status_code == 200, f"Precached asset returned {r.status_code}: {url}"


def test_offline_page_has_no_private_data_and_is_cacheable(client):
    # Accessible logged out
    r_anon = client.get("/offline")
    assert r_anon.status_code == 200
    html = r_anon.get_data(as_text=True)
    assert "offline" in html.lower()
    assert "Try again" in html
    assert "csrf_token" not in html
    assert "no-store" not in r_anon.headers.get("Cache-Control", "").lower()

    # Still free of private data and cacheable when logged in
    _register_and_login(client, name="Private Student", email="priv@university.edu")
    r_auth = client.get("/offline")
    assert r_auth.status_code == 200
    auth_html = r_auth.get_data(as_text=True)
    assert "Private Student" not in auth_html
    assert "priv@university.edu" not in auth_html
    assert "csrf_token" not in auth_html
    assert "no-store" not in r_auth.headers.get("Cache-Control", "").lower()


def test_base_template_includes_pwa_tags_and_registers_sw(client):
    html = client.get("/login").get_data(as_text=True)
    assert '<link rel="manifest" href="/manifest.json">' in html
    assert 'rel="apple-touch-icon"' in html
    assert 'name="theme-color"' in html
    assert 'name="mobile-web-app-capable"' in html
    assert "/static/js/app.js?v=8" in html

    # Registration happens inside external app.js (strict CSP, zero inline script).
    assert not re.search(r"<script(?![^>]*src=)", html)
    app_js = client.get("/static/js/app.js?v=8").get_data(as_text=True)
    assert "serviceWorker" in app_js
    assert 'register("/sw.js"' in app_js


def test_offline_retry_prevents_stale_cache_and_recovers(client):
    # Offline template preserves href="/" with progressive-enhancement hook & zero inline JS.
    offline_html = client.get("/offline").get_data(as_text=True)
    assert 'href="/"' in offline_html
    assert "data-offline-retry" in offline_html
    assert "data-offline-hint" in offline_html
    assert not re.search(r"<script(?![^>]*src=)", offline_html)

    # Service worker bumps cache version, bypasses HTTP cache on navigation, and
    # returns a fresh 503 no-store Response when serving the offline fallback.
    sw_js = client.get("/sw.js").get_data(as_text=True)
    assert 'CACHE_NAME = "studyflow-static-v2"' in sw_js
    assert "/static/js/app.js?v=8" in sw_js
    assert 'fetch(request, { cache: "no-store" })' in sw_js
    assert "buildOfflineFallbackResponse" in sw_js
    assert 'status: 503' in sw_js
    assert '"Cache-Control": "no-store, no-cache, must-revalidate"' in sw_js

    # External app.js probes /health with cache: "no-store" before reloading/replacing "/".
    app_js = client.get("/static/js/app.js?v=8").get_data(as_text=True)
    assert "[data-offline-retry]" in app_js
    assert 'fetch("/health"' in app_js
    assert 'cache: "no-store"' in app_js
    assert "window.location.reload()" in app_js
    assert "window.location.replace(retryUrl)" in app_js
    assert "Still offline" in app_js


def test_private_routes_remain_uncached_and_csrf_protected(client):
    _register_and_login(client)

    dash = client.get("/dashboard")
    assert dash.status_code == 200
    assert "no-store" in dash.headers.get("Cache-Control", "").lower()

    # API JSON endpoints require auth and are never cached as static assets.
    prog_data = client.get("/progress/data", headers={"Accept": "application/json"})
    assert prog_data.status_code == 200
    focus_data = client.get("/focus/data", headers={"Accept": "application/json"})
    assert focus_data.status_code == 200

    # POST without CSRF is still rejected (400).
    assert client.post("/subjects", data={"name": "No CSRF"}).status_code == 400

    # /health remains healthy.
    health = client.get("/health")
    assert health.status_code == 200
    assert health.get_json() == {
        "status": "ok",
        "database": "sqlite",
        "foreign_keys": True,
        "tables": 7,
    }
