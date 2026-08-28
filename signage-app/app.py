#!/usr/bin/env python3
"""
Digital Signage Server for Proxmox LXC
=======================================
Simple web-based digital signage for small businesses.
Upload images/videos, manage playlists, and stream to any browser.

(c) 2026 – Open Source MIT License
"""

import os
import sys
import json
import time
import random
import secrets
import threading
import urllib.request
import urllib.parse
import base64
import copy
import io
import xml.etree.ElementTree as ET
from pathlib import Path
from datetime import datetime, date, time as dtime
from functools import wraps
from contextlib import contextmanager
from flask import (
    Flask, render_template, request, jsonify,
    send_from_directory, redirect, url_for, session, send_file
)
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash

APP_DIR = Path(__file__).parent.resolve()
MEDIA_DIR = APP_DIR / "media"
CONFIG_FILE = APP_DIR / "config.json"

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".mp4", ".webm", ".mov"}
VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov"}
IMAGE_COMPRESS_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}  # .gif bewusst ausgenommen (Animation würde verloren gehen)
MAX_IMAGE_DIMENSION = 2560  # px, längste Seite - alles darüber wird beim Upload verkleinert
HOURS_WIDGET_ID = "__hours_widget__"
WEATHER_WIDGET_ID = "__widget_weather__"
COUNTDOWN_WIDGET_ID = "__widget_countdown__"
TRANSIT_WIDGET_ID = "__widget_transit__"
QR_WIDGET_ID = "__widget_qr__"

try:
    import qrcode
    QRCODE_AVAILABLE = True
except ImportError:
    QRCODE_AVAILABLE = False

try:
    from PIL import Image
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False

MAX_CONTENT_LENGTH = 500 * 1024 * 1024
HOST = os.environ.get("SIGNAGE_HOST", "0.0.0.0")
PORT = int(os.environ.get("SIGNAGE_PORT", 8080))

MIN_PASSWORD_LENGTH = 8
DEFAULT_CONFIG = {
    "display_duration": 8,
    "transition": "fade",
    "shuffle": False,
    "show_clock": True,
    "show_filename": False,
    "ken_burns": False,
    "layout": "fullscreen",
    "secondary_background_color": "#000000",
    "admin_password_hash": generate_password_hash("admin"),
    "force_password_change": True,
    "playlist": [],
    "item_schedule": {},   # {key: {"days":[0-6], "start":"HH:MM", "end":"HH:MM", "expires":"YYYY-MM-DD"}}
    "text_slides": {},     # {id: {"text":..., "bg_color":..., "text_color":..., "icon":..., "created_at":...}}
    "item_zone": {},       # {key: "secondary"} - fehlender Eintrag = "main" (Standard-Bereich)
    "emergency": None,     # None oder {"text":..., "bg_color":..., "text_color":..., "icon":...}
    "opening_hours": {
        "enabled": False,
        "display_mode": "banner",  # "banner" (immer sichtbar, unten) oder "slide" (rotiert wie ein normales Element)
        "hours": {},        # {"0":{"open":"08:00","close":"18:00"}, ...} - Mo=0..So=6, fehlender Tag = geschlossen
        "bg_color": "#0f766e",
        "text_color": "#ffffff",
        "closed_text": "Geschlossen",
        "open_prefix": "Geöffnet bis",
    },
    "weather_widget": {
        "enabled": False,
        "latitude": None, "longitude": None, "location_name": "",
        "unit": "celsius",  # celsius|fahrenheit
        "bg_color": "#1d4ed8", "text_color": "#ffffff",
    },
    "countdown_widget": {
        "enabled": False,
        "target_datetime": "",  # "YYYY-MM-DDTHH:MM"
        "label": "Noch bis zum großen Tag",
        "bg_color": "#7c3aed", "text_color": "#ffffff",
    },
    "transit_widget": {
        "enabled": False,
        "base_url": "https://v6.db.transport.rest",  # regionale Instanz wählbar, s. README
        "station_id": "", "station_name": "",
        "max_results": 4,
        "bg_color": "#0f172a", "text_color": "#ffffff",
    },
    "qr_widget": {
        "enabled": False,
        "url": "", "label": "",
        "bg_color": "#111827", "text_color": "#ffffff",
    },
    "rss_ticker": {
        "enabled": False,
        "feed_url": "", "custom_text": "",
        "bg_color": "#111827", "text_color": "#ffffff",
        "speed": 60,  # Sekunden für einen kompletten Durchlauf
    },
    "screens": {},
    # {screen_id: {
    #     "name": str, "playlist": [...], "layout": str, "item_zone": {...},
    #     "display_duration": int, "transition": str, "shuffle": bool,
    #     "show_clock": bool, "show_filename": bool, "ken_burns": bool,
    #     "background_color": str, "background_image": str,
    #     "secondary_background_color": str, "created_at": iso-string,
    # }}
    # Der "Default-Screen" (bestehende Installationen) ist bewusst KEIN Eintrag
    # hier - er besteht weiterhin aus den Top-Level-Feldern von config selbst.
    # Dadurch bleibt jede bestehende Installation ohne Migration lauffähig,
    # siehe resolve_screen().
}

VALID_LAYOUTS = {"fullscreen", "main_ticker", "main_sidebar", "split_2up", "grid_4"}

# Zonen: "main" + "secondary" sind die klassischen Split-Bereiche; "third" und
# "fourth" kommen im 2×2-Raster-Layout (grid_4) hinzu. Damit lassen sich z. B.
# im Restaurant vier Speisekarten-Felder unabhängig voneinander bespielen.
VALID_ZONES = ("main", "secondary", "third", "fourth")
LAYOUT_ALLOWED_ZONES = {
    "fullscreen": ("main",),
    "main_ticker": ("main", "secondary"),
    "main_sidebar": ("main", "secondary"),
    "split_2up": ("main", "secondary"),
    "grid_4": ("main", "secondary", "third", "fourth"),
}
ZONE_LABELS = {
    "main": "Haupt-Bereich",
    "secondary": "Sekundär-Bereich",
    "third": "Raster-Feld 3",
    "fourth": "Raster-Feld 4",
}
LAYOUT_LABELS = {
    "fullscreen": "Vollbild",
    "main_ticker": "Haupt + Ticker",
    "main_sidebar": "Haupt + Seitenleiste",
    "split_2up": "2er-Split",
    "grid_4": "2×2-Raster",
}

# Felder, die zwischen Screens unabhängig sind. Alles andere (Medienbibliothek,
# item_schedule, text_slides, emergency, opening_hours) ist bewusst GLOBAL und
# gilt für alle Screens gleich - z.B. soll ein Notfall-Alarm immer alle
# Bildschirme erreichen, nicht nur einen.
SCREEN_FIELDS = (
    "playlist", "layout", "item_zone", "display_duration", "transition",
    "shuffle", "show_clock", "show_filename", "ken_burns",
    "background_color", "background_image", "secondary_background_color",
)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.secret_key = os.environ.get("SIGNAGE_SECRET") or secrets.token_hex(32)


@app.after_request
def set_security_headers(response):
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


if not os.environ.get("SIGNAGE_SECRET"):
    print("⚠️  SIGNAGE_SECRET nicht gesetzt – Sessions werden bei jedem Neustart ungültig. "
          "Für stabile Logins die Umgebungsvariable SIGNAGE_SECRET setzen.", file=sys.stderr)
MEDIA_DIR.mkdir(parents=True, exist_ok=True)

_config_lock = threading.Lock()

# Einfacher "Zuletzt online"-Status pro Screen: bewusst NUR im Arbeitsspeicher
# gehalten, nicht in config.json geschrieben. Jeder Player pollt regelmäßig
# (alle 30s) - würde jeder Poll einen config_transaction()-Schreibzyklus
# auslösen, wäre das unnötiger Disk-I/O nur für einen Zeitstempel. Bei einem
# Neustart des Dienstes ist der Status "war noch nie online" wieder korrekt,
# das ist für diesen einfachen Zweck ausreichend.
_last_seen_lock = threading.Lock()
_last_seen_at: dict[str, datetime] = {}  # keyed by screen_id, "default" für den Standard-Screen


def _read_config_file() -> dict:
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text())
        except (json.JSONDecodeError, OSError) as e:
            print(f"⚠️  config.json ungültig oder nicht lesbar ({e}) – "
                  f"verwende Standard-Konfiguration, bis sie neu gespeichert wird.", file=sys.stderr)
            return dict(DEFAULT_CONFIG)
        merged = dict(DEFAULT_CONFIG)
        merged.update(data)
        return merged
    return dict(DEFAULT_CONFIG)


def _write_config_file_locked(config: dict) -> None:
    # Muss innerhalb von _config_lock aufgerufen werden.
    # Atomar schreiben: erst in Temp-Datei, dann per rename ersetzen.
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(config, indent=2, ensure_ascii=False))
    tmp.replace(CONFIG_FILE)


def load_config() -> dict:
    """Für reine Lesezugriffe (z.B. GET-Routen). Für Lese-Ändern-Schreiben-Zyklen
    IMMER config_transaction() verwenden – load_config()+save_config() als zwei
    getrennte Schritte ist NICHT nebenläufigkeitssicher (Lost-Update-Risiko,
    empirisch nachgewiesen: bei 10 gleichzeitigen Schreibzugriffen gingen ohne
    diesen Fix bis zu 40% der Änderungen still verloren, trotz HTTP 200)."""
    with _config_lock:
        config = _read_config_file()
        if config.get("admin_password"):
            # Migration alter Klartext-Passwörter aus früheren Versionen
            config["admin_password_hash"] = generate_password_hash(config.pop("admin_password"))
            _write_config_file_locked(config)
        if not isinstance(config.get("screens"), dict):
            # Absicherung gegen kaputte/manuell editierte config.json - der
            # normale Merge mit DEFAULT_CONFIG deckt fehlende Keys zwar schon
            # ab, aber nicht einen vorhandenen, falsch typisierten Wert.
            config["screens"] = {}
        return config


def save_config(config: dict) -> None:
    """Für in sich geschlossene Schreibvorgänge ohne vorheriges Lesen im selben
    Request. Für Lese-Ändern-Schreiben-Zyklen stattdessen config_transaction()."""
    with _config_lock:
        _write_config_file_locked(config)


@contextmanager
def config_transaction():
    """Hält den Lock über den GESAMTEN Lese-Ändern-Schreiben-Zyklus statt nur
    über den finalen Schreibvorgang. Das ist der eigentliche Fix für das
    Lost-Update-Problem: vorher konnten zwei parallele Requests beide dieselbe
    (veraltete) Kopie der Config lesen, unabhängig voneinander ändern und
    speichern – der zweite Schreibvorgang hat den ersten dann überschrieben.
    Nutzung: `with config_transaction() as config: config["x"] = y`
    """
    with _config_lock:
        config = _read_config_file()
        yield config
        _write_config_file_locked(config)


def compute_hours_status(config: dict, now: datetime | None = None) -> dict:
    """Berechnet den aktuellen Öffnungsstatus aus der Wochentag-Konfiguration.
    Behandelt explizit Zeitfenster über Mitternacht (z.B. 18:00-01:00): dafür
    muss sowohl das HEUTIGE Fenster (ab Öffnung) als auch ein GESTRIGES
    Fenster, das noch bis in den frühen Morgen von heute hineinreicht,
    geprüft werden - ein reiner "open <= jetzt <= close"-Vergleich schlägt
    fehl, sobald open > close numerisch ist."""
    now = now or datetime.now()
    oh = config.get("opening_hours", {})
    hours = oh.get("hours", {})
    t = now.time()
    open_prefix = oh.get("open_prefix", "Geöffnet bis")

    today = hours.get(str(now.weekday()))
    if today and today.get("open") and today.get("close"):
        try:
            o, c = _parse_hhmm(today["open"]), _parse_hhmm(today["close"])
            if o <= c:
                if o <= t <= c:
                    return {"open_now": True, "text": f"{open_prefix} {today['close']} Uhr"}
            elif t >= o:
                # Über Mitternacht, und wir sind im Abend-Teil (nach Öffnung, vor Mitternacht)
                return {"open_now": True, "text": f"{open_prefix} {today['close']} Uhr"}
        except (ValueError, KeyError):
            pass

    yesterday = hours.get(str((now.weekday() - 1) % 7))
    if yesterday and yesterday.get("open") and yesterday.get("close"):
        try:
            o, c = _parse_hhmm(yesterday["open"]), _parse_hhmm(yesterday["close"])
            if o > c and t <= c:
                # Gestriges Fenster ging über Mitternacht und reicht noch bis jetzt (früher Morgen)
                return {"open_now": True, "text": f"{open_prefix} {yesterday['close']} Uhr"}
        except (ValueError, KeyError):
            pass

    return {"open_now": False, "text": oh.get("closed_text", "Geschlossen")}


def build_hours_widget_item(config: dict, now: datetime | None = None) -> dict:
    """Baut das Öffnungszeiten-Widget als normales Text-Item - dadurch braucht
    weder Admin-Galerie noch Player irgendeine Sonderbehandlung für den Typ,
    beides rendert es wie einen ganz normalen Text-Slide."""
    status = compute_hours_status(config, now)
    oh = config.get("opening_hours", {})
    return {
        "filename": HOURS_WIDGET_ID,
        "type": "text",
        "text": status["text"],
        "bg_color": oh.get("bg_color", "#0f766e"),
        "text_color": oh.get("text_color", "#ffffff"),
        "icon": "✅" if status["open_now"] else "🔒",
    }


def _http_get_json(url: str, timeout: int = 6) -> dict | list | None:
    """Kleiner, abhängigkeitsfreier JSON-GET-Helper (stdlib urllib statt
    'requests', damit kein zusätzliches Paket für die Widgets nötig ist).
    Gibt bei jedem Fehler (Netzwerk, Timeout, ungültiges JSON) None zurück -
    ein einzelner Widget-Ausfall darf niemals den ganzen Player crashen."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "MultiScreenSignage/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        print(f"⚠️  HTTP-Abruf fehlgeschlagen ({url}): {e}", file=sys.stderr)
        return None


# ── Wetter-Widget (Open-Meteo, keylos) ──────────────────────────────────
_weather_cache = {"key": None, "data": None, "fetched_at": 0.0}
WEATHER_CACHE_TTL = 30 * 60  # 30 Min, wie gewünscht

WEATHER_ICONS = {  # WMO Weather interpretation codes -> Emoji
    0: "☀️", 1: "🌤️", 2: "⛅", 3: "☁️",
    45: "🌫️", 48: "🌫️",
    51: "🌦️", 53: "🌦️", 55: "🌦️", 56: "🌦️", 57: "🌦️",
    61: "🌧️", 63: "🌧️", 65: "🌧️", 66: "🌧️", 67: "🌧️",
    71: "🌨️", 73: "🌨️", 75: "🌨️", 77: "🌨️",
    80: "🌦️", 81: "🌧️", 82: "⛈️",
    85: "🌨️", 86: "🌨️",
    95: "⛈️", 96: "⛈️", 99: "⛈️",
}


def fetch_weather(lat: float, lon: float, unit: str) -> dict | None:
    key = f"{lat}:{lon}:{unit}"
    now_ts = time.time()
    if _weather_cache["key"] == key and (now_ts - _weather_cache["fetched_at"]) < WEATHER_CACHE_TTL:
        return _weather_cache["data"]
    unit_param = "fahrenheit" if unit == "fahrenheit" else "celsius"
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat}&longitude={lon}&current=temperature_2m,weather_code&temperature_unit={unit_param}"
    )
    data = _http_get_json(url)
    current = (data or {}).get("current") if isinstance(data, dict) else None
    if not current or current.get("temperature_2m") is None:
        # Fehlgeschlagen - letzten bekannten Stand liefern (kann None sein), statt hart zu scheitern
        return _weather_cache["data"]
    result = {
        "temperature": current.get("temperature_2m"),
        "icon": WEATHER_ICONS.get(current.get("weather_code"), "🌡️"),
    }
    _weather_cache.update({"key": key, "data": result, "fetched_at": now_ts})
    return result


def build_weather_widget_item(config: dict) -> dict | None:
    w = config.get("weather_widget", {})
    if not w.get("enabled") or w.get("latitude") is None or w.get("longitude") is None:
        return None
    data = fetch_weather(w["latitude"], w["longitude"], w.get("unit", "celsius"))
    if not data or data.get("temperature") is None:
        return None
    unit_symbol = "°F" if w.get("unit") == "fahrenheit" else "°C"
    loc = (w.get("location_name") or "").strip()
    text = f"{round(data['temperature'])}{unit_symbol}" + (f"\n{loc}" if loc else "")
    return {
        "filename": WEATHER_WIDGET_ID, "type": "text",
        "text": text, "icon": data["icon"],
        "bg_color": w.get("bg_color", "#1d4ed8"), "text_color": w.get("text_color", "#ffffff"),
    }


# ── Countdown-Widget (rein lokal berechnet, keine API) ──────────────────
def build_countdown_widget_item(config: dict, now: datetime | None = None) -> dict | None:
    c = config.get("countdown_widget", {})
    if not c.get("enabled") or not c.get("target_datetime"):
        return None
    now = now or datetime.now()
    try:
        target = datetime.fromisoformat(c["target_datetime"])
    except ValueError:
        return None
    label = c.get("label") or "Noch bis zum großen Tag"
    delta = target - now
    total_seconds = delta.total_seconds()
    if total_seconds <= 0:
        text = f"{label}\n🎉 Es ist so weit!"
        icon = "🎉"
    else:
        days = int(total_seconds // 86400)
        hours = int((total_seconds % 86400) // 3600)
        if days >= 1:
            value = f"Noch {days} Tag{'e' if days != 1 else ''}"
        elif hours >= 1:
            value = f"Noch {hours} Stunde{'n' if hours != 1 else ''}"
        else:
            minutes = max(1, int(total_seconds // 60))
            value = f"Noch {minutes} Minute{'n' if minutes != 1 else ''}"
        text = f"{label}\n{value}"
        icon = "⏳"
    return {
        "filename": COUNTDOWN_WIDGET_ID, "type": "text",
        "text": text, "icon": icon,
        "bg_color": c.get("bg_color", "#7c3aed"), "text_color": c.get("text_color", "#ffffff"),
    }


# ── ÖPNV/Transit-Widget (transport.rest-kompatible API, base_url wählbar) ─
# Die deutschlandweite v6.db.transport.rest-Instanz weist in ihrer eigenen
# Dokumentation darauf hin, dass das zugrunde liegende DB-HAFAS-Backend
# aktuell nicht zuverlässig verfügbar ist. Deshalb ist die API-Basis-URL
# konfigurierbar - regionale Instanzen (z.B. v6.vbb.transport.rest für
# Berlin-Brandenburg) folgen demselben Schema und können stattdessen
# eingetragen werden. Siehe README für Details.
_transit_cache = {"key": None, "data": None, "fetched_at": 0.0}
TRANSIT_CACHE_TTL = 60  # Abfahrtszeiten ändern sich schnell, kurze Cache-Zeit


def fetch_transit_departures(base_url: str, station_id: str, max_results: int) -> list[dict] | None:
    key = f"{base_url}:{station_id}:{max_results}"
    now_ts = time.time()
    if _transit_cache["key"] == key and (now_ts - _transit_cache["fetched_at"]) < TRANSIT_CACHE_TTL:
        return _transit_cache["data"]
    url = f"{base_url.rstrip('/')}/stops/{urllib.parse.quote(station_id)}/departures?results={int(max_results)}&duration=90"
    data = _http_get_json(url)
    if data is None:
        return _transit_cache["data"]
    # Manche Instanzen liefern eine nackte Liste, andere {"departures":[...]}
    raw = data if isinstance(data, list) else data.get("departures", [])
    result = []
    now_local = datetime.now().astimezone()
    for dep in raw[:max_results]:
        when = dep.get("when") or dep.get("plannedWhen")
        if not when:
            continue
        try:
            dep_time = datetime.fromisoformat(when)
        except ValueError:
            continue
        minutes = round((dep_time - now_local).total_seconds() / 60)
        if minutes < 0:
            continue
        line_name = (dep.get("line") or {}).get("name", "?")
        direction = dep.get("direction", "")
        result.append({"line": line_name, "direction": direction, "minutes": minutes})
    _transit_cache.update({"key": key, "data": result, "fetched_at": now_ts})
    return result


def build_transit_widget_item(config: dict) -> dict | None:
    t = config.get("transit_widget", {})
    if not t.get("enabled") or not t.get("station_id"):
        return None
    departures = fetch_transit_departures(
        t.get("base_url") or "https://v6.db.transport.rest", t["station_id"], t.get("max_results", 4)
    )
    if not departures:
        return None
    lines = [f"{d['line']} → {d['direction']}  ·  {d['minutes']} Min" for d in departures]
    station = (t.get("station_name") or "").strip()
    text = (f"{station}\n" if station else "") + "\n".join(lines)
    return {
        "filename": TRANSIT_WIDGET_ID, "type": "text",
        "text": text, "icon": "🚌",
        "bg_color": t.get("bg_color", "#0f172a"), "text_color": t.get("text_color", "#ffffff"),
    }


def search_transit_stations(base_url: str, query: str) -> list[dict]:
    """Für die Admin-Oberfläche: Bahnhof/Haltestelle per Namenssuche finden,
    damit man nicht manuell nach einer Stop-ID suchen muss."""
    if not query or len(query) < 2:
        return []
    url = f"{base_url.rstrip('/')}/locations?query={urllib.parse.quote(query)}&results=6&poi=false&addresses=false"
    data = _http_get_json(url)
    if not isinstance(data, list):
        return []
    out = []
    for loc in data:
        if loc.get("id") and loc.get("name"):
            out.append({"id": loc["id"], "name": loc["name"]})
    return out


# ── QR-Code-Widget (lokal generiert, kein externer Dienst/keine Netzwerkabhängigkeit) ─
def build_qr_widget_item(config: dict) -> dict | None:
    q = config.get("qr_widget", {})
    if not q.get("enabled") or not q.get("url") or not QRCODE_AVAILABLE:
        return None
    try:
        qr = qrcode.QRCode(border=2, box_size=10)
        qr.add_data(q["url"])
        qr.make(fit=True)
        qr_img = qr.make_image(fill_color="black", back_color="white").convert("RGB")

        label = (q.get("label") or "").strip()
        pad = 40
        if label and PIL_AVAILABLE:
            from PIL import ImageDraw, ImageFont
            qw, qh = qr_img.size
            label_h = 70
            canvas = Image.new("RGB", (qw + pad * 2, qh + pad * 2 + label_h), "white")
            canvas.paste(qr_img, (pad, pad))
            draw = ImageDraw.Draw(canvas)
            # ImageFont.truetype("DejaVuSans-Bold.ttf") sucht nur im CWD - dort
            # liegt die Font auf einem Server praktisch nie, deshalb explizit
            # die üblichen Systempfade durchprobieren, sonst fällt jede
            # Beschriftung auf die winzige Bitmap-Standardfont zurück.
            font = None
            for fp in (
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
                "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
                "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
                "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
                "C:\\Windows\\Fonts\\arialbd.ttf",
            ):
                try:
                    font = ImageFont.truetype(fp, 32)
                    break
                except Exception:
                    continue
            if font is None:
                font = ImageFont.load_default()
            bbox = draw.textbbox((0, 0), label, font=font)
            tw = bbox[2] - bbox[0]
            draw.text(((qw + pad * 2 - tw) / 2, qh + pad * 2 + 12), label, fill="black", font=font)
            qr_img = canvas
        else:
            qw, qh = qr_img.size
            canvas = Image.new("RGB", (qw + pad * 2, qh + pad * 2), "white") if PIL_AVAILABLE else qr_img
            if PIL_AVAILABLE:
                canvas.paste(qr_img, (pad, pad))
                qr_img = canvas

        buf = io.BytesIO()
        qr_img.save(buf, format="PNG")
        data_uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception as e:
        print(f"⚠️  QR-Code-Generierung fehlgeschlagen: {e}", file=sys.stderr)
        return None
    return {
        "filename": QR_WIDGET_ID, "type": "image",
        "url": data_uri,
        "filename_label": "📱 QR-Code" + (f": {label}" if label else ""),
    }


# ── RSS-/News-Ticker (persistente Laufschrift, kein Playlist-Slide) ──────
_rss_cache = {"key": None, "data": None, "fetched_at": 0.0}
RSS_CACHE_TTL = 10 * 60


def fetch_rss_headlines(feed_url: str, max_items: int = 8) -> list[str]:
    key = feed_url
    now_ts = time.time()
    if _rss_cache["key"] == key and (now_ts - _rss_cache["fetched_at"]) < RSS_CACHE_TTL:
        return _rss_cache["data"] or []
    try:
        req = urllib.request.Request(feed_url, headers={"User-Agent": "MultiScreenSignage/1.0"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            raw = resp.read()
        root = ET.fromstring(raw)
        titles = []
        for el in root.iter():
            tag = el.tag.lower()
            if tag.endswith("title") and el.text and el.text.strip():
                titles.append(el.text.strip())
        # Der allererste Titel ist bei RSS 2.0 meist der Feed-Titel selbst
        # (<channel><title>Mein Blog</title>...), nicht ein Artikel - wenn
        # mehr als einer gefunden wurde, überspringen wir ihn.
        if len(titles) > 1:
            titles = titles[1:]
        result = titles[:max_items]
        _rss_cache.update({"key": key, "data": result, "fetched_at": now_ts})
        return result
    except Exception as e:
        print(f"⚠️  RSS-Abruf fehlgeschlagen ({feed_url}): {e}", file=sys.stderr)
        return _rss_cache["data"] or []


def build_rss_ticker(config: dict) -> dict | None:
    rt = config.get("rss_ticker", {})
    if not rt.get("enabled"):
        return None
    parts = []
    if rt.get("custom_text", "").strip():
        parts.append(rt["custom_text"].strip())
    if rt.get("feed_url", "").strip():
        parts.extend(fetch_rss_headlines(rt["feed_url"].strip()))
    if not parts:
        return None
    return {
        "text": "     •     ".join(parts),
        "speed": rt.get("speed", 60),
        "bg_color": rt.get("bg_color", "#111827"),
        "text_color": rt.get("text_color", "#ffffff"),
    }


def valid_pseudo_ids(config: dict) -> set:
    """Alle aktuell gültigen Nicht-Datei-IDs, die in einer Playlist stehen
    dürfen: Text-Slides + alle aktiven Slide-Widgets (Öffnungszeiten im
    Slide-Modus, Wetter, Countdown, Transit, QR). Der RSS-Ticker taucht
    hier bewusst NICHT auf - er ist kein Playlist-Slide, sondern eine
    permanente Laufschrift, gesteuert allein über rss_ticker.enabled."""
    ids = set(config.get("text_slides", {}).keys())
    oh = config.get("opening_hours", {})
    if oh.get("enabled") and oh.get("display_mode", "banner") == "slide":
        ids.add(HOURS_WIDGET_ID)
    if config.get("weather_widget", {}).get("enabled"):
        ids.add(WEATHER_WIDGET_ID)
    if config.get("countdown_widget", {}).get("enabled"):
        ids.add(COUNTDOWN_WIDGET_ID)
    if config.get("transit_widget", {}).get("enabled"):
        ids.add(TRANSIT_WIDGET_ID)
    if config.get("qr_widget", {}).get("enabled") and config.get("qr_widget", {}).get("url"):
        ids.add(QR_WIDGET_ID)
    return ids


def maybe_compress_image(filepath: Path) -> None:
    """Verkleinert zu große Bilder beim Upload automatisch (max. 2560px lange
    Seite). GIFs werden bewusst übersprungen, damit Animationen nicht durch
    das Neuspeichern als Standbild verloren gehen. Scheitert die Kompression
    aus irgendeinem Grund, bleibt die Originaldatei unangetastet - der Upload
    selbst darf dadurch nie fehlschlagen."""
    if not PIL_AVAILABLE or filepath.suffix.lower() not in IMAGE_COMPRESS_EXTENSIONS:
        return
    try:
        with Image.open(filepath) as img:
            w, h = img.size
            if max(w, h) <= MAX_IMAGE_DIMENSION:
                return
            scale = MAX_IMAGE_DIMENSION / max(w, h)
            resized = img.resize((round(w * scale), round(h * scale)), Image.LANCZOS)
            save_kwargs = {}
            if filepath.suffix.lower() in (".jpg", ".jpeg"):
                if resized.mode in ("RGBA", "P"):
                    resized = resized.convert("RGB")
                save_kwargs = {"quality": 85, "optimize": True}
            resized.save(filepath, **save_kwargs)
    except Exception as e:
        print(f"⚠️  Bildkomprimierung übersprungen für {filepath.name}: {e}", file=sys.stderr)


def get_media_files() -> list[dict]:
    config = load_config()
    playlist = config.get("playlist", [])
    files = []
    for f in sorted(MEDIA_DIR.iterdir()):
        if f.suffix.lower() in ALLOWED_EXTENSIONS and f.is_file():
            is_video = f.suffix.lower() in VIDEO_EXTENSIONS
            stat = f.stat()
            files.append({
                "filename": f.name,
                "type": "video" if is_video else "image",
                "size": stat.st_size,
                "mtime": datetime.fromtimestamp(stat.st_mtime).isoformat(),
            })
    for tid, slide in config.get("text_slides", {}).items():
        files.append({
            "filename": tid,
            "type": "text",
            "text": slide.get("text", ""),
            "bg_color": slide.get("bg_color", "#111827"),
            "text_color": slide.get("text_color", "#ffffff"),
            "icon": slide.get("icon", ""),
            "mtime": slide.get("created_at", ""),
        })
    oh_cfg = config.get("opening_hours", {})
    if oh_cfg.get("enabled") and oh_cfg.get("display_mode", "banner") == "slide":
        files.append(build_hours_widget_item(config))
    for builder in (build_weather_widget_item, build_countdown_widget_item, build_transit_widget_item, build_qr_widget_item):
        item = builder(config) if builder is not build_countdown_widget_item else builder(config, None)
        if item:
            files.append(item)
    by_name = {f["filename"]: f for f in files}
    ordered = []
    for name in playlist:
        if name in by_name:
            ordered.append(by_name.pop(name))
    ordered.extend(sorted(by_name.values(), key=lambda x: x["filename"]))
    return ordered


def _parse_hhmm(s: str) -> dtime:
    h, m = s.split(":")
    return dtime(int(h), int(m))


def is_item_active(key: str, config: dict, now: datetime | None = None) -> bool:
    """Prüft, ob ein Playlist-Item (Datei oder Text-Slide) laut Zeitplan
    und Ablaufdatum gerade angezeigt werden soll. Kein Eintrag = immer aktiv."""
    rule = config.get("item_schedule", {}).get(key)
    if not rule:
        return True
    now = now or datetime.now()
    expires = rule.get("expires")
    if expires:
        try:
            if now.date() > date.fromisoformat(expires):
                return False
        except ValueError:
            pass
    days = rule.get("days")
    if days:
        if now.weekday() not in days:
            return False
    start, end = rule.get("start"), rule.get("end")
    if start and end:
        try:
            t = now.time()
            s, e = _parse_hhmm(start), _parse_hhmm(end)
            if s <= e:
                if not (s <= t <= e):
                    return False
            else:  # Zeitfenster über Mitternacht, z.B. 22:00–02:00
                if not (t >= s or t <= e):
                    return False
        except ValueError:
            pass
    return True


def _new_screen_id() -> str:
    return "scr_" + secrets.token_hex(8)


def resolve_screen(config: dict, screen_id: str | None) -> dict:
    """Liefert die effektiven Anzeige-Einstellungen für einen Screen.
    screen_id=None/"default" -> Standard-Screen (die bestehenden Top-Level-
    Felder, 1:1 wie vor Einführung von Multi-Screen). Für benannte Screens
    werden fehlende Felder vom Standard-Screen geerbt, damit ein frisch
    angelegter Screen nicht sofort alle Defaults duplizieren muss.
    Wirft KeyError, wenn screen_id gesetzt ist, aber nicht existiert."""
    base = {k: config.get(k, DEFAULT_CONFIG.get(k)) for k in SCREEN_FIELDS}
    if not screen_id or screen_id == "default":
        base["name"] = "Standard-Screen"
        return base
    screen = config.get("screens", {}).get(screen_id)
    if screen is None:
        raise KeyError(screen_id)
    base.update({k: v for k, v in screen.items() if k in SCREEN_FIELDS})
    base["name"] = screen.get("name", screen_id)
    return base


def _screen_target(config: dict, screen_id: str | None) -> dict | None:
    """Liefert das beschreibbare Dict für Schreibzugriffe innerhalb einer
    config_transaction(): config selbst für den Standard-Screen, sonst
    config['screens'][screen_id]. Gibt None zurück, wenn ein benannter
    Screen nicht existiert (Aufrufer muss das prüfen)."""
    if not screen_id or screen_id == "default":
        return config
    return config.get("screens", {}).get(screen_id)


def allowed_file(filename: str) -> bool:
    return Path(filename).suffix.lower() in ALLOWED_EXTENSIONS


_filename_lock = threading.Lock()


def safe_filename(filename: str) -> str:
    # Lock + sofortiges Anlegen der Datei verhindert, dass zwei gleichzeitige
    # Uploads mit identischem Namen sich denselben freien Dateinamen "aussuchen"
    # und sich gegenseitig überschreiben (Race Condition / TOCTOU).
    safe = secure_filename(filename)
    if not safe:
        safe = "unnamed" + Path(filename).suffix
    stem = Path(safe).stem
    ext = Path(safe).suffix
    with _filename_lock:
        fp = MEDIA_DIR / safe
        counter = 1
        while fp.exists():
            safe = f"{stem}_{counter}{ext}"
            fp = MEDIA_DIR / safe
            counter += 1
        fp.touch()  # Namen sofort reservieren
    return safe


# ── Auth ──

LOGIN_MAX_ATTEMPTS = 5
LOGIN_LOCKOUT_SECONDS = 15 * 60
_login_attempts: dict[str, list[float]] = {}
_login_attempts_lock = threading.Lock()


def _client_ip() -> str:
    return request.remote_addr or "unknown"


def is_login_locked(ip: str) -> bool:
    with _login_attempts_lock:
        attempts = _login_attempts.get(ip, [])
        cutoff = time.time() - LOGIN_LOCKOUT_SECONDS
        attempts = [t for t in attempts if t > cutoff]
        _login_attempts[ip] = attempts
        return len(attempts) >= LOGIN_MAX_ATTEMPTS


def register_login_failure(ip: str) -> None:
    with _login_attempts_lock:
        _login_attempts.setdefault(ip, []).append(time.time())


def clear_login_failures(ip: str) -> None:
    with _login_attempts_lock:
        _login_attempts.pop(ip, None)


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("admin_logged_in"):
            return redirect(url_for("login", next=request.path))
        return f(*args, **kwargs)
    return decorated


def api_login_required(f):
    # Für Fetch/AJAX-Endpunkte: liefert bei fehlender Session ein klares 401 JSON
    # statt eines Redirects auf die Login-HTML-Seite (die der Client als ungültiges
    # JSON sähe und fälschlich als "Verbindungsfehler" anzeigen würde).
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("admin_logged_in"):
            return jsonify({"status": "error", "message": "Nicht angemeldet – bitte neu einloggen"}), 401
        return f(*args, **kwargs)
    return decorated


# ── Web Routes ──


@app.route("/")
def index():
    return redirect(url_for("admin"))


@app.route("/admin/login", methods=["GET", "POST"])
def login():
    config = load_config()
    error = None
    ip = _client_ip()
    if request.method == "POST":
        if is_login_locked(ip):
            error = f"Zu viele Fehlversuche. Bitte {LOGIN_LOCKOUT_SECONDS // 60} Minuten warten."
        else:
            pwd = request.form.get("password", "")
            pwd_hash = config.get("admin_password_hash", "")
            if pwd_hash and check_password_hash(pwd_hash, pwd):
                clear_login_failures(ip)
                session["admin_logged_in"] = True
                session.permanent = True
                next_url = request.args.get("next") or url_for("admin")
                # Open-Redirect-Schutz: nur relative Pfade innerhalb der App
                # erlauben (z. B. /admin) - absolute URLs und protokollrelative
                # "//evil.com" würden sonst nach dem Login nach außen führen.
                if not next_url.startswith("/") or next_url.startswith("//"):
                    next_url = url_for("admin")
                return redirect(next_url)
            register_login_failure(ip)
            error = "Falsches Passwort"
    return render_template("login.html", error=error)


@app.route("/admin/logout")
def logout():
    session.pop("admin_logged_in", None)
    session.clear()
    return redirect(url_for("login"))


@app.route("/admin")
@login_required
def admin():
    config = load_config()
    media = get_media_files()
    schedules = config.get("item_schedule", {})
    zones = config.get("item_zone", {})
    now = datetime.now()
    for item in media:
        rule = schedules.get(item["filename"])
        item["has_schedule"] = bool(rule)
        item["expired"] = False
        if rule and rule.get("expires"):
            # Manuell verbogenes Datum in config.json darf /admin nicht mit
            # einem 500 abschießen - dann einfach als "nicht abgelaufen" werten.
            try:
                item["expired"] = now.date() > date.fromisoformat(rule["expires"])
            except ValueError:
                pass
        item["zone"] = zones.get(item["filename"], "main")

    # Playlist kann "logisch leer" sein (Zeitplan aktiv, Bereich nie zugewiesen),
    # ohne dass man das im Admin auf den ersten Blick sieht - der Player zeigt
    # dann einfach "Keine Medien". Das hier baut konkrete Hinweise dazu auf -
    # pro Zone (im 2×2-Raster also bis zu vier Bereiche).
    layout = config.get("layout", "fullscreen")
    if layout not in VALID_LAYOUTS:
        layout = "fullscreen"
    hidden = set(config.get("hidden_items", []))
    allowed_zones = LAYOUT_ALLOWED_ZONES.get(layout, ("main",))
    stats = {z: [0, 0] for z in allowed_zones}  # z -> [total, aktiv]
    for name in config.get("playlist", []):
        if name in hidden:
            continue
        zone = zones.get(name, "main")
        if zone not in allowed_zones:
            # Element ist einem Bereich zugewiesen, den das aktuelle Layout
            # gar nicht hat (z. B. Feld 3 nach Wechsel von 2×2 auf Vollbild)
            # - zählt dann zum Haupt-Bereich, sonst würde es unsichtbar.
            zone = "main"
        active = is_item_active(name, config, now)
        stats[zone][0] += 1
        if active:
            stats[zone][1] += 1

    playlist_warnings = []
    if config.get("emergency"):
        pass  # Während des Notfall-Modus ist der normale Playlist-Zustand irrelevant - keine Doppel-Banner
    else:
        for z in allowed_zones:
            total, active = stats[z]
            label = ZONE_LABELS[z]
            if total == 0:
                if z == "main":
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

    # Zonen-Trays unter der Medien-Galerie: für Split-Layouts nur der
    # Sekundär-Bereich, im 2×2-Raster alle drei zusätzlichen Felder.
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

    player_url = request.host_url.rstrip("/") + "/player"

    weekday_labels = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
    oh = config.get("opening_hours", {})
    oh_display_mode = oh.get("display_mode", "banner")
    if oh_display_mode not in ("banner", "slide", "off"):
        oh_display_mode = "banner"
    oh_days = []
    for i, label in enumerate(weekday_labels):
        day = oh.get("hours", {}).get(str(i))
        oh_days.append({
            "idx": i, "label": label,
            "open": day.get("open") if day else "",
            "close": day.get("close") if day else "",
            "closed": day is None,
        })

    return render_template("admin.html", media=media, config=config, player_url=player_url,
                            playlist_warnings=playlist_warnings, oh_days=oh_days,
                            oh_display_mode=oh_display_mode, tray_zones=tray_zones)


@app.route("/player")
def player():
    config = load_config()
    return render_template("player.html", config=config, screen_id=None)


@app.route("/player/<screen_id>")
def player_screen(screen_id):
    config = load_config()
    if screen_id not in config.get("screens", {}):
        return jsonify({"status": "error", "message": "Screen nicht gefunden"}), 404
    return render_template("player.html", config=config, screen_id=screen_id)


def _build_manifest(screen_id: str | None):
    """Web-App-Manifest für den Kiosk-Modus: ermöglicht "Zum Home-Bildschirm
    hinzufügen" mit display:fullscreen - dadurch startet die Seite auf
    Android UND iOS komplett ohne Browser-UI (Adressleiste etc.), ganz ohne
    eine kostenpflichtige Kiosk-App wie Fully Kiosk Browser. Pro Screen ein
    eigenes Manifest, damit start_url/scope auf den richtigen Screen zeigt."""
    start_url = url_for("player_screen", screen_id=screen_id) if screen_id else url_for("player")
    manifest = {
        "name": "Digital Signage Player",
        "short_name": "Signage",
        "start_url": start_url,
        "scope": start_url,
        "display": "fullscreen",
        "orientation": "any",
        "background_color": "#000000",
        "theme_color": "#000000",
        "icons": [
            {"src": url_for("static", filename="icon-192.png"), "sizes": "192x192", "type": "image/png"},
            {"src": url_for("static", filename="icon-512.png"), "sizes": "512x512", "type": "image/png"},
        ],
    }
    return app.response_class(
        response=json.dumps(manifest), status=200, mimetype="application/manifest+json"
    )


@app.route("/player/manifest.webmanifest")
def player_manifest():
    return _build_manifest(None)


@app.route("/player/<screen_id>/manifest.webmanifest")
def player_manifest_screen(screen_id):
    return _build_manifest(screen_id)


@app.route("/admin/widgets")
@login_required
def admin_widgets():
    config = load_config()
    return render_template(
        "admin_widgets.html",
        weather=config.get("weather_widget", DEFAULT_CONFIG["weather_widget"]),
        countdown=config.get("countdown_widget", DEFAULT_CONFIG["countdown_widget"]),
        transit=config.get("transit_widget", DEFAULT_CONFIG["transit_widget"]),
        qr=config.get("qr_widget", DEFAULT_CONFIG["qr_widget"]),
        rss=config.get("rss_ticker", DEFAULT_CONFIG["rss_ticker"]),
        qrcode_available=QRCODE_AVAILABLE,
    )


@app.route("/admin/screens")
@login_required
def admin_screens():
    config = load_config()
    with _last_seen_lock:
        seen = dict(_last_seen_at)
    base_url = request.host_url.rstrip("/")
    now = datetime.now()

    def _fmt_seen(ts):
        if ts is None:
            return None
        return round((now - ts).total_seconds())

    def _layout_label(sid):
        try:
            eff = resolve_screen(config, sid).get("layout", "fullscreen")
        except KeyError:
            eff = "fullscreen"
        return LAYOUT_LABELS.get(eff if eff in VALID_LAYOUTS else "fullscreen", "Vollbild")

    screens = [{
        "id": "default", "name": "Standard-Screen",
        "url": f"{base_url}/player",
        "seconds_ago": _fmt_seen(seen.get("default")),
        "item_count": len(config.get("playlist", [])),
        "layout_label": _layout_label("default"),
    }]
    for sid, s in config.get("screens", {}).items():
        screens.append({
            "id": sid, "name": s.get("name", sid),
            "url": f"{base_url}/player/{sid}",
            "seconds_ago": _fmt_seen(seen.get(sid)),
            "item_count": len(s.get("playlist", [])),
            "layout_label": _layout_label(sid),
        })
    return render_template("admin_screens.html", screens=screens,
                           qrcode_available=QRCODE_AVAILABLE)


@app.route("/admin/screens/<screen_id>")
@login_required
def admin_screen_edit(screen_id):
    config = load_config()
    if screen_id not in config.get("screens", {}):
        return jsonify({"status": "error", "message": "Screen nicht gefunden"}), 404
    screen = resolve_screen(config, screen_id)
    media = get_media_files()
    playlist = screen.get("playlist", [])
    by_name = {m["filename"]: m for m in media}
    ordered = [by_name[n] for n in playlist if n in by_name]
    ordered.extend(m for m in media if m["filename"] not in playlist)
    player_url = request.host_url.rstrip("/") + f"/player/{screen_id}"
    # Zonen müssen pro Screen betrachtet werden - resolve_screen erbt
    # item_zone vom Standard-Screen, die UI soll aber die echten Werte
    # DIESES Screens zeigen und ändern.
    screen_zones = config["screens"][screen_id].get("item_zone", {})
    return render_template(
        "admin_screen_edit.html", screen_id=screen_id, screen=screen,
        media=ordered, playlist=playlist, player_url=player_url,
        screen_zones=screen_zones,
    )


# ── API Routes ──


@app.route("/api/status")
@app.route("/api/status/<screen_id>")
@api_login_required
def api_status(screen_id=None):
    key = screen_id or "default"
    with _last_seen_lock:
        seen = _last_seen_at.get(key)
    now = datetime.now()
    server_time = now.strftime("%H:%M:%S")
    if seen is None:
        return jsonify({"last_seen": None, "seconds_ago": None, "server_time": server_time})
    seconds_ago = (now - seen).total_seconds()
    return jsonify({"last_seen": seen.isoformat(), "seconds_ago": round(seconds_ago), "server_time": server_time})


@app.route("/api/media", methods=["GET"])
def api_list_media():
    media = get_media_files()
    if not session.get("admin_logged_in"):
        # Ausgeblendete Dateien sind nicht für die Wiedergabe gedacht und
        # sollen daher auch nicht über die öffentliche API auflistbar sein.
        hidden = set(load_config().get("hidden_items", []))
        media = [m for m in media if m["filename"] not in hidden]
    return jsonify(media)


@app.route("/api/media/<path:filename>", methods=["DELETE"])
@api_login_required
def api_delete_media(filename):
    safe = Path(filename).name
    if safe in (HOURS_WIDGET_ID, WEATHER_WIDGET_ID, COUNTDOWN_WIDGET_ID, TRANSIT_WIDGET_ID, QR_WIDGET_ID):
        return jsonify({"status": "error", "message": "Widgets lassen sich nur unter /admin/widgets deaktivieren, nicht löschen"}), 400
    fp = MEDIA_DIR / safe
    is_file = fp.exists() and fp.is_file()
    with config_transaction() as config:
        if is_file:
            fp.unlink()
        elif safe in config.get("text_slides", {}):
            del config["text_slides"][safe]
        else:
            return jsonify({"status": "error", "message": "Datei nicht gefunden"}), 404
        config["playlist"] = [f for f in config["playlist"] if f != safe]
        config.get("item_schedule", {}).pop(safe, None)
        config.get("item_zone", {}).pop(safe, None)
        # Gelöschtes Medium auch aus allen benannten Screens entfernen, sonst
        # bleibt es dort als tote Referenz in Playlist/Zone stehen.
        for s in config.get("screens", {}).values():
            if safe in s.get("playlist", []):
                s["playlist"] = [f for f in s["playlist"] if f != safe]
            s.get("item_zone", {}).pop(safe, None)
            if s.get("background_image") == safe:
                s["background_image"] = ""
        # Läuft gerade ein Notfall-Override mit genau dieser Datei, würde er
        # ins Leere zeigen (Player fällt zwar graceful auf Text zurück, aber
        # das Admin-Banner behauptet weiter, ein Bild würde gezeigt) -
        # deshalb den Override sauber beenden.
        if config.get("emergency") and config["emergency"].get("media") == safe:
            config["emergency"] = None
        if config.get("background_image") == safe:
            config["background_image"] = ""
    return jsonify({"status": "ok"})


@app.route("/api/upload", methods=["POST"])
@api_login_required
def api_upload():
    if "file" not in request.files:
        return jsonify({"status": "error", "message": "Keine Datei"}), 400
    files = request.files.getlist("file")
    uploaded = []
    errors = []
    for f in files:
        if not f.filename:
            continue
        if not allowed_file(f.filename):
            errors.append(f"{f.filename}: nicht erlaubtes Format")
            continue
        safe = safe_filename(f.filename)
        try:
            f.save(str(MEDIA_DIR / safe))
        except Exception as e:
            # Reservierte Datei aus safe_filename() wieder entfernen, sonst bleibt
            # eine 0-Byte-Leiche liegen, die den Dateinamen dauerhaft blockiert
            # und als kaputtes Medium in der Playlist auftauchen würde.
            (MEDIA_DIR / safe).unlink(missing_ok=True)
            errors.append(f"{f.filename}: Speichern fehlgeschlagen ({e})")
            continue
        maybe_compress_image(MEDIA_DIR / safe)
        uploaded.append(safe)
    skip_playlist = request.form.get("skip_playlist") == "1"
    if uploaded and not skip_playlist:
        with config_transaction() as config:
            for safe in uploaded:
                if safe not in config["playlist"]:
                    config["playlist"].append(safe)
    result = {"status": "ok", "files": uploaded}
    if errors:
        result["errors"] = errors
    return jsonify(result)


MAX_TEXT_SLIDE_LENGTH = 280


@app.route("/api/text-slide", methods=["POST"])
@api_login_required
def api_create_text_slide():
    data = request.get_json(silent=True) or {}
    text = str(data.get("text", "")).strip()[:MAX_TEXT_SLIDE_LENGTH]
    if not text:
        return jsonify({"status": "error", "message": "Text darf nicht leer sein"}), 400
    tid = "text_" + secrets.token_hex(4)
    with config_transaction() as config:
        config.setdefault("text_slides", {})[tid] = {
            "text": text,
            "bg_color": str(data.get("bg_color", "#111827"))[:20],
            "text_color": str(data.get("text_color", "#ffffff"))[:20],
            "icon": str(data.get("icon", ""))[:8],
            "created_at": datetime.now().isoformat(),
        }
        config["playlist"].append(tid)
    return jsonify({"status": "ok", "id": tid})


@app.route("/api/text-slide/<slide_id>", methods=["PUT"])
@api_login_required
def api_update_text_slide(slide_id):
    data = request.get_json(silent=True) or {}
    if "text" in data:
        text = str(data["text"]).strip()[:MAX_TEXT_SLIDE_LENGTH]
        if not text:
            return jsonify({"status": "error", "message": "Text darf nicht leer sein"}), 400
    else:
        text = None
    with config_transaction() as config:
        if slide_id not in config.get("text_slides", {}):
            return jsonify({"status": "error", "message": "Text-Slide nicht gefunden"}), 404
        slide = config["text_slides"][slide_id]
        if text is not None:
            slide["text"] = text
        if "bg_color" in data:
            slide["bg_color"] = str(data["bg_color"])[:20]
        if "text_color" in data:
            slide["text_color"] = str(data["text_color"])[:20]
        if "icon" in data:
            slide["icon"] = str(data["icon"])[:8]
    return jsonify({"status": "ok"})


@app.route("/api/emergency", methods=["POST", "DELETE"])
@api_login_required
def api_emergency():
    if request.method == "DELETE":
        with config_transaction() as config:
            config["emergency"] = None
        return jsonify({"status": "ok"})
    data = request.get_json(silent=True) or {}
    media = data.get("media")
    if media:
        safe = Path(media).name
        if not (MEDIA_DIR / safe).is_file():
            return jsonify({"status": "error", "message": "Datei nicht gefunden"}), 404
        with config_transaction() as config:
            config["emergency"] = {"media": safe}
        return jsonify({"status": "ok"})
    text = str(data.get("text", "")).strip()[:200]
    if not text:
        return jsonify({"status": "error", "message": "Text darf nicht leer sein"}), 400
    with config_transaction() as config:
        config["emergency"] = {
            "text": text,
            "bg_color": str(data.get("bg_color", "#dc2626"))[:20],
            "text_color": str(data.get("text_color", "#ffffff"))[:20],
            "icon": str(data.get("icon", "🚨"))[:8],
        }
    return jsonify({"status": "ok"})


@app.route("/api/opening-hours", methods=["PUT"])
@api_login_required
def api_set_opening_hours():
    data = request.get_json(silent=True) or {}
    enabled = bool(data.get("enabled"))
    hours_in = data.get("hours", {}) if isinstance(data.get("hours"), dict) else {}
    hours = {}
    for day in range(7):
        entry = hours_in.get(str(day))
        if entry and entry.get("open") and entry.get("close"):
            try:
                _parse_hhmm(entry["open"])
                _parse_hhmm(entry["close"])
                hours[str(day)] = {"open": entry["open"], "close": entry["close"]}
            except (ValueError, TypeError):
                return jsonify({"status": "error", "message": "Ungültige Uhrzeit (Format HH:MM)"}), 400
    with config_transaction() as config:
        config.setdefault("opening_hours", dict(DEFAULT_CONFIG["opening_hours"]))
        config["opening_hours"]["enabled"] = enabled
        config["opening_hours"]["hours"] = hours
        display_mode = data.get("display_mode")
        if display_mode not in ("banner", "slide", "off"):
            display_mode = config["opening_hours"].get("display_mode", "banner")
        config["opening_hours"]["display_mode"] = display_mode
        if "bg_color" in data:
            config["opening_hours"]["bg_color"] = str(data["bg_color"])[:20]
        if "text_color" in data:
            config["opening_hours"]["text_color"] = str(data["text_color"])[:20]
        # Playlist-Zugehörigkeit sauber halten: das Widget ist nur im Slide-Modus
        # ein rotierendes Element. Im Banner-Modus (oder wenn deaktiviert) darf
        # es dort nicht als "Geister-Slide" liegen bleiben.
        if enabled and display_mode == "slide":
            if HOURS_WIDGET_ID not in config["playlist"]:
                config["playlist"].append(HOURS_WIDGET_ID)
        else:
            config["playlist"] = [f for f in config["playlist"] if f != HOURS_WIDGET_ID]
    return jsonify({"status": "ok"})


def _purge_pseudo_id(config: dict, pid: str) -> None:
    """Entfernt eine Widget-Pseudo-ID aus der Playlist des Standard-Screens
    UND aus allen benannten Screens - verhindert liegen gebliebene
    'Geister-Slides', wenn ein Widget deaktiviert wird (analog zur
    Aufräum-Logik beim Löschen eines Mediums in api_delete_media)."""
    config["playlist"] = [f for f in config.get("playlist", []) if f != pid]
    for s in config.get("screens", {}).values():
        if pid in s.get("playlist", []):
            s["playlist"] = [f for f in s["playlist"] if f != pid]


@app.route("/api/widgets/weather", methods=["PUT"])
@api_login_required
def api_set_weather_widget():
    data = request.get_json(silent=True) or {}
    enabled = bool(data.get("enabled"))
    with config_transaction() as config:
        config.setdefault("weather_widget", dict(DEFAULT_CONFIG["weather_widget"]))
        w = config["weather_widget"]
        w["enabled"] = enabled
        if "latitude" in data and "longitude" in data:
            try:
                w["latitude"] = float(data["latitude"])
                w["longitude"] = float(data["longitude"])
            except (TypeError, ValueError):
                # Konsistenter Fehler-Zustand: Widget nicht aktivieren und
                # ggf. vorhandenen Playlist-Eintrag entfernen, sonst bliebe
                # ein "aktiviertes" Widget stehen, das nie erscheint.
                w["enabled"] = False
                _purge_pseudo_id(config, WEATHER_WIDGET_ID)
                return jsonify({"status": "error", "message": "Ungültige Koordinaten (Zahlen erwartet, z. B. 49.4875)"}), 400
        if "location_name" in data:
            w["location_name"] = str(data["location_name"])[:60]
        if data.get("unit") in ("celsius", "fahrenheit"):
            w["unit"] = data["unit"]
        if "bg_color" in data:
            w["bg_color"] = str(data["bg_color"])[:20]
        if "text_color" in data:
            w["text_color"] = str(data["text_color"])[:20]
        if enabled and (w.get("latitude") is None or w.get("longitude") is None):
            # Ein Widget ohne Koordinaten zu aktivieren würde es unsichtbar
            # machen (Playlist-Eintrag entsteht nie) - lieber klar ablehnen.
            w["enabled"] = False
            return jsonify({"status": "error", "message": "Wetter-Widget braucht Breiten- und Längengrad"}), 400
        if enabled:
            if WEATHER_WIDGET_ID not in config["playlist"]:
                config["playlist"].append(WEATHER_WIDGET_ID)
        else:
            _purge_pseudo_id(config, WEATHER_WIDGET_ID)
    return jsonify({"status": "ok"})


@app.route("/api/widgets/countdown", methods=["PUT"])
@api_login_required
def api_set_countdown_widget():
    data = request.get_json(silent=True) or {}
    enabled = bool(data.get("enabled"))
    target = data.get("target_datetime", "")
    if enabled and target:
        try:
            datetime.fromisoformat(target)
        except ValueError:
            return jsonify({"status": "error", "message": "Ungültiges Datum/Uhrzeit (ISO-Format erwartet)"}), 400
    with config_transaction() as config:
        config.setdefault("countdown_widget", dict(DEFAULT_CONFIG["countdown_widget"]))
        c = config["countdown_widget"]
        c["enabled"] = enabled
        if "target_datetime" in data:
            c["target_datetime"] = target
        if "label" in data:
            c["label"] = str(data["label"])[:80]
        if "bg_color" in data:
            c["bg_color"] = str(data["bg_color"])[:20]
        if "text_color" in data:
            c["text_color"] = str(data["text_color"])[:20]
        if enabled and not c.get("target_datetime"):
            c["enabled"] = False
            return jsonify({"status": "error", "message": "Countdown-Widget braucht ein Ziel-Datum"}), 400
        if enabled:
            if COUNTDOWN_WIDGET_ID not in config["playlist"]:
                config["playlist"].append(COUNTDOWN_WIDGET_ID)
        else:
            _purge_pseudo_id(config, COUNTDOWN_WIDGET_ID)
    return jsonify({"status": "ok"})


@app.route("/api/widgets/transit", methods=["PUT"])
@api_login_required
def api_set_transit_widget():
    data = request.get_json(silent=True) or {}
    enabled = bool(data.get("enabled"))
    with config_transaction() as config:
        config.setdefault("transit_widget", dict(DEFAULT_CONFIG["transit_widget"]))
        t = config["transit_widget"]
        t["enabled"] = enabled
        if "base_url" in data and str(data["base_url"]).startswith("https://"):
            t["base_url"] = str(data["base_url"])[:200].rstrip("/")
        if "station_id" in data:
            t["station_id"] = str(data["station_id"])[:60]
        if "station_name" in data:
            t["station_name"] = str(data["station_name"])[:80]
        if "max_results" in data:
            try:
                t["max_results"] = max(1, min(8, int(data["max_results"])))
            except (TypeError, ValueError):
                pass
        if "bg_color" in data:
            t["bg_color"] = str(data["bg_color"])[:20]
        if "text_color" in data:
            t["text_color"] = str(data["text_color"])[:20]
        if enabled and not t.get("station_id"):
            t["enabled"] = False
            return jsonify({"status": "error", "message": "ÖPNV-Widget braucht eine Haltestelle (per Suche auswählen)"}), 400
        if enabled:
            if TRANSIT_WIDGET_ID not in config["playlist"]:
                config["playlist"].append(TRANSIT_WIDGET_ID)
        else:
            _purge_pseudo_id(config, TRANSIT_WIDGET_ID)
    return jsonify({"status": "ok"})


@app.route("/api/widgets/transit/search")
@api_login_required
def api_search_transit_stations():
    query = request.args.get("q", "")
    base_url = request.args.get("base_url") or "https://v6.db.transport.rest"
    if not base_url.startswith("https://"):
        return jsonify({"status": "error", "message": "Ungültige Basis-URL"}), 400
    results = search_transit_stations(base_url, query)
    return jsonify({"status": "ok", "results": results})


@app.route("/api/widgets/qr", methods=["PUT"])
@api_login_required
def api_set_qr_widget():
    data = request.get_json(silent=True) or {}
    enabled = bool(data.get("enabled"))
    with config_transaction() as config:
        config.setdefault("qr_widget", dict(DEFAULT_CONFIG["qr_widget"]))
        q = config["qr_widget"]
        q["enabled"] = enabled
        if "url" in data:
            q["url"] = str(data["url"])[:500]
        if "label" in data:
            q["label"] = str(data["label"])[:60]
        if "bg_color" in data:
            q["bg_color"] = str(data["bg_color"])[:20]
        if "text_color" in data:
            q["text_color"] = str(data["text_color"])[:20]
        if enabled and not q.get("url"):
            q["enabled"] = False
            return jsonify({"status": "error", "message": "QR-Widget braucht einen Ziel-Link"}), 400
        if enabled:
            if QR_WIDGET_ID not in config["playlist"]:
                config["playlist"].append(QR_WIDGET_ID)
        else:
            _purge_pseudo_id(config, QR_WIDGET_ID)
    return jsonify({"status": "ok"})


@app.route("/api/widgets/rss-ticker", methods=["PUT"])
@api_login_required
def api_set_rss_ticker():
    data = request.get_json(silent=True) or {}
    with config_transaction() as config:
        config.setdefault("rss_ticker", dict(DEFAULT_CONFIG["rss_ticker"]))
        rt = config["rss_ticker"]
        rt["enabled"] = bool(data.get("enabled"))
        if "feed_url" in data:
            rt["feed_url"] = str(data["feed_url"])[:500]
        if "custom_text" in data:
            rt["custom_text"] = str(data["custom_text"])[:300]
        if "speed" in data:
            try:
                rt["speed"] = max(15, min(300, int(data["speed"])))
            except (TypeError, ValueError):
                pass
        if "bg_color" in data:
            rt["bg_color"] = str(data["bg_color"])[:20]
        if "text_color" in data:
            rt["text_color"] = str(data["text_color"])[:20]
    return jsonify({"status": "ok"})


@app.route("/api/screens", methods=["GET", "POST"])
@api_login_required
def api_screens():
    if request.method == "GET":
        with _last_seen_lock:
            seen = dict(_last_seen_at)
        config = load_config()
        base_url = request.host_url.rstrip("/")
        now = datetime.now()

        def _entry(sid, name, url, playlist_len):
            ts = seen.get(sid)
            try:
                eff_layout = resolve_screen(config, sid).get("layout", "fullscreen")
            except KeyError:
                eff_layout = "fullscreen"
            if eff_layout not in VALID_LAYOUTS:
                eff_layout = "fullscreen"
            return {
                "id": sid, "name": name, "url": url,
                "last_seen": ts.isoformat() if ts else None,
                "seconds_ago": round((now - ts).total_seconds()) if ts else None,
                "item_count": playlist_len,
                "layout": eff_layout,
                "layout_label": LAYOUT_LABELS.get(eff_layout, eff_layout),
            }

        result = [_entry("default", "Standard-Screen",
                         f"{base_url}/player", len(config.get("playlist", [])))]
        for sid, s in config.get("screens", {}).items():
            result.append(_entry(sid, s.get("name", sid),
                                 f"{base_url}/player/{sid}", len(s.get("playlist", []))))
        return jsonify(result)

    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()[:60] or "Neuer Screen"
    sid = _new_screen_id()
    with config_transaction() as config:
        config.setdefault("screens", {})[sid] = {
            "name": name,
            "playlist": [],
            "created_at": datetime.now().isoformat(),
        }
    return jsonify({
        "status": "ok", "id": sid,
        "url": request.host_url.rstrip("/") + f"/player/{sid}",
    })


@app.route("/api/screens/<screen_id>/duplicate", methods=["POST"])
@api_login_required
def api_screen_duplicate(screen_id):
    """Dupliziert einen bestehenden Screen (oder den Standard-Screen) samt
    Playlist, Layout und allen Wiedergabe-Einstellungen - für den typischen
    Gastronomie-Fall 'zwei Bildschirme nebeneinander, fast derselbe Inhalt,
    eine Kleinigkeit anders'."""
    with config_transaction() as config:
        if screen_id == "default":
            src = {k: config[k] for k in SCREEN_FIELDS if config.get(k) is not None}
            base_name = "Standard-Screen"
        else:
            src = config.get("screens", {}).get(screen_id)
            if src is None:
                return jsonify({"status": "error", "message": "Screen nicht gefunden"}), 404
            base_name = src.get("name", screen_id)
        new = copy.deepcopy({k: v for k, v in src.items() if k in SCREEN_FIELDS})
        new["name"] = f"{base_name} (Kopie)"[:60]
        new["created_at"] = datetime.now().isoformat()
        sid = _new_screen_id()
        config.setdefault("screens", {})[sid] = new
    return jsonify({
        "status": "ok", "id": sid,
        "url": request.host_url.rstrip("/") + f"/player/{sid}",
    })


@app.route("/api/screens/<screen_id>/qr.png")
@api_login_required
def api_screen_qr(screen_id):
    """QR-Code mit der Player-URL eines Screens - für das Einrichten von
    Tablets/TVs: Kamera draufhalten, fertig, ohne URL abtippen zu müssen."""
    if not QRCODE_AVAILABLE:
        return jsonify({"status": "error", "message": "qrcode-Paket nicht installiert"}), 404
    config = load_config()
    if screen_id == "default":
        target = request.host_url.rstrip("/") + "/player"
    elif screen_id in config.get("screens", {}):
        target = request.host_url.rstrip("/") + f"/player/{screen_id}"
    else:
        return jsonify({"status": "error", "message": "Screen nicht gefunden"}), 404
    qr = qrcode.QRCode(border=2, box_size=8)
    qr.add_data(target)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return send_file(buf, mimetype="image/png", download_name=f"player-{screen_id}.png")


@app.route("/api/screens/<screen_id>", methods=["PUT", "DELETE"])
@api_login_required
def api_screen_detail(screen_id):
    with config_transaction() as config:
        if screen_id not in config.get("screens", {}):
            return jsonify({"status": "error", "message": "Screen nicht gefunden"}), 404

        if request.method == "DELETE":
            del config["screens"][screen_id]
            with _last_seen_lock:
                _last_seen_at.pop(screen_id, None)
            return jsonify({"status": "ok"})

        data = request.get_json(silent=True) or {}
        target = config["screens"][screen_id]
        if "name" in data:
            target["name"] = str(data["name"]).strip()[:60] or screen_id
        for key in SCREEN_FIELDS:
            if key not in data:
                continue
            if key == "playlist":
                text_ids = valid_pseudo_ids(config)
                target[key] = [f for f in data[key] if (MEDIA_DIR / f).is_file() or f in text_ids]
            elif key == "layout":
                if data[key] in VALID_LAYOUTS:
                    target[key] = data[key]
            elif key == "display_duration":
                try:
                    target[key] = max(1, min(3600, int(data[key])))
                except (TypeError, ValueError):
                    pass
            elif key in ("shuffle", "show_clock", "show_filename", "ken_burns"):
                target[key] = bool(data[key])
            elif key == "item_zone":
                pass  # wird über /api/screens/<id>/zone/<key> gepflegt, nicht hier
            else:
                target[key] = data[key]
    return jsonify({"status": "ok"})


@app.route("/api/zone/<key>", methods=["PUT"])
@app.route("/api/screens/<screen_id>/zone/<key>", methods=["PUT"])
@api_login_required
def api_set_zone(key, screen_id=None):
    # Eigener, schlanker Endpunkt nur für die Bereichs-Zuweisung (Drag&Drop-Tray
    # im Admin). Bewusst getrennt von /api/schedule/<key>: der Zeitplan-Endpunkt
    # baut sein "rule"-Objekt bei jedem PUT komplett neu auf (days/start/end/
    # expires) - würde man von dort aus nur {"zone": "..."} senden, ginge ein
    # eventuell bestehender Zeitplan des Elements verloren. Dieser Endpunkt
    # fasst ausschließlich item_zone an.
    safe = Path(key).name
    data = request.get_json(silent=True) or {}
    zone = data.get("zone", "main")
    if zone not in VALID_ZONES:
        zone = "main"
    with config_transaction() as config:
        valid = (MEDIA_DIR / safe).is_file() or safe in valid_pseudo_ids(config)
        if not valid:
            return jsonify({"status": "error", "message": "Element nicht gefunden"}), 404
        target = _screen_target(config, screen_id)
        if target is None:
            return jsonify({"status": "error", "message": "Screen nicht gefunden"}), 404
        target.setdefault("item_zone", {})
        if zone == "main":
            # "main" ist der Default -> Eintrag entfernen statt "main" zu speichern
            target["item_zone"].pop(safe, None)
        else:
            target["item_zone"][safe] = zone
    return jsonify({"status": "ok"})


@app.route("/api/schedule/<key>", methods=["PUT", "DELETE"])
@api_login_required
def api_set_schedule(key):
    safe = Path(key).name
    zone = None
    if request.method == "PUT":
        data = request.get_json(silent=True) or {}
        zone = data.get("zone")
        if zone not in VALID_ZONES:
            zone = "main"
        rule = {}
        days = data.get("days")
        if isinstance(days, list) and days:
            try:
                rule["days"] = sorted({int(d) for d in days if 0 <= int(d) <= 6})
            except (TypeError, ValueError):
                pass
        start, end = data.get("start"), data.get("end")
        if start and end:
            try:
                _parse_hhmm(start)
                _parse_hhmm(end)
                rule["start"], rule["end"] = start, end
            except (ValueError, AttributeError):
                return jsonify({"status": "error", "message": "Ungültige Uhrzeit (Format HH:MM)"}), 400
        expires = data.get("expires")
        if expires:
            try:
                date.fromisoformat(expires)
                rule["expires"] = expires
            except ValueError:
                return jsonify({"status": "error", "message": "Ungültiges Datum (Format YYYY-MM-DD)"}), 400
    with config_transaction() as config:
        valid = (MEDIA_DIR / safe).is_file() or safe in valid_pseudo_ids(config)
        if not valid:
            return jsonify({"status": "error", "message": "Element nicht gefunden"}), 404
        config.setdefault("item_schedule", {})
        config.setdefault("item_zone", {})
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


@app.route("/api/playlist", methods=["GET", "PUT"])
def api_playlist():
    if request.method == "GET":
        cfg = load_config()
        cfg["media"] = get_media_files()
        cfg.pop("admin_password", None)
        cfg.pop("admin_password_hash", None)
        return jsonify(cfg)
    if not session.get("admin_logged_in"):
        return jsonify({"status": "error", "message": "Nicht autorisiert"}), 401
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"status": "error", "message": "Ungültige JSON-Daten"}), 400
    pw_error = None
    with config_transaction() as config:
        for key in ("playlist", "display_duration", "transition", "shuffle", "show_clock", "show_filename", "ken_burns", "layout"):
            if key in data:
                if key == "playlist":
                    text_ids = valid_pseudo_ids(config)
                    config[key] = [f for f in data[key] if (MEDIA_DIR / f).is_file() or f in text_ids]
                elif key == "layout":
                    if data[key] in VALID_LAYOUTS:
                        config[key] = data[key]
                elif key == "display_duration":
                    try:
                        config[key] = max(1, min(3600, int(data[key])))
                    except (TypeError, ValueError):
                        pass  # ungültigen Wert ignorieren statt mit 500 abzustürzen
                elif key in ("shuffle", "show_clock", "show_filename", "ken_burns"):
                    config[key] = bool(data[key])
                else:
                    config[key] = data[key]
        if "hidden_items" in data:
            if isinstance(data["hidden_items"], list):
                config["hidden_items"] = [Path(str(x)).name for x in data["hidden_items"]][:1000]
            else:
                config["hidden_items"] = []
        if "background_color" in data:
            config["background_color"] = data["background_color"]
        if "background_image" in data:
            config["background_image"] = data["background_image"]
        if "secondary_background_color" in data:
            config["secondary_background_color"] = data["secondary_background_color"]
        if "admin_password" in data:
            pwd = str(data["admin_password"]).strip()
            if len(pwd) >= MIN_PASSWORD_LENGTH:
                config["admin_password_hash"] = generate_password_hash(pwd)
                config["force_password_change"] = False
            else:
                pw_error = f"Passwort muss mindestens {MIN_PASSWORD_LENGTH} Zeichen haben"
    if pw_error:
        return jsonify({"status": "error", "message": pw_error}), 400
    return jsonify({"status": "ok"})


@app.route("/api/player/next")
@app.route("/api/player/next/<screen_id>")
def api_player_next(screen_id=None):
    key = screen_id or "default"
    with _last_seen_lock:
        _last_seen_at[key] = datetime.now()
    config = load_config()
    try:
        screen = resolve_screen(config, screen_id)
    except KeyError:
        return jsonify({"status": "error", "message": "Screen nicht gefunden"}), 404

    # Notfall-Override hat absoluten Vorrang vor allem anderen (Playlist,
    # Zeitpläne, Layout/Zonen) - zeigt IMMER nur die Notfallmeldung, fullscreen,
    # unabhängig vom sonst konfigurierten Layout, damit sie maximal auffällt.
    # Bewusst GLOBAL (nicht pro Screen): ein Notfall soll immer alle
    # Bildschirme erreichen, nicht nur einen einzelnen.
    emergency = config.get("emergency")
    if emergency:
        emergency_item = None
        if emergency.get("media"):
            fp = MEDIA_DIR / emergency["media"]
            if fp.is_file():
                emergency_item = {
                    "filename": emergency["media"],
                    "type": "video" if fp.suffix.lower() in VIDEO_EXTENSIONS else "image",
                    "zone": "main",
                    "url": url_for("serve_media", filename=emergency["media"]),
                }
            # Falls die Datei zwischenzeitlich gelöscht wurde, während der Notfall
            # aktiv war: nicht mit einem kaputten Bild hängenbleiben, sondern auf
            # eine generische Textmeldung zurückfallen.
        if emergency_item is None:
            emergency_item = {
                "filename": "__emergency__",
                "type": "text",
                "zone": "main",
                "text": emergency.get("text") or "Notfall aktiv",
                "bg_color": emergency.get("bg_color", "#dc2626"),
                "text_color": emergency.get("text_color", "#ffffff"),
                "icon": emergency.get("icon", "🚨"),
            }
        return jsonify({
            "items": [emergency_item],
            "layout": "fullscreen",
            "display_duration": screen.get("display_duration", 8),
            "transition": "none",
            "show_clock": screen.get("show_clock", True),
            "show_filename": False,
            "background_color": emergency.get("bg_color", "#dc2626"),
            "background_image": "",
            "secondary_background_color": "#000000",
            "ken_burns": False,
            "opening_hours_banner": None,
        })

    playlist = list(screen.get("playlist", []))
    hidden = set(config.get("hidden_items", []))
    now = datetime.now()
    playlist = [f for f in playlist if f not in hidden and is_item_active(f, config, now)]
    if screen.get("shuffle"):
        random.shuffle(playlist)
    text_slides = config.get("text_slides", {})
    item_zone = screen.get("item_zone", {})
    layout = screen.get("layout", "fullscreen")
    if layout not in VALID_LAYOUTS:
        layout = "fullscreen"
    items = []
    DYNAMIC_WIDGET_BUILDERS = {
        WEATHER_WIDGET_ID: lambda: build_weather_widget_item(config),
        COUNTDOWN_WIDGET_ID: lambda: build_countdown_widget_item(config, now),
        TRANSIT_WIDGET_ID: lambda: build_transit_widget_item(config),
        QR_WIDGET_ID: lambda: build_qr_widget_item(config),
    }
    for name in playlist:
        # Zone auf das aktive Layout klemmen: Feld 3/4 gibt es nur im 2×2-
        # Raster, "secondary" nur in Split-Layouts. Nach einem Layout-Wechsel
        # bleiben so alle Elemente sichtbar statt in toten Zonen zu verschwinden.
        allowed = LAYOUT_ALLOWED_ZONES.get(layout, ("main",))
        zone = item_zone.get(name, "main")
        if zone not in allowed:
            zone = "main"
        if name == HOURS_WIDGET_ID:
            oh_cfg_loop = config.get("opening_hours", {})
            if oh_cfg_loop.get("enabled") and oh_cfg_loop.get("display_mode", "banner") == "slide":
                widget = build_hours_widget_item(config, now)
                widget["zone"] = zone
                items.append(widget)
            continue
        if name in DYNAMIC_WIDGET_BUILDERS:
            # Live-Widgets (Wetter/Countdown/Transit/QR) - werden bei jedem
            # Request neu berechnet (mit interner Cache-TTL je Widget), damit
            # z.B. die Wetter-Anzeige nicht erst nach einem Server-Neustart
            # aktualisiert. Liefert der Builder None (Widget deaktiviert oder
            # externe API gerade nicht erreichbar), wird der Slide einfach
            # übersprungen statt die ganze Playlist zu unterbrechen.
            widget = DYNAMIC_WIDGET_BUILDERS[name]()
            if widget:
                widget["zone"] = zone
                items.append(widget)
            continue
        if name in text_slides:
            slide = text_slides[name]
            items.append({
                "filename": name,
                "type": "text",
                "zone": zone,
                "text": slide.get("text", ""),
                "bg_color": slide.get("bg_color", "#111827"),
                "text_color": slide.get("text_color", "#ffffff"),
                "icon": slide.get("icon", ""),
            })
            continue
        fp = MEDIA_DIR / name
        if fp.is_file():
            items.append({
                "filename": name,
                "url": url_for("serve_media", filename=name),
                "type": "video" if fp.suffix.lower() in VIDEO_EXTENSIONS else "image",
                "zone": zone,
            })
    oh_cfg = config.get("opening_hours", {})
    opening_hours_banner = None
    if oh_cfg.get("enabled") and oh_cfg.get("display_mode", "banner") == "banner":
        status = compute_hours_status(config, now)
        opening_hours_banner = {
            "text": status["text"],
            "bg_color": oh_cfg.get("bg_color", "#0f766e"),
            "text_color": oh_cfg.get("text_color", "#ffffff"),
            "icon": "✅" if status["open_now"] else "🔒",
        }

    return jsonify({
        "items": items,
        "layout": layout,
        "display_duration": screen.get("display_duration", 8),
        "transition": screen.get("transition", "fade"),
        "show_clock": screen.get("show_clock", True),
        "show_filename": screen.get("show_filename", False),
        "background_color": screen.get("background_color", "#000000"),
        "background_image": screen.get("background_image", ""),
        "secondary_background_color": screen.get("secondary_background_color", "#000000"),
        "ken_burns": screen.get("ken_burns", False),
        "opening_hours_banner": opening_hours_banner,
        "rss_ticker": build_rss_ticker(config),
    })


@app.route("/media/<path:filename>")
def serve_media(filename):
    safe = Path(filename).name
    if not session.get("admin_logged_in"):
        hidden = set(load_config().get("hidden_items", []))
        if safe in hidden:
            return jsonify({"status": "error", "message": "Nicht gefunden"}), 404
    return send_from_directory(str(MEDIA_DIR), safe)


# ── Error Handler ──


@app.errorhandler(413)
def _413(_e):
    return jsonify({"status": "error", "message": "Datei zu gross (max. 500 MB)"}), 413


@app.errorhandler(404)
def _404(_e):
    return jsonify({"status": "error", "message": "Nicht gefunden"}), 404


if __name__ == "__main__":
    print("=" * 56, file=sys.stderr)
    print("  🖼️  Digital Signage Server", file=sys.stderr)
    print(f"  Admin:  http://{HOST if HOST != '0.0.0.0' else 'localhost'}:{PORT}/admin", file=sys.stderr)
    print(f"  Player: http://{HOST if HOST != '0.0.0.0' else 'localhost'}:{PORT}/player", file=sys.stderr)
    print("=" * 56, file=sys.stderr)
    app.run(host=HOST, port=PORT, debug=False)
