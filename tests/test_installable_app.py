from __future__ import annotations

import struct


def test_install_assets_do_not_grant_access_to_private_routes(browser):
    response = browser.client.get("/install/manifest.webmanifest")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/manifest+json")
    manifest = response.json()
    assert (manifest["start_url"], manifest["scope"], manifest["display"]) == ("/", "/", "standalone")
    assert "http" not in response.text

    for size in (180, 192, 512):
        icon = browser.client.get(f"/install/icon-{size}.png")
        assert icon.status_code == 200
        assert icon.headers["content-type"] == "image/png"
        assert struct.unpack(">II", icon.content[16:24]) == (size, size)

    login = browser.client.get("/auth/login")
    assert '<link rel="manifest" href="/install/manifest.webmanifest">' in login.text
    assert "manifest-src 'self'" in login.headers["content-security-policy"]
    assert login.headers["cache-control"] == "no-store"

    for path in ("/", "/chart?tab=assets", "/assistant", "/settings/connections"):
        denied = browser.client.get(path, headers={"accept": "text/html"})
        assert denied.status_code == 303
        assert denied.headers["location"] == "/auth/login"
        assert denied.headers["cache-control"] == "no-store"


def test_owner_pages_use_friendly_labels_except_connection_settings(signed_in):
    browser, _, _ = signed_in
    for path in ("/", "/chart?tab=assets", "/assistant", "/settings"):
        response = browser.client.get(path)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert 'aria-label="비서에게 요청하기"' in response.text
        assert "Grok Bot" not in response.text
    assert "<h1>비서 공간</h1>" in browser.client.get("/assistant").text
    assert "<h2>홈 화면에 설치</h2>" in browser.client.get("/settings").text
    assert "<h2>Grok Bot</h2>" in browser.client.get("/settings/connections").text
