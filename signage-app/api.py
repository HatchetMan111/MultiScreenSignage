"""JSON-API: Medien, Playlist, Screens, Zeitpläne, Widgets und Player-Daten."""
from __future__ import annotations

import copy
import io
import secrets
from datetime import date, datetime
from pathlib import Path

from flask import Blueprint, jsonify, request, send_file, url_for
from werkzeug.security import generate_password_hash

import state
from auth import api_login_required
from config_store import (
    COUNTDOWN_WIDGET_ID, HOURS_WIDGET_ID, LAYOUT_ALLOWED_ZONES, LAYOUT_LABELS,
    MEDIA_DIR, MIN_PASSWORD_LENGTH, QR_WIDGET_ID, SCREEN_FIELDS,
    TRANSIT_WIDGET_ID, VALID_LAYOUTS, VALID_TRANSITIONS, VALID_ZONES,
    WEATHER_WIDGET_ID, WIDGET_PSEUDO_IDS, build_hours_widget_item,
    clamp_int, compute_hours_status, config_transaction, ensure_section,
    is_item_active, load_config, new_screen_id, normalize_playlist, parse_hhmm,
    parse_iso_date, purge_pseudo_id, resolve_screen, screen_target,
    server_time_payload, valid_color, valid_layout, valid_pseudo_ids,
    valid_transition,
)
from media import (
    ALLOWED_EXTENSIONS, IMAGE_EXTENSIONS, allowed_file, get_media_files,
    maybe_compress_image, safe_filename,
)
from widgets import (
    build_countdown_widget_item, build_qr_widget_item, build_rss_ticker,
    build_transit_widget_item, build_weather_widget_item, search_transit_stations,
)

api = Blueprint("api", __name__, url_prefix="/api")

MAX_TEXT_SLIDE_LENGTH = 280
DEFAULT_COLORS = {
    "bg": "#111827", "text": "#ffffff", "emergency_bg": "#dc2626",
}


def _json_body() -> dict:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _error(message: str, status: int = 400):
    return jsonify({"status": "error", "message": message}), status


def _clean_optional_background_image(value) -> tuple[bool, str]:
    """Liefert (ok, name). Leer = kein Hintergrundbild. Muss eine existierende
    Bilddatei aus der Bibliothek sein."""
    if not isinstance(value, str):
        return False, ""
    name = value.strip()
    if not name:
        return True, ""
    if Path(name).name != name:
        return False, ""
    path = MEDIA_DIR / name
    if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS:
        return True, name
    return False, ""


# ── Status ──────────────────────────────────────────────────────────────────

@api.route("/status")
@api.route("/status/<screen_id>")
@api_login_required
def api_status(screen_id=None):
    key = screen_id or "default"
    if key != "default":
        config = load_config()
        if key not in (config.get("screens") or {}):
            return _error("Screen nicht gefunden", 404)
    seen = state.snapshot().get(key)
    now = datetime.now()
    payload = server_time_payload(now)
    if seen is None:
        payload.update({"last_seen": None, "seconds_ago": None})
        return jsonify(payload)
    payload.update({
        "last_seen": seen.isoformat(),
        "seconds_ago": round((now - seen).total_seconds()),
    })
    return jsonify(payload)


# ── Medien ──────────────────────────────────────────────────────────────────

@api.route("/media", methods=["GET"])
def api_list_media():
    media = get_media_files()
    from flask import session
    if not session.get("admin_logged_in"):
        hidden = set(load_config().get("hidden_items", []))
        media = [item for item in media if item["filename"] not in hidden]
    return jsonify(media)


@api.route("/media/<path:filename>", methods=["DELETE"])
@api_login_required
def api_delete_media(filename):
    safe = Path(filename).name
    if safe in WIDGET_PSEUDO_IDS:
        return _error("Widgets lassen sich nur unter „Widgets“ deaktivieren, nicht löschen.")
    with config_transaction() as config:
        filepath = MEDIA_DIR / safe
        is_file = filepath.is_file()
        text_slides = config.get("text_slides", {})
        if is_file:
            try:
                filepath.unlink()
            except OSError as e:
                return _error(f"Datei konnte nicht gelöscht werden: {e}", 500)
        elif isinstance(text_slides, dict) and safe in text_slides:
            del text_slides[safe]
        else:
            return _error("Datei nicht gefunden", 404)
        if isinstance(config.get("playlist"), list):
            config["playlist"] = [name for name in config["playlist"] if name != safe]
        if isinstance(config.get("item_schedule"), dict):
            config["item_schedule"].pop(safe, None)
        if isinstance(config.get("item_zone"), dict):
            config["item_zone"].pop(safe, None)
        for screen in (config.get("screens") or {}).values():
            if not isinstance(screen, dict):
                continue
            if isinstance(screen.get("playlist"), list):
                screen["playlist"] = [name for name in screen["playlist"] if name != safe]
            if isinstance(screen.get("item_zone"), dict):
                screen["item_zone"].pop(safe, None)
            if screen.get("background_image") == safe:
                screen["background_image"] = ""
        emergency = config.get("emergency")
        if isinstance(emergency, dict) and emergency.get("media") == safe:
            config["emergency"] = None
        if config.get("background_image") == safe:
            config["background_image"] = ""
    return jsonify({"status": "ok"})


@api.route("/upload", methods=["POST"])
@api_login_required
def api_upload():
    if "file" not in request.files:
        return _error("Keine Datei übermittelt")
    files = request.files.getlist("file")
    uploaded: list[str] = []
    errors: list[str] = []
    for upload in files:
        if not upload.filename:
            continue
        if not allowed_file(upload.filename):
            errors.append(f"{upload.filename}: Dateiformat nicht erlaubt")
            continue
        safe = safe_filename(upload.filename)
        try:
            upload.save(str(MEDIA_DIR / safe))
        except Exception as e:
            (MEDIA_DIR / safe).unlink(missing_ok=True)
            errors.append(f"{upload.filename}: Speichern fehlgeschlagen ({e})")
            continue
        maybe_compress_image(MEDIA_DIR / safe)
        uploaded.append(safe)
    skip_playlist = request.form.get("skip_playlist") == "1"
    if uploaded and not skip_playlist:
        with config_transaction() as config:
            playlist = config.setdefault("playlist", [])
            for name in uploaded:
                if name not in playlist:
                    playlist.append(name)
    result = {"status": "ok", "files": uploaded}
    if errors:
        result["errors"] = errors
    return jsonify(result)


# ── Text-Slides ─────────────────────────────────────────────────────────────

@api.route("/text-slide", methods=["POST"])
@api_login_required
def api_create_text_slide():
    data = _json_body()
    text = str(data.get("text", "")).strip()[:MAX_TEXT_SLIDE_LENGTH]
    if not text:
        return _error("Text darf nicht leer sein")
    slide_id = "text_" + secrets.token_hex(4)
    with config_transaction() as config:
        slides = ensure_section(config, "text_slides")
        slides[slide_id] = {
            "text": text,
            "bg_color": valid_color(data.get("bg_color"), DEFAULT_COLORS["bg"]),
            "text_color": valid_color(data.get("text_color"), DEFAULT_COLORS["text"]),
            "icon": str(data.get("icon", ""))[:8],
            "created_at": datetime.now().isoformat(),
        }
        playlist = config.setdefault("playlist", [])
        if slide_id not in playlist:
            playlist.append(slide_id)
    return jsonify({"status": "ok", "id": slide_id})


@api.route("/text-slide/<slide_id>", methods=["PUT"])
@api_login_required
def api_update_text_slide(slide_id):
    data = _json_body()
    text = None
    if "text" in data:
        text = str(data["text"]).strip()[:MAX_TEXT_SLIDE_LENGTH]
        if not text:
            return _error("Text darf nicht leer sein")
    with config_transaction() as config:
        slides = config.get("text_slides", {})
        if not isinstance(slides, dict) or slide_id not in slides:
            return _error("Text-Slide nicht gefunden", 404)
        slide = slides[slide_id]
        if text is not None:
            slide["text"] = text
        if "bg_color" in data:
            slide["bg_color"] = valid_color(data["bg_color"], slide.get("bg_color", DEFAULT_COLORS["bg"]))
        if "text_color" in data:
            slide["text_color"] = valid_color(data["text_color"], slide.get("text_color", DEFAULT_COLORS["text"]))
        if "icon" in data:
            slide["icon"] = str(data["icon"])[:8]
    return jsonify({"status": "ok"})


# ── Notfall-Override ────────────────────────────────────────────────────────

@api.route("/emergency", methods=["POST", "DELETE"])
@api_login_required
def api_emergency():
    if request.method == "DELETE":
        with config_transaction() as config:
            config["emergency"] = None
        return jsonify({"status": "ok"})
    data = _json_body()
    media = data.get("media")
    if media:
        safe = Path(str(media)).name
        if not (MEDIA_DIR / safe).is_file() or Path(safe).suffix.lower() not in ALLOWED_EXTENSIONS:
            return _error("Datei nicht gefunden", 404)
        with config_transaction() as config:
            config["emergency"] = {"media": safe}
        return jsonify({"status": "ok"})
    text = str(data.get("text", "")).strip()[:200]
    if not text:
        return _error("Text darf nicht leer sein")
    with config_transaction() as config:
        config["emergency"] = {
            "text": text,
            "bg_color": valid_color(data.get("bg_color"), DEFAULT_COLORS["emergency_bg"]),
            "text_color": valid_color(data.get("text_color"), "#ffffff"),
            "icon": str(data.get("icon", "🚨"))[:8],
        }
    return jsonify({"status": "ok"})


# ── Öffnungszeiten ──────────────────────────────────────────────────────────

@api.route("/opening-hours", methods=["PUT"])
@api_login_required
def api_set_opening_hours():
    data = _json_body()
    enabled = bool(data.get("enabled"))
    hours_in = data.get("hours", {})
    if not isinstance(hours_in, dict):
        hours_in = {}
    hours: dict[str, dict] = {}
    for day in range(7):
        entry = hours_in.get(str(day))
        if entry is None:
            continue
        if not isinstance(entry, dict):
            return _error(f"Ungültiger Eintrag für Tag {day}")
        open_value, close_value = entry.get("open"), entry.get("close")
        if not open_value and not close_value:
            continue
        try:
            parse_hhmm(open_value)
            parse_hhmm(close_value)
        except (ValueError, TypeError, AttributeError):
            return _error("Ungültige Uhrzeit (Format HH:MM)")
        hours[str(day)] = {"open": open_value, "close": close_value}
    display_mode = data.get("display_mode")
    with config_transaction() as config:
        opening = ensure_section(config, "opening_hours")
        opening["enabled"] = enabled
        opening["hours"] = hours
        if display_mode in ("banner", "slide", "off"):
            opening["display_mode"] = display_mode
        if "bg_color" in data:
            opening["bg_color"] = valid_color(data["bg_color"], opening.get("bg_color", "#0f766e"))
        if "text_color" in data:
            opening["text_color"] = valid_color(data["text_color"], opening.get("text_color", "#ffffff"))
        playlist = config.setdefault("playlist", [])
        if enabled and opening.get("display_mode", "banner") == "slide":
            if HOURS_WIDGET_ID not in playlist:
                playlist.append(HOURS_WIDGET_ID)
        else:
            purge_pseudo_id(config, HOURS_WIDGET_ID)
    return jsonify({"status": "ok"})


# ── Widgets ─────────────────────────────────────────────────────────────────

def _coordinate(value, low: float, high: float, label: str) -> float:
    if isinstance(value, bool):
        raise ValueError(label)
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} muss eine Zahl sein (z. B. 49.4875)") from None
    if not (low <= number <= high):
        raise ValueError(f"{label} muss zwischen {low} und {high} liegen")
    return number


@api.route("/widgets/weather", methods=["PUT"])
@api_login_required
def api_set_weather_widget():
    data = _json_body()
    enabled = bool(data.get("enabled"))
    with config_transaction() as config:
        widget = ensure_section(config, "weather_widget")
        new_lat = widget.get("latitude")
        new_lon = widget.get("longitude")
        try:
            lat_raw = data.get("latitude", None)
            if lat_raw is not None and str(lat_raw).strip() != "":
                new_lat = _coordinate(lat_raw, -90, 90, "Breitengrad")
            elif lat_raw is not None:
                new_lat = None
            lon_raw = data.get("longitude", None)
            if lon_raw is not None and str(lon_raw).strip() != "":
                new_lon = _coordinate(lon_raw, -180, 180, "Längengrad")
            elif lon_raw is not None:
                new_lon = None
        except ValueError as e:
            return _error(f"Ungültige Koordinaten: {e}")
        if enabled and (new_lat is None or new_lon is None):
            return _error("Wetter-Widget braucht Breiten- und Längengrad (z. B. 49.4875 / 9.7723).")
        widget["enabled"] = enabled
        widget["latitude"] = new_lat
        widget["longitude"] = new_lon
        if "location_name" in data:
            widget["location_name"] = str(data["location_name"])[:60]
        if data.get("unit") in ("celsius", "fahrenheit"):
            widget["unit"] = data["unit"]
        if "bg_color" in data:
            widget["bg_color"] = valid_color(data["bg_color"], widget.get("bg_color", "#1d4ed8"))
        if "text_color" in data:
            widget["text_color"] = valid_color(data["text_color"], widget.get("text_color", "#ffffff"))
        playlist = config.setdefault("playlist", [])
        if enabled:
            if WEATHER_WIDGET_ID not in playlist:
                playlist.append(WEATHER_WIDGET_ID)
        else:
            purge_pseudo_id(config, WEATHER_WIDGET_ID)
    return jsonify({"status": "ok"})


@api.route("/widgets/countdown", methods=["PUT"])
@api_login_required
def api_set_countdown_widget():
    data = _json_body()
    enabled = bool(data.get("enabled"))
    with config_transaction() as config:
        widget = ensure_section(config, "countdown_widget")
        target = widget.get("target_datetime", "")
        if "target_datetime" in data:
            target = str(data["target_datetime"]).strip()
            if target:
                try:
                    datetime.fromisoformat(target)
                except ValueError:
                    return _error("Ungültiges Datum/Uhrzeit (Format YYYY-MM-DDTHH:MM erwartet).")
        if enabled and not target:
            return _error("Countdown-Widget braucht ein Ziel-Datum.")
        widget["enabled"] = enabled
        widget["target_datetime"] = target
        if "label" in data:
            widget["label"] = str(data["label"])[:80]
        if "bg_color" in data:
            widget["bg_color"] = valid_color(data["bg_color"], widget.get("bg_color", "#7c3aed"))
        if "text_color" in data:
            widget["text_color"] = valid_color(data["text_color"], widget.get("text_color", "#ffffff"))
        playlist = config.setdefault("playlist", [])
        if enabled:
            if COUNTDOWN_WIDGET_ID not in playlist:
                playlist.append(COUNTDOWN_WIDGET_ID)
        else:
            purge_pseudo_id(config, COUNTDOWN_WIDGET_ID)
    return jsonify({"status": "ok"})


@api.route("/widgets/transit", methods=["PUT"])
@api_login_required
def api_set_transit_widget():
    data = _json_body()
    enabled = bool(data.get("enabled"))
    with config_transaction() as config:
        widget = ensure_section(config, "transit_widget")
        new_base = widget.get("base_url") or "https://v6.db.transport.rest"
        if "base_url" in data:
            candidate = str(data["base_url"]).strip().rstrip("/")[:200]
            if candidate:
                if not candidate.startswith("https://"):
                    return _error("API-Basis-URL muss mit https:// beginnen (z. B. https://v6.vbb.transport.rest).")
                new_base = candidate
        new_station_id = widget.get("station_id", "")
        if "station_id" in data:
            new_station_id = str(data["station_id"])[:60]
        if enabled and not new_station_id:
            return _error("ÖPNV-Widget braucht eine Haltestelle – bitte per Suche auswählen.")
        widget["enabled"] = enabled
        widget["base_url"] = new_base
        widget["station_id"] = new_station_id
        if "station_name" in data:
            widget["station_name"] = str(data["station_name"])[:80]
        if "max_results" in data:
            widget["max_results"] = clamp_int(data["max_results"], 1, 8, widget.get("max_results", 4))
        if "bg_color" in data:
            widget["bg_color"] = valid_color(data["bg_color"], widget.get("bg_color", "#0f172a"))
        if "text_color" in data:
            widget["text_color"] = valid_color(data["text_color"], widget.get("text_color", "#ffffff"))
        playlist = config.setdefault("playlist", [])
        if enabled:
            if TRANSIT_WIDGET_ID not in playlist:
                playlist.append(TRANSIT_WIDGET_ID)
        else:
            purge_pseudo_id(config, TRANSIT_WIDGET_ID)
    return jsonify({"status": "ok"})


@api.route("/widgets/transit/search")
@api_login_required
def api_search_transit_stations():
    query = request.args.get("q", "")
    base_url = request.args.get("base_url") or "https://v6.db.transport.rest"
    if not base_url.startswith("https://") or len(base_url) > 200:
        return _error("API-Basis-URL muss mit https:// beginnen.")
    results = search_transit_stations(base_url, query)
    return jsonify({"status": "ok", "results": results})


@api.route("/widgets/qr", methods=["PUT"])
@api_login_required
def api_set_qr_widget():
    data = _json_body()
    enabled = bool(data.get("enabled"))
    with config_transaction() as config:
        widget = ensure_section(config, "qr_widget")
        new_url = widget.get("url", "")
        if "url" in data:
            new_url = str(data["url"]).strip()[:500]
        if enabled and not new_url:
            return _error("QR-Widget braucht einen Ziel-Link (z. B. https://…).")
        widget["enabled"] = enabled
        widget["url"] = new_url
        if "label" in data:
            widget["label"] = str(data["label"])[:60]
        if "bg_color" in data:
            widget["bg_color"] = valid_color(data["bg_color"], widget.get("bg_color", "#111827"))
        if "text_color" in data:
            widget["text_color"] = valid_color(data["text_color"], widget.get("text_color", "#ffffff"))
        playlist = config.setdefault("playlist", [])
        if enabled:
            if QR_WIDGET_ID not in playlist:
                playlist.append(QR_WIDGET_ID)
        else:
            purge_pseudo_id(config, QR_WIDGET_ID)
    return jsonify({"status": "ok"})


@api.route("/widgets/rss-ticker", methods=["PUT"])
@api_login_required
def api_set_rss_ticker():
    data = _json_body()
    with config_transaction() as config:
        ticker = ensure_section(config, "rss_ticker")
        if "feed_url" in data:
            feed_url = str(data["feed_url"]).strip()[:500]
            if feed_url and not feed_url.startswith(("http://", "https://")):
                return _error("RSS-Feed-URL muss mit http:// oder https:// beginnen.")
            ticker["feed_url"] = feed_url
        if "custom_text" in data:
            ticker["custom_text"] = str(data["custom_text"])[:300]
        if "speed" in data:
            ticker["speed"] = clamp_int(data["speed"], 15, 300, ticker.get("speed", 60))
        if "enabled" in data:
            ticker["enabled"] = bool(data["enabled"])
        if "bg_color" in data:
            ticker["bg_color"] = valid_color(data["bg_color"], ticker.get("bg_color", "#111827"))
        if "text_color" in data:
            ticker["text_color"] = valid_color(data["text_color"], ticker.get("text_color", "#ffffff"))
    return jsonify({"status": "ok"})


# ── Screens ─────────────────────────────────────────────────────────────────

@api.route("/screens", methods=["GET", "POST"])
@api_login_required
def api_screens():
    if request.method == "GET":
        seen = state.snapshot()
        config = load_config()
        base_url = request.host_url.rstrip("/")
        now = datetime.now()

        def _entry(screen_id, name, url, playlist_len):
            ts = seen.get(screen_id)
            try:
                layout = resolve_screen(config, screen_id).get("layout", "fullscreen")
            except KeyError:
                layout = "fullscreen"
            layout = valid_layout(layout)
            return {
                "id": screen_id, "name": name, "url": url,
                "last_seen": ts.isoformat() if ts else None,
                "seconds_ago": round((now - ts).total_seconds()) if ts else None,
                "item_count": playlist_len,
                "layout": layout,
                "layout_label": LAYOUT_LABELS.get(layout, layout),
            }

        result = [_entry("default", "Standard-Screen", f"{base_url}/player",
                         len(config.get("playlist", []) or []))]
        for screen_id, screen in (config.get("screens") or {}).items():
            if not isinstance(screen, dict):
                continue
            result.append(_entry(screen_id, screen.get("name", screen_id),
                                 f"{base_url}/player/{screen_id}",
                                 len(screen.get("playlist", []) or [])))
        return jsonify(result)

    data = _json_body()
    name = str(data.get("name", "")).strip()[:60] or "Neuer Screen"
    screen_id = new_screen_id()
    with config_transaction() as config:
        screens = ensure_section(config, "screens")
        screens[screen_id] = {"name": name, "playlist": [], "created_at": datetime.now().isoformat()}
    return jsonify({"status": "ok", "id": screen_id,
                    "url": request.host_url.rstrip("/") + f"/player/{screen_id}"})


@api.route("/screens/<screen_id>/duplicate", methods=["POST"])
@api_login_required
def api_screen_duplicate(screen_id):
    with config_transaction() as config:
        screens = ensure_section(config, "screens")
        if screen_id == "default":
            source = {key: config[key] for key in SCREEN_FIELDS if config.get(key) is not None}
            base_name = "Standard-Screen"
        else:
            source = screens.get(screen_id)
            if not isinstance(source, dict):
                return _error("Screen nicht gefunden", 404)
            base_name = source.get("name", screen_id)
        new_screen = copy.deepcopy({key: value for key, value in source.items() if key in SCREEN_FIELDS})
        new_screen["name"] = f"{base_name} (Kopie)"[:60]
        new_screen["created_at"] = datetime.now().isoformat()
        new_id = new_screen_id()
        screens[new_id] = new_screen
    return jsonify({"status": "ok", "id": new_id,
                    "url": request.host_url.rstrip("/") + f"/player/{new_id}"})


@api.route("/screens/<screen_id>/qr.png")
@api_login_required
def api_screen_qr(screen_id):
    try:
        import qrcode
    except ImportError:
        return _error("qrcode-Paket ist nicht installiert", 404)
    config = load_config()
    if screen_id == "default":
        target = request.host_url.rstrip("/") + "/player"
    elif screen_id in (config.get("screens") or {}):
        target = request.host_url.rstrip("/") + f"/player/{screen_id}"
    else:
        return _error("Screen nicht gefunden", 404)
    qr = qrcode.QRCode(border=2, box_size=8)
    qr.add_data(target)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return send_file(buf, mimetype="image/png", download_name=f"player-{screen_id}.png")


@api.route("/screens/<screen_id>", methods=["PUT", "DELETE"])
@api_login_required
def api_screen_detail(screen_id):
    with config_transaction() as config:
        screens = ensure_section(config, "screens")
        if screen_id not in screens or not isinstance(screens[screen_id], dict):
            return _error("Screen nicht gefunden", 404)
        if request.method == "DELETE":
            del screens[screen_id]
            state.remove(screen_id)
            return jsonify({"status": "ok"})

        data = _json_body()
        target = screens[screen_id]
        updates: dict = {}
        if "name" in data:
            updates["name"] = str(data["name"]).strip()[:60] or screen_id
        if "playlist" in data:
            cleaned = normalize_playlist(data["playlist"], config)
            if cleaned is None:
                return _error("Playlist muss eine Liste sein")
            updates["playlist"] = cleaned
        if "layout" in data:
            if data["layout"] not in VALID_LAYOUTS:
                return _error("Unbekanntes Layout")
            updates["layout"] = data["layout"]
        if "display_duration" in data:
            updates["display_duration"] = clamp_int(data["display_duration"], 1, 3600,
                                                   target.get("display_duration", 8))
        if "transition" in data:
            if data["transition"] not in VALID_TRANSITIONS:
                return _error("Unbekannter Übergang")
            updates["transition"] = data["transition"]
        for key in ("shuffle", "show_clock", "show_filename", "ken_burns"):
            if key in data:
                updates[key] = bool(data[key])
        if "background_color" in data:
            updates["background_color"] = valid_color(data["background_color"], "#000000")
        if "secondary_background_color" in data:
            updates["secondary_background_color"] = valid_color(data["secondary_background_color"], "#000000")
        if "background_image" in data:
            ok, name = _clean_optional_background_image(data["background_image"])
            if not ok:
                return _error("Hintergrundbild nicht gefunden (bitte ein Bild aus der Bibliothek wählen)")
            updates["background_image"] = name
        target.update(updates)
    return jsonify({"status": "ok"})


# ── Zonen / Zeitpläne ───────────────────────────────────────────────────────

@api.route("/zone/<key>", methods=["PUT"])
@api.route("/screens/<screen_id>/zone/<key>", methods=["PUT"])
@api_login_required
def api_set_zone(key, screen_id=None):
    safe = Path(key).name
    data = _json_body()
    zone = data.get("zone", "main")
    if zone not in VALID_ZONES:
        zone = "main"
    with config_transaction() as config:
        valid = (MEDIA_DIR / safe).is_file() or safe in valid_pseudo_ids(config)
        if not valid:
            return _error("Element nicht gefunden", 404)
        target = screen_target(config, screen_id)
        if target is None:
            return _error("Screen nicht gefunden", 404)
        if not isinstance(target.get("item_zone"), dict):
            target["item_zone"] = {}
        if zone == "main":
            target["item_zone"].pop(safe, None)
        else:
            target["item_zone"][safe] = zone
    return jsonify({"status": "ok"})


@api.route("/schedule/<key>", methods=["PUT", "DELETE"])
@api_login_required
def api_set_schedule(key):
    safe = Path(key).name
    zone = "main"
    rule: dict = {}
    if request.method == "PUT":
        data = _json_body()
        zone_value = data.get("zone", "main")
        zone = zone_value if zone_value in VALID_ZONES else "main"
        days = data.get("days")
        if isinstance(days, list) and days:
            try:
                rule["days"] = sorted({int(day) for day in days if 0 <= int(day) <= 6})
            except (TypeError, ValueError):
                return _error("Ungültige Wochentage")
        start, end = data.get("start"), data.get("end")
        if start and end:
            try:
                parse_hhmm(start)
                parse_hhmm(end)
            except (ValueError, TypeError, AttributeError):
                return _error("Ungültige Uhrzeit (Format HH:MM)")
            rule["start"], rule["end"] = start, end
        expires = data.get("expires")
        if expires:
            try:
                parse_iso_date(expires)
            except (ValueError, TypeError):
                return _error("Ungültiges Datum (Format YYYY-MM-DD)")
            rule["expires"] = expires
    with config_transaction() as config:
        valid = (MEDIA_DIR / safe).is_file() or safe in valid_pseudo_ids(config)
        if not valid:
            return _error("Element nicht gefunden", 404)
        ensure_section(config, "item_schedule")
        if not isinstance(config.get("item_zone"), dict):
            config["item_zone"] = {}
        if request.method == "DELETE":
            config["item_schedule"].pop(safe, None)
            config["item_zone"].pop(safe, None)
        else:
            if rule:
                config["item_schedule"][safe] = rule
            else:
                config["item_schedule"].pop(safe, None)
            if zone == "main":
                config["item_zone"].pop(safe, None)
            else:
                config["item_zone"][safe] = zone
    return jsonify({"status": "ok"})


# ── Playlist / Einstellungen des Standard-Screens ───────────────────────────

@api.route("/playlist", methods=["GET", "PUT"])
def api_playlist():
    from flask import session

    if request.method == "GET":
        config = load_config()
        config["media"] = get_media_files()
        config.pop("admin_password", None)
        config.pop("admin_password_hash", None)
        config.pop("force_password_change", None)
        return jsonify(config)
    if not session.get("admin_logged_in"):
        return _error("Nicht autorisiert", 401)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data:
        return _error("Ungültige JSON-Daten")

    updates: dict = {}
    if "playlist" in data:
        cleaned = normalize_playlist(data["playlist"], load_config())
        if cleaned is None:
            return _error("Playlist muss eine Liste sein")
        updates["playlist"] = cleaned
    if "display_duration" in data:
        updates["display_duration"] = clamp_int(data["display_duration"], 1, 3600, 8)
    if "transition" in data:
        if data["transition"] not in VALID_TRANSITIONS:
            return _error("Unbekannter Übergang")
        updates["transition"] = data["transition"]
    if "layout" in data:
        if data["layout"] not in VALID_LAYOUTS:
            return _error("Unbekanntes Layout")
        updates["layout"] = data["layout"]
    for key in ("shuffle", "show_clock", "show_filename", "ken_burns"):
        if key in data:
            updates[key] = bool(data[key])
    if "hidden_items" in data:
        if isinstance(data["hidden_items"], list):
            updates["hidden_items"] = [Path(str(name)).name for name in data["hidden_items"]][:1000]
        else:
            return _error("hidden_items muss eine Liste sein")
    if "background_color" in data:
        updates["background_color"] = valid_color(data["background_color"], "#000000")
    if "secondary_background_color" in data:
        updates["secondary_background_color"] = valid_color(data["secondary_background_color"], "#000000")
    if "background_image" in data:
        ok, name = _clean_optional_background_image(data["background_image"])
        if not ok:
            return _error("Hintergrundbild nicht gefunden (bitte ein Bild aus der Bibliothek wählen)")
        updates["background_image"] = name
    if "admin_password" in data:
        password = str(data["admin_password"]).strip()
        if len(password) < MIN_PASSWORD_LENGTH:
            return _error(f"Passwort muss mindestens {MIN_PASSWORD_LENGTH} Zeichen haben.")
        updates["admin_password_hash"] = generate_password_hash(password)
        updates["force_password_change"] = False

    with config_transaction() as config:
        config.update(updates)
    return jsonify({"status": "ok"})


# ── Player: nächste Slides + Einstellungen ──────────────────────────────────

@api.route("/player/next")
@api.route("/player/next/<screen_id>")
def api_player_next(screen_id=None):
    config = load_config()
    try:
        screen = resolve_screen(config, screen_id)
    except KeyError:
        return _error("Screen nicht gefunden", 404)
    key = screen_id or "default"
    state.touch(key)

    # Notfall-Override hat absoluten Vorrang – bewusst GLOBAL für alle Screens.
    emergency = config.get("emergency")
    if isinstance(emergency, dict) and emergency:
        emergency_item = None
        if emergency.get("media"):
            filepath = MEDIA_DIR / Path(str(emergency["media"])).name
            if filepath.is_file() and filepath.suffix.lower() in ALLOWED_EXTENSIONS:
                emergency_item = {
                    "filename": filepath.name,
                    "type": "video" if filepath.suffix.lower() in (".mp4", ".webm", ".mov") else "image",
                    "zone": "main",
                    "url": url_for("web.serve_media", filename=filepath.name),
                }
        if emergency_item is None:
            emergency_item = {
                "filename": "__emergency__",
                "type": "text",
                "zone": "main",
                "text": emergency.get("text") or "Notfall aktiv",
                "bg_color": valid_color(emergency.get("bg_color"), DEFAULT_COLORS["emergency_bg"]),
                "text_color": valid_color(emergency.get("text_color"), "#ffffff"),
                "icon": emergency.get("icon", "🚨"),
            }
        return jsonify({
            "items": [emergency_item],
            "layout": "fullscreen",
            "display_duration": screen.get("display_duration", 8),
            "transition": "none",
            "shuffle": False,
            "show_clock": screen.get("show_clock", True),
            "show_filename": False,
            "background_color": valid_color(emergency.get("bg_color"), DEFAULT_COLORS["emergency_bg"]),
            "background_image": "",
            "secondary_background_color": "#000000",
            "ken_burns": False,
            "opening_hours_banner": None,
            "rss_ticker": None,
        })

    now = datetime.now()
    hidden = set(config.get("hidden_items", [])) if isinstance(config.get("hidden_items"), list) else set()
    playlist = [name for name in (screen.get("playlist") or [])
                if name not in hidden and is_item_active(name, config, now)]
    text_slides = config.get("text_slides", {}) if isinstance(config.get("text_slides"), dict) else {}
    item_zone = screen.get("item_zone", {}) if isinstance(screen.get("item_zone"), dict) else {}
    layout = valid_layout(screen.get("layout"))
    allowed = LAYOUT_ALLOWED_ZONES.get(layout, ("main",))
    items: list[dict] = []
    dynamic_builders = {
        WEATHER_WIDGET_ID: lambda: build_weather_widget_item(config),
        COUNTDOWN_WIDGET_ID: lambda: build_countdown_widget_item(config, now),
        TRANSIT_WIDGET_ID: lambda: build_transit_widget_item(config),
        QR_WIDGET_ID: lambda: build_qr_widget_item(config),
    }
    opening = config.get("opening_hours", {}) if isinstance(config.get("opening_hours"), dict) else {}
    for name in playlist:
        zone = item_zone.get(name, "main")
        if zone not in allowed:
            zone = "main"
        if name == HOURS_WIDGET_ID:
            if opening.get("enabled") and opening.get("display_mode", "banner") == "slide":
                widget = build_hours_widget_item(config, now)
                widget["zone"] = zone
                items.append(widget)
            continue
        if name in dynamic_builders:
            widget = dynamic_builders[name]()
            if widget:
                widget["zone"] = zone
                items.append(widget)
            continue
        if name in text_slides and isinstance(text_slides[name], dict):
            slide = text_slides[name]
            items.append({
                "filename": name, "type": "text", "zone": zone,
                "text": slide.get("text", ""),
                "bg_color": valid_color(slide.get("bg_color"), DEFAULT_COLORS["bg"]),
                "text_color": valid_color(slide.get("text_color"), DEFAULT_COLORS["text"]),
                "icon": slide.get("icon", ""),
            })
            continue
        filepath = MEDIA_DIR / name
        if filepath.is_file() and filepath.suffix.lower() in ALLOWED_EXTENSIONS:
            items.append({
                "filename": name,
                "url": url_for("web.serve_media", filename=name),
                "type": "video" if filepath.suffix.lower() in (".mp4", ".webm", ".mov") else "image",
                "zone": zone,
            })

    opening_hours_banner = None
    if opening.get("enabled") and opening.get("display_mode", "banner") == "banner":
        status = compute_hours_status(config, now)
        opening_hours_banner = {
            "text": status["text"],
            "bg_color": valid_color(opening.get("bg_color"), "#0f766e"),
            "text_color": valid_color(opening.get("text_color"), "#ffffff"),
            "icon": "✅" if status["open_now"] else "🔒",
        }

    background_image = screen.get("background_image", "") or ""
    if background_image and not (MEDIA_DIR / Path(background_image).name).is_file():
        background_image = ""

    return jsonify({
        "items": items,
        "layout": layout,
        "display_duration": clamp_int(screen.get("display_duration", 8), 1, 3600, 8),
        "transition": valid_transition(screen.get("transition")),
        "shuffle": bool(screen.get("shuffle", False)),
        "show_clock": bool(screen.get("show_clock", True)),
        "show_filename": bool(screen.get("show_filename", False)),
        "background_color": valid_color(screen.get("background_color"), "#000000"),
        "background_image": background_image,
        "secondary_background_color": valid_color(screen.get("secondary_background_color"), "#000000"),
        "ken_burns": bool(screen.get("ken_burns", False)),
        "opening_hours_banner": opening_hours_banner,
        "rss_ticker": build_rss_ticker(config),
    })
