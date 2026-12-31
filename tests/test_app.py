"""Regressionstests für MultiScreenSignage (API, Auth, Konfiguration, UI-Verträge)."""
from __future__ import annotations

import copy
import io
import re
from datetime import datetime

import pytest
from werkzeug.security import generate_password_hash

import config_store
import widgets
from conftest import TEST_PASSWORD


def tiny_png() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (4, 4), (200, 80, 40)).save(buf, format="PNG")
    return buf.getvalue()


def upload(client, filename="bild.png", data=None, **form):
    payload = {"file": (io.BytesIO(data if data is not None else tiny_png()), filename)}
    payload.update(form)
    return client.post("/api/upload", data=payload, content_type="multipart/form-data")


def create_text_slide(client, text="Hallo Welt", **extra):
    body = {"text": text, **extra}
    response = client.post("/api/text-slide", json=body)
    assert response.status_code == 200, response.get_json()
    return response.get_json()["id"]


# ── Basis / Sicherheit ──────────────────────────────────────────────────────

def test_health_and_security_headers(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json()["status"] == "ok"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert response.headers["X-Frame-Options"] == "DENY"


def test_admin_responses_are_no_store(auth_client):
    response = auth_client.get("/admin")
    assert response.status_code == 200
    assert response.headers.get("Cache-Control") == "no-store"


def test_default_config_contains_no_default_password():
    assert config_store.DEFAULT_CONFIG["admin_password_hash"] == ""
    assert config_store.DEFAULT_CONFIG["force_password_change"] is False


def test_login_blocked_without_configured_password(client, data_dir):
    config_store.save_config({**copy.deepcopy(config_store.DEFAULT_CONFIG)})
    response = client.get("/admin/login")
    assert b"Kein Admin-Passwort eingerichtet" in response.data
    response = client.post("/admin/login", data={"password": "admin"})
    assert response.status_code == 200
    assert b"Kein Admin-Passwort eingerichtet" in response.data


def test_login_failure_success_and_lockout(client):
    for _ in range(5):
        response = client.post("/admin/login", data={"password": "falsch"})
        assert response.status_code == 200
        assert b"Falsches Passwort" in response.data
    # Nach 5 Fehlversuchen ist die IP gesperrt – auch das richtige Passwort wird abgelehnt
    response = client.post("/admin/login", data={"password": TEST_PASSWORD})
    assert b"Zu viele Fehlversuche" in response.data


def test_login_redirects_and_open_redirect_protection(client):
    response = client.post("/admin/login?next=//evil.example", data={"password": TEST_PASSWORD})
    assert response.status_code == 302 and response.headers["Location"] == "/admin"
    client.get("/admin/logout")
    response = client.post("/admin/login?next=/\\evil.example", data={"password": TEST_PASSWORD})
    assert response.headers["Location"] == "/admin"
    client.get("/admin/logout")
    response = client.post("/admin/login?next=/admin/screens", data={"password": TEST_PASSWORD})
    assert response.headers["Location"] == "/admin/screens"


def test_login_required_redirects_and_api_returns_401(client):
    response = client.get("/admin")
    assert response.status_code == 302 and "/admin/login" in response.headers["Location"]
    response = client.put("/api/playlist", json={"layout": "fullscreen"})
    assert response.status_code == 401
    assert response.get_json()["status"] == "error"


def test_password_change_requires_12_chars(auth_client):
    response = auth_client.put("/api/playlist", json={"admin_password": "kurz1234"})
    assert response.status_code == 400
    assert "12 Zeichen" in response.get_json()["message"]
    response = auth_client.put("/api/playlist", json={"admin_password": "LangesNeuesPasswort1"})
    assert response.status_code == 200
    auth_client.get("/admin/logout")
    assert auth_client.post("/admin/login", data={"password": "LangesNeuesPasswort1"}).status_code == 302


# ── Konfiguration ───────────────────────────────────────────────────────────

def test_config_uses_deepcopy_instead_of_sharing_defaults(client):
    before = copy.deepcopy(config_store.DEFAULT_CONFIG["opening_hours"])
    with config_store.config_transaction() as config:
        config["opening_hours"]["enabled"] = True
        config["opening_hours"]["hours"]["0"] = {"open": "08:00", "close": "18:00"}
    assert config_store.DEFAULT_CONFIG["opening_hours"] == before
    fresh = config_store.load_config()
    assert fresh["opening_hours"]["enabled"] is True
    config_store.CONFIG_FILE.unlink()
    assert config_store.load_config()["opening_hours"] == before


def test_config_merges_new_defaults_into_old_partial_sections(client, data_dir):
    config_store.CONFIG_FILE.write_text(
        '{"opening_hours": {"enabled": true}, "weather_widget": {"enabled": true}}', encoding="utf-8"
    )
    config = config_store.load_config()
    assert config["opening_hours"]["display_mode"] == "banner"
    assert config["opening_hours"]["closed_text"] == "Geschlossen"
    assert config["weather_widget"]["unit"] == "celsius"
    assert config["screens"] == {}


def test_corrupt_config_falls_back_to_defaults(client, data_dir):
    config_store.CONFIG_FILE.write_text("{kaputt", encoding="utf-8")
    config = config_store.load_config()
    assert config["display_duration"] == 8
    assert config["admin_password_hash"] == ""


def test_parse_hhmm_and_schedule_activation():
    assert config_store.parse_hhmm("08:30").hour == 8
    for bad in ("25:00", "12:99", "abc", 12, None):
        with pytest.raises(ValueError):
            config_store.parse_hhmm(bad)
    config = copy.deepcopy(config_store.DEFAULT_CONFIG)
    now = datetime(2026, 12, 31, 10, 0)  # Donnerstag
    config["item_schedule"] = {"x": {"days": [3], "start": "09:00", "end": "11:00"}}
    assert config_store.is_item_active("x", config, now) is True
    assert config_store.is_item_active("x", config, now.replace(hour=12)) is False
    config["item_schedule"]["x"] = {"days": [3], "expires": "2026-12-30"}
    assert config_store.is_item_active("x", config, now) is False
    config["item_schedule"]["x"] = {"start": "22:00", "end": "02:00"}
    assert config_store.is_item_active("x", config, now.replace(hour=23)) is True
    assert config_store.is_item_active("x", config, now.replace(hour=1)) is True
    assert config_store.is_item_active("x", config, now.replace(hour=15)) is False


def test_opening_hours_status_including_midnight():
    config = copy.deepcopy(config_store.DEFAULT_CONFIG)
    config["opening_hours"]["hours"] = {
        "3": {"open": "09:00", "close": "18:00"},   # Donnerstag
        "4": {"open": "22:00", "close": "02:00"},   # Freitag über Mitternacht
    }
    thursday_noon = datetime(2026, 12, 31, 12, 0)  # Do
    assert config_store.compute_hours_status(config, thursday_noon)["open_now"] is True
    friday_late = datetime(2027, 1, 1, 23, 0)
    saturday_early = datetime(2027, 1, 2, 1, 30)
    friday_midday = datetime(2027, 1, 1, 12, 0)
    assert config_store.compute_hours_status(config, friday_late)["open_now"] is True
    assert config_store.compute_hours_status(config, saturday_early)["open_now"] is True
    assert config_store.compute_hours_status(config, friday_midday)["open_now"] is False


# ── Medien / Upload / Löschen ───────────────────────────────────────────────

def test_upload_allowed_and_rejected(auth_client, media_dir):
    response = upload(auth_client, "mein bild.PNG")
    data = response.get_json()
    assert response.status_code == 200 and data["files"] == ["mein_bild.PNG"]
    assert (media_dir / "mein_bild.PNG").is_file()
    config = config_store.load_config()
    assert "mein_bild.PNG" in config["playlist"]
    bad = upload(auth_client, "schad.exe", b"MZ")
    assert bad.status_code == 200
    assert "nicht erlaubt" in bad.get_json()["errors"][0]
    assert not list(media_dir.glob("*.exe"))


def test_upload_path_traversal_is_sanitized(auth_client, media_dir):
    response = upload(auth_client, "../../evil.png")
    files = response.get_json()["files"]
    assert files == ["evil.png"]
    assert (media_dir / "evil.png").is_file()
    assert not (media_dir.parent / "evil.png").exists()


def test_delete_media_cleans_all_references(auth_client, media_dir):
    upload(auth_client, "bild.png")
    slide_id = create_text_slide(auth_client, "Text")
    screen = auth_client.post("/api/screens", json={"name": "Küche"}).get_json()["id"]
    auth_client.put("/api/zone/bild.png", json={"zone": "secondary"})
    auth_client.put(f"/api/screens/{screen}/zone/bild.png", json={"zone": "secondary"})
    auth_client.put(f"/api/screens/{screen}", json={"playlist": ["bild.png", slide_id], "background_image": "bild.png"})
    auth_client.put("/api/playlist", json={"background_image": "bild.png", "playlist": ["bild.png", slide_id]})
    auth_client.put("/api/schedule/bild.png", json={"zone": "secondary", "expires": "2030-01-01"})
    auth_client.post("/api/emergency", json={"media": "bild.png"})

    response = auth_client.delete("/api/media/bild.png")
    assert response.status_code == 200
    assert not (media_dir / "bild.png").exists()
    config = config_store.load_config()
    assert "bild.png" not in config["playlist"]
    assert "bild.png" not in config["item_zone"] and "bild.png" not in config["item_schedule"]
    assert config["background_image"] == ""
    assert config["emergency"] is None
    assert "bild.png" not in config["screens"][screen]["playlist"]
    assert config["screens"][screen]["background_image"] == ""
    # Text-Slide lässt sich genauso löschen
    assert auth_client.delete(f"/api/media/{slide_id}").status_code == 200
    assert slide_id not in config_store.load_config()["text_slides"]


def test_delete_rejects_widget_pseudo_ids(auth_client):
    response = auth_client.delete("/api/media/__widget_weather__")
    assert response.status_code == 400
    assert "deaktivieren" in response.get_json()["message"]


def test_serve_media_blocks_disallowed_and_hidden(auth_client, media_dir):
    upload(auth_client, "bild.png")
    (media_dir / "geheim.txt").write_text("geheim", encoding="utf-8")
    assert auth_client.get("/media/geheim.txt").status_code == 404
    assert auth_client.get("/media/bild.png").status_code == 200
    auth_client.put("/api/playlist", json={"hidden_items": ["bild.png"]})
    auth_client.get("/admin/logout")
    assert auth_client.get("/media/bild.png").status_code == 404
    auth_client.post("/admin/login", data={"password": TEST_PASSWORD})
    assert auth_client.get("/media/bild.png").status_code == 200


def test_media_listing_hides_hidden_files_for_public(auth_client):
    upload(auth_client, "intern.png")
    auth_client.put("/api/playlist", json={"hidden_items": ["intern.png"]})
    public = auth_client.application.test_client()
    names = [m["filename"] for m in public.get("/api/media").get_json()]
    assert "intern.png" not in names
    admin_names = [m["filename"] for m in auth_client.get("/api/media").get_json()]
    assert "intern.png" in admin_names


# ── Text-Slides / Einstellungen / Validierung ───────────────────────────────

def test_text_slide_validation_and_color_sanitizing(auth_client):
    assert auth_client.post("/api/text-slide", json={"text": "  "}).status_code == 400
    slide_id = create_text_slide(auth_client, "Angebot", bg_color="rot; background:url(x)", text_color="#00ff00", icon="🎉")
    slide = config_store.load_config()["text_slides"][slide_id]
    assert slide["bg_color"] == "#111827"  # ungültige Farbe -> Default
    assert slide["text_color"] == "#00ff00"
    assert slide["text"] == "Angebot"
    assert auth_client.put(f"/api/text-slide/{slide_id}", json={"text": ""}).status_code == 400
    assert auth_client.put(f"/api/text-slide/{slide_id}", json={"text": "Neu"}).status_code == 200
    assert auth_client.put("/api/text-slide/unbekannt", json={"text": "x"}).status_code == 404


def test_playlist_put_filters_and_validates(auth_client, media_dir):
    upload(auth_client, "echt.png")
    slide = create_text_slide(auth_client, "Text")
    response = auth_client.put("/api/playlist", json={
        "playlist": ["echt.png", "../../config.json", "gibtsnicht.png", slide, "__widget_weather__", 42],
        "layout": "grid_4",
        "transition": "slide",
        "display_duration": 99999,
        "background_color": "nicht-farbe",
        "background_image": "gibtsnicht.png",
    })
    assert response.status_code == 400  # ungültiges Hintergrundbild
    response = auth_client.put("/api/playlist", json={
        "playlist": ["echt.png", "../../config.json", "gibtsnicht.png", slide, "__widget_weather__", 42],
        "layout": "grid_4",
        "transition": "slide",
        "display_duration": 99999,
        "background_color": "nicht-farbe",
    })
    assert response.status_code == 200
    config = config_store.load_config()
    assert config["playlist"] == ["echt.png", slide]
    assert config["layout"] == "grid_4"
    assert config["transition"] == "slide"
    assert config["display_duration"] == 3600
    assert config["background_color"] == "#000000"
    assert auth_client.put("/api/playlist", json={"layout": "quatsch"}).status_code == 400
    assert auth_client.put("/api/playlist", json={"transition": "warp"}).status_code == 400
    assert auth_client.put("/api/playlist", json={"playlist": "keine liste"}).status_code == 400
    assert auth_client.put("/api/playlist", json={"background_image": "echt.png"}).status_code == 200


def test_api_playlist_get_hides_password_fields(auth_client):
    data = auth_client.get("/api/playlist").get_json()
    assert "admin_password_hash" not in data
    assert "admin_password" not in data
    assert "force_password_change" not in data
    assert "media" in data


# ── Widgets ─────────────────────────────────────────────────────────────────

def test_weather_widget_disable_with_empty_coordinates(auth_client):
    """Regression: Speichern mit leerem Feld und enabled=false schlug früher mit 400 fehl."""
    response = auth_client.put("/api/widgets/weather", json={
        "enabled": False, "latitude": "", "longitude": "", "location_name": "",
        "unit": "celsius", "bg_color": "#1d4ed8", "text_color": "#ffffff",
    })
    assert response.status_code == 200
    assert config_store.load_config()["weather_widget"]["enabled"] is False


def test_weather_widget_validation_and_playlist(auth_client):
    base = {"enabled": True, "latitude": "49.48", "longitude": "9.77", "unit": "celsius"}
    assert auth_client.put("/api/widgets/weather", json={**base, "latitude": "", "longitude": ""}).status_code == 400
    assert auth_client.put("/api/widgets/weather", json={**base, "latitude": "abc", "longitude": "9"}).status_code == 400
    assert auth_client.put("/api/widgets/weather", json={**base, "latitude": "95", "longitude": "9"}).status_code == 400
    assert auth_client.put("/api/widgets/weather", json=base).status_code == 200
    config = config_store.load_config()
    assert config["weather_widget"]["enabled"] is True
    assert config["weather_widget"]["latitude"] == 49.48
    assert config_store.WEATHER_WIDGET_ID in config["playlist"]
    # Deaktivieren entfernt die Pseudo-ID aus allen Playlists/Zonen
    screen = auth_client.post("/api/screens", json={"name": "S"}).get_json()["id"]
    auth_client.put(f"/api/screens/{screen}", json={"playlist": [config_store.WEATHER_WIDGET_ID]})
    assert auth_client.put("/api/widgets/weather", json={"enabled": False}).status_code == 200
    config = config_store.load_config()
    assert config_store.WEATHER_WIDGET_ID not in config["playlist"]
    assert config_store.WEATHER_WIDGET_ID not in config["screens"][screen]["playlist"]


def test_widget_validations(auth_client):
    assert auth_client.put("/api/widgets/countdown", json={"enabled": True, "target_datetime": ""}).status_code == 400
    assert auth_client.put("/api/widgets/countdown", json={"enabled": True, "target_datetime": "morgen"}).status_code == 400
    assert auth_client.put("/api/widgets/countdown", json={"enabled": True, "target_datetime": "2030-01-01T12:00"}).status_code == 200
    assert auth_client.put("/api/widgets/transit", json={"enabled": True, "station_id": ""}).status_code == 400
    assert auth_client.put("/api/widgets/transit", json={"enabled": False, "base_url": "http://insecure.example"}).status_code == 400
    assert auth_client.put("/api/widgets/transit", json={"enabled": True, "station_id": "123", "max_results": 99}).status_code == 200
    assert config_store.load_config()["transit_widget"]["max_results"] == 8
    assert auth_client.put("/api/widgets/qr", json={"enabled": True, "url": ""}).status_code == 400
    assert auth_client.put("/api/widgets/qr", json={"enabled": True, "url": "https://example.com", "label": "Test"}).status_code == 200
    assert auth_client.put("/api/widgets/rss-ticker", json={"enabled": True, "feed_url": "ftp://x"}).status_code == 400
    assert auth_client.put("/api/widgets/rss-ticker", json={"enabled": True, "custom_text": "Hi", "speed": 5}).status_code == 200
    assert config_store.load_config()["rss_ticker"]["speed"] == 15
    assert auth_client.get("/api/widgets/transit/search?q=ab&base_url=ftp://x").status_code == 400


def test_opening_hours_validation_and_slide_mode(auth_client):
    assert auth_client.put("/api/opening-hours", json={"enabled": True, "hours": {"0": "kaputt"}}).status_code == 400
    assert auth_client.put("/api/opening-hours", json={"enabled": True, "hours": {"0": {"open": "25:00", "close": "18:00"}}}).status_code == 400
    response = auth_client.put("/api/opening-hours", json={
        "enabled": True, "display_mode": "slide",
        "hours": {"0": {"open": "08:00", "close": "18:00"}},
    })
    assert response.status_code == 200
    assert config_store.HOURS_WIDGET_ID in config_store.load_config()["playlist"]
    # Banner-Modus entfernt das rotierende Element wieder
    assert auth_client.put("/api/opening-hours", json={"enabled": True, "display_mode": "banner", "hours": {}}).status_code == 200
    assert config_store.HOURS_WIDGET_ID not in config_store.load_config()["playlist"]


def test_schedule_endpoint_validation(auth_client):
    upload(auth_client, "bild.png")
    assert auth_client.put("/api/schedule/bild.png", json={"start": "10:00"}).status_code == 200
    assert auth_client.put("/api/schedule/bild.png", json={"start": "10:00", "end": "99:00"}).status_code == 400
    assert auth_client.put("/api/schedule/bild.png", json={"expires": "morgen"}).status_code == 400
    assert auth_client.put("/api/schedule/bild.png", json={"days": ["x"]}).status_code == 400
    assert auth_client.put("/api/schedule/bild.png", json={"days": [0, 2], "start": "08:00", "end": "12:00", "expires": "2030-01-01"}).status_code == 200
    rule = config_store.load_config()["item_schedule"]["bild.png"]
    assert rule == {"days": [0, 2], "start": "08:00", "end": "12:00", "expires": "2030-01-01"}
    assert auth_client.delete("/api/schedule/bild.png").status_code == 200
    assert "bild.png" not in config_store.load_config()["item_schedule"]
    assert auth_client.put("/api/schedule/gibtsnicht.png", json={"days": [0]}).status_code == 404


def test_qr_widget_item_includes_colors(auth_client):
    assert auth_client.put("/api/widgets/qr", json={"enabled": True, "url": "https://example.com", "label": "Menü"}).status_code == 200
    item = widgets.build_qr_widget_item(config_store.load_config())
    assert item and item["type"] == "image" and item["url"].startswith("data:image/png;base64,")
    assert item["bg_color"] == "#111827" and item["text_color"] == "#ffffff"


def test_transit_parser_handles_z_suffix():
    parsed = widgets._parse_iso_datetime("2026-12-31T12:00:00Z")
    assert parsed is not None and parsed.tzinfo is not None


# ── Screens / Zonen / Manifest / Player ─────────────────────────────────────

def test_screen_crud_duplicate_and_zone(auth_client):
    upload(auth_client, "eins.png")
    upload(auth_client, "zwei.png")
    response = auth_client.post("/api/screens", json={"name": "  Speisekarte  "})
    screen_id = response.get_json()["id"]
    assert response.status_code == 200
    assert auth_client.get(f"/player/{screen_id}").status_code == 200
    assert auth_client.get(f"/player/{screen_id}/manifest.webmanifest").status_code == 200

    response = auth_client.put(f"/api/screens/{screen_id}", json={
        "playlist": ["eins.png", "zwei.png"], "layout": "split_2up",
        "display_duration": 5, "transition": "fade", "shuffle": True,
    })
    assert response.status_code == 200
    # Zonen-Endpunkt schreibt in den Screen, nicht in den Standard-Screen
    assert auth_client.put(f"/api/screens/{screen_id}/zone/eins.png", json={"zone": "secondary"}).status_code == 200
    assert auth_client.put("/api/zone/zwei.png", json={"zone": "secondary"}).status_code == 200
    config = config_store.load_config()
    assert config["screens"][screen_id]["item_zone"] == {"eins.png": "secondary"}
    assert config["item_zone"] == {"zwei.png": "secondary"}

    duplicate = auth_client.post(f"/api/screens/{screen_id}/duplicate")
    dup_id = duplicate.get_json()["id"]
    dup = config_store.load_config()["screens"][dup_id]
    assert dup["name"] == "Speisekarte (Kopie)"
    assert dup["playlist"] == ["eins.png", "zwei.png"]
    assert dup["item_zone"] == {"eins.png": "secondary"}

    assert auth_client.put(f"/api/screens/{screen_id}", json={"layout": "quatsch"}).status_code == 400
    assert auth_client.put(f"/api/screens/{screen_id}", json={"transition": "warp"}).status_code == 400
    assert auth_client.put(f"/api/screens/{screen_id}", json={"background_image": "gibtsnicht.png"}).status_code == 400
    assert auth_client.put(f"/api/screens/{screen_id}", json={"background_image": "eins.png"}).status_code == 200
    assert auth_client.put("/api/screens/scr_unbekannt", json={"name": "x"}).status_code == 404
    assert auth_client.delete(f"/api/screens/{dup_id}").status_code == 200
    assert auth_client.get(f"/player/{dup_id}").status_code == 404


def test_screen_edit_page_wires_zone_select(auth_client):
    """Regression: die Bereichs-Auswahl im Screen-Editor war nicht an JS gebunden."""
    screen_id = auth_client.post("/api/screens", json={"name": "Test"}).get_json()["id"]
    html = auth_client.get(f"/admin/screens/{screen_id}").get_data(as_text=True)
    assert "zone-sel" in html
    assert "setZoneSel" in html
    assert "addEventListener('change'" in html
    assert "onclick=\"del('" not in html
    assert 'onclick="moveItem(' not in html
    assert 'onclick="addItem(' not in html


def test_screens_page_escapes_user_names(auth_client):
    auth_client.post("/api/screens", json={"name": "<script>alert(1)</script>"})
    auth_client.post("/api/screens", json={"name": "O'Brien's Küche"})
    html = auth_client.get("/admin/screens").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "O&#39;Brien&#39;s Küche" in html
    assert "\\u003cscript\\u003ealert(1)" in html  # tojson im JS-Block
    assert "onclick=\"deleteScreen('" not in html


def test_manifest_and_pwa_assets(auth_client):
    manifest = auth_client.get("/player/manifest.webmanifest").get_json()
    assert manifest["name"] and manifest["short_name"]
    assert manifest["start_url"] == "/player"
    assert manifest["scope"] == "/player"
    assert manifest["display"] == "standalone"
    assert "fullscreen" in manifest["display_override"]
    purposes = {icon["purpose"] for icon in manifest["icons"]}
    assert {"any", "maskable"} <= purposes
    sizes = {icon["sizes"] for icon in manifest["icons"]}
    assert {"192x192", "512x512"} <= sizes
    sw = auth_client.get("/player/sw.js")
    assert sw.status_code == 200
    assert sw.headers["Service-Worker-Allowed"] == "/player"
    assert "no-cache" in sw.headers["Cache-Control"]
    assert b"/api/player/next" in sw.data
    for asset in ("icon-192.png", "icon-512.png", "icon-maskable-512.png", "apple-touch-icon-180.png", "app.css", "sw.js"):
        response = auth_client.get(f"/static/{asset}")
        assert response.status_code == 200, asset
    assert auth_client.get("/player/scr_unbekannt/manifest.webmanifest").status_code == 404
    html = auth_client.get("/player").get_data(as_text=True)
    assert "apple-touch-icon-180.png" in html
    assert "viewport-fit=cover" in html
    assert "/player/sw.js" in html


def test_player_next_no_server_side_shuffle(auth_client):
    """Regression: Zufallswiedergabe mischte die Reihenfolge bei jedem Poll neu."""
    for name in ("a.png", "b.png", "c.png", "d.png"):
        upload(auth_client, name)
    auth_client.put("/api/playlist", json={"playlist": ["a.png", "b.png", "c.png", "d.png"], "shuffle": True})
    first = auth_client.get("/api/player/next").get_json()
    assert first["shuffle"] is True
    order = [item["filename"] for item in first["items"]]
    for _ in range(5):
        again = [item["filename"] for item in auth_client.get("/api/player/next").get_json()["items"]]
        assert again == order


def test_player_next_hides_hidden_and_scheduled_items(auth_client):
    upload(auth_client, "immer.png")
    upload(auth_client, "versteckt.png")
    upload(auth_client, "abgelaufen.png")
    upload(auth_client, "zeitplan.png")
    auth_client.put("/api/playlist", json={
        "playlist": ["immer.png", "versteckt.png", "abgelaufen.png", "zeitplan.png"],
        "hidden_items": ["versteckt.png"],
    })
    auth_client.put("/api/schedule/abgelaufen.png", json={"expires": "2020-01-01"})
    today = datetime.now().weekday()
    auth_client.put("/api/schedule/zeitplan.png", json={"days": [(today + 1) % 7]})
    names = [item["filename"] for item in auth_client.get("/api/player/next").get_json()["items"]]
    assert names == ["immer.png"]


def test_player_next_zones_and_layout(auth_client):
    for name in ("m.png", "s.png", "t.png", "f.png"):
        upload(auth_client, name)
    auth_client.put("/api/playlist", json={
        "playlist": ["m.png", "s.png", "t.png", "f.png"], "layout": "grid_4",
    })
    auth_client.put("/api/zone/s.png", json={"zone": "secondary"})
    auth_client.put("/api/zone/t.png", json={"zone": "third"})
    auth_client.put("/api/zone/f.png", json={"zone": "fourth"})
    data = auth_client.get("/api/player/next").get_json()
    zones = {item["filename"]: item["zone"] for item in data["items"]}
    assert zones == {"m.png": "main", "s.png": "secondary", "t.png": "third", "f.png": "fourth"}
    assert data["layout"] == "grid_4"
    # Layout auf Vollbild: Zonen klemmen auf main, nichts verschwindet
    auth_client.put("/api/playlist", json={"layout": "fullscreen"})
    data = auth_client.get("/api/player/next").get_json()
    assert {item["zone"] for item in data["items"]} == {"main"}


def test_player_next_emergency_override(auth_client):
    upload(auth_client, "normal.png")
    auth_client.put("/api/playlist", json={"playlist": ["normal.png"], "layout": "grid_4"})
    assert auth_client.post("/api/emergency", json={"text": "Wegen Sturm geschlossen"}).status_code == 200
    data = auth_client.get("/api/player/next").get_json()
    assert data["layout"] == "fullscreen"
    assert len(data["items"]) == 1 and data["items"][0]["text"] == "Wegen Sturm geschlossen"
    assert data["shuffle"] is False
    assert auth_client.delete("/api/emergency").status_code == 200
    data = auth_client.get("/api/player/next").get_json()
    assert [item["filename"] for item in data["items"]] == ["normal.png"]
    assert auth_client.post("/api/emergency", json={"media": "gibtsnicht.png"}).status_code == 404
    assert auth_client.post("/api/emergency", json={"text": ""}).status_code == 400


def test_player_next_unknown_screen_is_json_404(client):
    response = client.get("/api/player/next/scr_unbekannt")
    assert response.status_code == 404
    assert response.get_json()["status"] == "error"


def test_player_pages_for_unknown_screen_render_error_page(client):
    response = client.get("/player/scr_unbekannt")
    assert response.status_code == 404
    assert response.content_type.startswith("text/html")
    assert "Screen nicht gefunden" in response.get_data(as_text=True)


def test_status_endpoint(auth_client):
    assert auth_client.get("/api/status").get_json()["seconds_ago"] is None
    auth_client.get("/api/player/next")
    after = auth_client.get("/api/status").get_json()
    assert after["seconds_ago"] is not None and after["seconds_ago"] >= 0
    assert auth_client.get("/api/status/scr_unbekannt").status_code == 404


def test_status_exposes_server_time_timezone_and_iso_offset(auth_client):
    data = auth_client.get("/api/status").get_json()
    assert re.match(r"^\d{2}:\d{2}:\d{2}$", data["server_time"])
    assert data["server_timezone"]
    assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}[+-]\d{2}:\d{2}$", data["server_now"])
    assert data["seconds_ago"] is None


def test_admin_renders_initial_server_time_and_sync_data(auth_client):
    html = auth_client.get("/admin").get_data(as_text=True)
    assert re.search(r'id="serverTimeValue">\d{2}:\d{2}:\d{2}<', html)
    assert "data-server-now=" in html
    assert "data-server-tz=" in html
    assert 'id="serverTimeValue">–<' not in html
    assert "pollServerTime" in html and "applyServerClock" in html


# ── Seiten / UI-Verträge ────────────────────────────────────────────────────

def test_pages_render_without_external_resources(auth_client):
    for path in ("/admin", "/admin/widgets", "/admin/screens"):
        response = auth_client.get(path)
        assert response.status_code == 200, path
        html = response.get_data(as_text=True)
        assert "app.css" in html
        assert "via.placeholder" not in html
        assert "fonts.googleapis" not in html
        assert "cdn." not in html.lower()
    login_html = auth_client.application.test_client().get("/admin/login").get_data(as_text=True)
    assert "autocomplete=\"current-password\"" in login_html
    assert "app.css" in login_html


def test_admin_page_buttons_do_not_interpolate_filenames_into_js(auth_client):
    upload(auth_client, "bild.png")
    html = auth_client.get("/admin").get_data(as_text=True)
    assert "onclick=\"del('" not in html
    assert "openSchedule('" not in html
    assert "this.closest('.media-item').dataset.filename" in html


def test_widgets_page_has_no_innerhtml_with_api_data(auth_client):
    html = auth_client.get("/admin/widgets").get_data(as_text=True)
    assert "row.innerHTML" not in html
    assert "loc.name" in html


def test_error_pages_and_413(auth_client):
    response = auth_client.get("/gibt-es-nicht")
    assert response.status_code == 404 and response.content_type.startswith("text/html")
    assert "Zur Admin-Oberfläche" in response.get_data(as_text=True)
    api_response = auth_client.get("/api/gibt-es-nicht")
    assert api_response.status_code == 404 and api_response.is_json
    original = auth_client.application.config["MAX_CONTENT_LENGTH"]
    try:
        auth_client.application.config["MAX_CONTENT_LENGTH"] = 10
        too_large = auth_client.post("/api/upload", data={"file": (io.BytesIO(b"x" * 50), "x.png")},
                                     content_type="multipart/form-data")
        assert too_large.status_code == 413
        assert "zu groß" in too_large.get_json()["message"]
    finally:
        auth_client.application.config["MAX_CONTENT_LENGTH"] = original
