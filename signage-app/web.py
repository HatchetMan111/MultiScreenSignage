"""Web-Seiten: Login, Admin-UI, Player-Seiten, Manifest, Service Worker, Medien."""
from __future__ import annotations

import json
from datetime import date, datetime

from flask import (
    Blueprint, current_app, jsonify, redirect, render_template, request,
    send_from_directory, session, url_for,
)
from werkzeug.security import check_password_hash

from auth import (
    LOGIN_LOCKOUT_SECONDS, clear_login_failures, is_login_locked, login_required,
    register_login_failure, remaining_attempts, safe_next_url,
)
from config_store import (
    LAYOUT_ALLOWED_ZONES, LAYOUT_LABELS, MEDIA_DIR, VALID_LAYOUTS, ZONE_LABELS,
    is_item_active, load_config, resolve_screen, server_time_payload, valid_layout,
)
from media import get_media_files

web = Blueprint("web", __name__)


# ── Öffentliche Seiten ──────────────────────────────────────────────────────

@web.route("/")
def index():
    return redirect(url_for("web.admin"))


@web.route("/health")
def health():
    return jsonify({"status": "ok", "service": "multiscreensignage"})


@web.route("/admin/login", methods=["GET", "POST"])
def login():
    if session.get("admin_logged_in"):
        return redirect(url_for("web.admin"))
    config = load_config()
    error = None
    from auth import _client_ip
    ip = _client_ip()
    password_hash = config.get("admin_password_hash", "")
    next_url = safe_next_url(request.args.get("next"), url_for("web.admin"))
    if request.method == "GET" and not password_hash:
        error = ("Kein Admin-Passwort eingerichtet. Bitte den Installer erneut "
                 "ausführen oder SIGNAGE_ADMIN_PASSWORD setzen und den Dienst neu starten.")
    if request.method == "POST":
        if not password_hash:
            error = ("Kein Admin-Passwort eingerichtet. Bitte den Installer erneut "
                     "ausführen oder SIGNAGE_ADMIN_PASSWORD setzen und den Dienst neu starten.")
        elif is_login_locked(ip):
            error = f"Zu viele Fehlversuche. Bitte {LOGIN_LOCKOUT_SECONDS // 60} Minuten warten."
        else:
            password = request.form.get("password", "")
            if check_password_hash(password_hash, password):
                clear_login_failures(ip)
                session.clear()
                session["admin_logged_in"] = True
                session.permanent = True
                return redirect(next_url)
            register_login_failure(ip)
            remaining = remaining_attempts(ip)
            error = f"Falsches Passwort – noch {remaining} Versuch(e), bevor eine Pause nötig ist."
    return render_template("login.html", error=error, next=next_url)


@web.route("/admin/logout")
def logout():
    session.clear()
    return redirect(url_for("web.login"))


@web.route("/admin")
@login_required
def admin():
    config = load_config()
    media = get_media_files()
    schedules = config.get("item_schedule", {}) if isinstance(config.get("item_schedule"), dict) else {}
    zones = config.get("item_zone", {}) if isinstance(config.get("item_zone"), dict) else {}
    now = datetime.now()
    for item in media:
        rule = schedules.get(item["filename"])
        item["has_schedule"] = bool(rule)
        item["expired"] = False
        if isinstance(rule, dict) and rule.get("expires"):
            try:
                item["expired"] = now.date() > date.fromisoformat(str(rule["expires"]))
            except ValueError:
                pass
        item["zone"] = zones.get(item["filename"], "main")
        item["editable"] = item["type"] == "text" and not item["filename"].startswith("__")
        item["deletable"] = not item["filename"].startswith("__")

    layout = valid_layout(config.get("layout"))
    hidden = set(config.get("hidden_items", [])) if isinstance(config.get("hidden_items"), list) else set()
    allowed_zones = LAYOUT_ALLOWED_ZONES.get(layout, ("main",))
    stats = {zone: [0, 0] for zone in allowed_zones}  # zone -> [total, aktiv]
    playlist = config.get("playlist", [])
    if not isinstance(playlist, list):
        playlist = []
    for name in playlist:
        if not isinstance(name, str) or name in hidden:
            continue
        zone = zones.get(name, "main")
        if zone not in allowed_zones:
            zone = "main"
        active = is_item_active(name, config, now)
        stats[zone][0] += 1
        if active:
            stats[zone][1] += 1

    playlist_warnings = []
    if not config.get("emergency"):
        for zone in allowed_zones:
            total, active = stats[zone]
            label = ZONE_LABELS[zone]
            if total == 0:
                if zone == "main":
                    playlist_warnings.append("Der Haupt-Bereich ist leer – lade Medien hoch.")
                elif layout == "grid_4":
                    playlist_warnings.append(
                        f"„{label}“ ist leer – zieh unten Medien in das zugehörige Raster-Feld."
                    )
                else:
                    playlist_warnings.append(
                        "Der Sekundär-Bereich ist noch leer – zieh unten Medien ins Tray, damit dort etwas läuft."
                    )
            elif active == 0:
                playlist_warnings.append(
                    f"Aktuell werden 0 von {total} Elementen in „{label}“ angezeigt – vermutlich greift gerade ein Zeitplan (⏰)."
                )

    if layout == "fullscreen":
        tray_zones = []
    elif layout == "grid_4":
        tray_zones = [
            ("secondary", "Feld 2 · oben rechts"),
            ("third", "Feld 3 · unten links"),
            ("fourth", "Feld 4 · unten rechts"),
        ]
    else:
        tray_zones = [("secondary", "Sekundär-Bereich")]

    weekday_labels = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
    oh = config.get("opening_hours", {}) if isinstance(config.get("opening_hours"), dict) else {}
    oh_display_mode = oh.get("display_mode", "banner")
    if oh_display_mode not in ("banner", "slide", "off"):
        oh_display_mode = "banner"
    oh_hours = oh.get("hours", {}) if isinstance(oh.get("hours"), dict) else {}
    oh_days = []
    for i, label in enumerate(weekday_labels):
        day = oh_hours.get(str(i))
        oh_days.append({
            "idx": i, "label": label,
            "open": day.get("open") if isinstance(day, dict) else "",
            "close": day.get("close") if isinstance(day, dict) else "",
            "closed": not isinstance(day, dict),
        })

    player_url = request.host_url.rstrip("/") + "/player"
    server_time = server_time_payload(now)
    return render_template("admin.html", media=media, config=config, player_url=player_url,
                           playlist_warnings=playlist_warnings, oh_days=oh_days,
                           oh_display_mode=oh_display_mode, tray_zones=tray_zones,
                           server_time=server_time["server_time"],
                           server_timezone=server_time["server_timezone"],
                           server_now=server_time["server_now"])


@web.route("/admin/widgets")
@login_required
def admin_widgets():
    config = load_config()
    from widgets import QRCODE_AVAILABLE
    return render_template(
        "admin_widgets.html",
        weather=config.get("weather_widget", {}),
        countdown=config.get("countdown_widget", {}),
        transit=config.get("transit_widget", {}),
        qr=config.get("qr_widget", {}),
        rss=config.get("rss_ticker", {}),
        qrcode_available=QRCODE_AVAILABLE,
    )


@web.route("/admin/screens")
@login_required
def admin_screens():
    config = load_config()
    from state import snapshot as last_seen_snapshot
    seen = last_seen_snapshot()
    base_url = request.host_url.rstrip("/")
    now = datetime.now()

    def _seconds_ago(screen_id):
        ts = seen.get(screen_id)
        return None if ts is None else round((now - ts).total_seconds())

    def _layout_label(screen_id):
        try:
            layout = resolve_screen(config, screen_id).get("layout", "fullscreen")
        except KeyError:
            layout = "fullscreen"
        return LAYOUT_LABELS.get(layout if layout in VALID_LAYOUTS else "fullscreen", "Vollbild")

    screens = [{
        "id": "default", "name": "Standard-Screen",
        "url": f"{base_url}/player",
        "seconds_ago": _seconds_ago("default"),
        "item_count": len(config.get("playlist", []) or []),
        "layout_label": _layout_label("default"),
    }]
    for screen_id, screen in (config.get("screens") or {}).items():
        if not isinstance(screen, dict):
            continue
        screens.append({
            "id": screen_id, "name": screen.get("name", screen_id),
            "url": f"{base_url}/player/{screen_id}",
            "seconds_ago": _seconds_ago(screen_id),
            "item_count": len(screen.get("playlist", []) or []),
            "layout_label": _layout_label(screen_id),
        })
    from widgets import QRCODE_AVAILABLE
    return render_template("admin_screens.html", screens=screens,
                           qrcode_available=QRCODE_AVAILABLE)


@web.route("/admin/screens/<screen_id>")
@login_required
def admin_screen_edit(screen_id):
    config = load_config()
    screens = config.get("screens", {}) if isinstance(config.get("screens"), dict) else {}
    if screen_id not in screens or not isinstance(screens[screen_id], dict):
        return render_template("error.html", title="Screen nicht gefunden",
                               message="Diesen Screen gibt es nicht (mehr). Vielleicht wurde er gelöscht."), 404
    screen = resolve_screen(config, screen_id)
    media = get_media_files()
    playlist = screen.get("playlist", []) if isinstance(screen.get("playlist"), list) else []
    by_name = {item["filename"]: item for item in media}
    ordered = [by_name[name] for name in playlist if name in by_name]
    ordered.extend(item for item in media if item["filename"] not in playlist)
    player_url = request.host_url.rstrip("/") + f"/player/{screen_id}"
    screen_zones = screens[screen_id].get("item_zone", {})
    if not isinstance(screen_zones, dict):
        screen_zones = {}
    return render_template(
        "admin_screen_edit.html", screen_id=screen_id, screen=screen,
        media=ordered, playlist=playlist, player_url=player_url,
        screen_zones=screen_zones,
    )


# ── Player-Seiten / PWA ─────────────────────────────────────────────────────

@web.route("/player")
def player():
    config = load_config()
    return render_template("player.html", config=config, screen_id=None)


@web.route("/player/<screen_id>")
def player_screen(screen_id):
    config = load_config()
    screens = config.get("screens", {}) if isinstance(config.get("screens"), dict) else {}
    if screen_id not in screens:
        return render_template("error.html", title="Screen nicht gefunden",
                               message="Dieser Player-Link gehört zu keinem Screen (mehr). "
                                       "Bitte im Admin-Bereich unter „Screens“ die aktuelle URL prüfen."), 404
    return render_template("player.html", config=config, screen_id=screen_id)


def _build_manifest(screen_id: str | None):
    """Web-App-Manifest für den Kiosk-Modus (Zum Home-Bildschirm hinzufügen).
    Pro Screen ein eigenes Manifest, damit start_url/scope auf den richtigen
    Screen zeigen. display_override: fullscreen wo unterstützt, sonst standalone."""
    if screen_id:
        start_url = url_for("web.player_screen", screen_id=screen_id)
    else:
        start_url = url_for("web.player")
    manifest = {
        "id": start_url,
        "name": "MultiScreenSignage – Player",
        "short_name": "Signage",
        "description": "Digital-Signage-Player: zeigt Playlist, Widgets und Notfallmeldungen im Kiosk-Modus.",
        "lang": "de",
        "start_url": start_url,
        "scope": start_url.rstrip("/"),
        "display": "standalone",
        "display_override": ["fullscreen", "standalone"],
        "orientation": "any",
        "background_color": "#000000",
        "theme_color": "#000000",
        "icons": [
            {"src": url_for("static", filename="icon-192.png"), "sizes": "192x192",
             "type": "image/png", "purpose": "any"},
            {"src": url_for("static", filename="icon-512.png"), "sizes": "512x512",
             "type": "image/png", "purpose": "any"},
            {"src": url_for("static", filename="icon-maskable-512.png"), "sizes": "512x512",
             "type": "image/png", "purpose": "maskable"},
        ],
    }
    response = current_app.response_class(
        response=json.dumps(manifest), status=200, mimetype="application/manifest+json"
    )
    response.headers["Cache-Control"] = "no-cache"
    return response


@web.route("/player/manifest.webmanifest")
def player_manifest():
    return _build_manifest(None)


@web.route("/player/<screen_id>/manifest.webmanifest")
def player_manifest_screen(screen_id):
    config = load_config()
    screens = config.get("screens", {}) if isinstance(config.get("screens"), dict) else {}
    if screen_id not in screens:
        return jsonify({"status": "error", "message": "Screen nicht gefunden"}), 404
    return _build_manifest(screen_id)


@web.route("/player/sw.js")
def player_service_worker():
    """Service Worker für Offline-App-Shell + PWA-Installierbarkeit.
    Ausgeliefert unter /player/sw.js mit Scope /player (deckt /player und
    /player/<screen_id> ab). no-cache, damit Updates ankommen."""
    sw_path = current_app.root_path + "/static/sw.js"
    with open(sw_path, encoding="utf-8") as fh:
        source = fh.read()
    response = current_app.response_class(source, status=200, mimetype="application/javascript")
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response.headers["Service-Worker-Allowed"] = "/player"
    return response


@web.route("/media/<path:filename>")
def serve_media(filename):
    from media import ALLOWED_EXTENSIONS
    from pathlib import Path
    safe = Path(filename).name
    if Path(safe).suffix.lower() not in ALLOWED_EXTENSIONS:
        return render_template("error.html", title="Nicht gefunden",
                               message="Diese Datei gibt es nicht."), 404
    if not session.get("admin_logged_in"):
        hidden = load_config().get("hidden_items", [])
        if isinstance(hidden, list) and safe in hidden:
            return render_template("error.html", title="Nicht gefunden",
                                   message="Diese Datei gibt es nicht."), 404
    return send_from_directory(str(MEDIA_DIR), safe, max_age=3600)
