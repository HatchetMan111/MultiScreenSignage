"""Optionale Widgets: Wetter, Countdown, ÖPNV, QR-Code und News-Ticker.

Alle externen Abrufe sind fehlertolerant: ein Ausfall liefert None bzw. den
letzten bekannten Stand, damit ein einzelnes Widget nie den Player blockiert.
"""
from __future__ import annotations

import base64
import io
import json
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime

from config_store import (
    COUNTDOWN_WIDGET_ID, QR_WIDGET_ID, TRANSIT_WIDGET_ID, WEATHER_WIDGET_ID,
    valid_color,
)

try:
    import qrcode
    QRCODE_AVAILABLE = True
except ImportError:
    QRCODE_AVAILABLE = False

try:
    from PIL import Image, ImageDraw, ImageFont
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False

USER_AGENT = "MultiScreenSignage/1.0"
MAX_FETCH_BYTES = 2 * 1024 * 1024  # Schutz vor riesigen Antworten/Feeds


def _http_get_json(url: str, timeout: int = 6) -> dict | list | None:
    """Kleiner JSON-GET-Helfer (stdlib urllib, kein extra Paket nötig).
    Gibt bei jedem Fehler None zurück – nie eine Exception an den Request."""
    if not isinstance(url, str) or urllib.parse.urlparse(url).scheme not in ("http", "https"):
        print(f"⚠️  Ungültige URL für Abruf: {url!r}", file=sys.stderr)
        return None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(MAX_FETCH_BYTES + 1)
        if len(raw) > MAX_FETCH_BYTES:
            print(f"⚠️  Antwort zu groß ({url}) – ignoriert", file=sys.stderr)
            return None
        return json.loads(raw.decode("utf-8"))
    except Exception as e:
        print(f"⚠️  HTTP-Abruf fehlgeschlagen ({url}): {e}", file=sys.stderr)
        return None


# ── Wetter-Widget (Open-Meteo, keylos) ──────────────────────────────────────
_weather_cache = {"key": None, "data": None, "fetched_at": 0.0}
WEATHER_CACHE_TTL = 30 * 60  # 30 Min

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
        # Fehlgeschlagen: nur den letzten Stand DERSELBEN Konfiguration liefern,
        # sonst könnte bei Standortwechsel das Wetter des alten Orts erscheinen.
        return _weather_cache["data"] if _weather_cache["key"] == key else None
    result = {
        "temperature": current.get("temperature_2m"),
        "icon": WEATHER_ICONS.get(current.get("weather_code"), "🌡️"),
    }
    _weather_cache.update({"key": key, "data": result, "fetched_at": now_ts})
    return result


def build_weather_widget_item(config: dict) -> dict | None:
    widget = config.get("weather_widget", {})
    if not isinstance(widget, dict) or not widget.get("enabled"):
        return None
    if widget.get("latitude") is None or widget.get("longitude") is None:
        return None
    data = fetch_weather(widget["latitude"], widget["longitude"], widget.get("unit", "celsius"))
    if not data or data.get("temperature") is None:
        return None
    unit_symbol = "°F" if widget.get("unit") == "fahrenheit" else "°C"
    location = (widget.get("location_name") or "").strip()
    text = f"{round(data['temperature'])}{unit_symbol}" + (f"\n{location}" if location else "")
    return {
        "filename": WEATHER_WIDGET_ID, "type": "text",
        "text": text, "icon": data["icon"],
        "bg_color": valid_color(widget.get("bg_color"), "#1d4ed8"),
        "text_color": valid_color(widget.get("text_color"), "#ffffff"),
    }


# ── Countdown-Widget (rein lokal berechnet, keine API) ──────────────────────
def build_countdown_widget_item(config: dict, now: datetime | None = None) -> dict | None:
    widget = config.get("countdown_widget", {})
    if not isinstance(widget, dict) or not widget.get("enabled") or not widget.get("target_datetime"):
        return None
    now = now or datetime.now()
    try:
        target = datetime.fromisoformat(str(widget["target_datetime"]))
    except (ValueError, TypeError):
        return None
    label = widget.get("label") or "Noch bis zum großen Tag"
    total_seconds = (target - now).total_seconds()
    if total_seconds <= 0:
        text, icon = f"{label}\n🎉 Es ist so weit!", "🎉"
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
        text, icon = f"{label}\n{value}", "⏳"
    return {
        "filename": COUNTDOWN_WIDGET_ID, "type": "text",
        "text": text, "icon": icon,
        "bg_color": valid_color(widget.get("bg_color"), "#7c3aed"),
        "text_color": valid_color(widget.get("text_color"), "#ffffff"),
    }


# ── ÖPNV/Transit-Widget (transport.rest-kompatible API) ─────────────────────
_transit_cache = {"key": None, "data": None, "fetched_at": 0.0}
TRANSIT_CACHE_TTL = 60


def _parse_iso_datetime(value: str) -> datetime | None:
    """ISO-Zeitstempel robust parsen – Python 3.10 kennt das 'Z'-Suffix noch nicht."""
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def fetch_transit_departures(base_url: str, station_id: str, max_results: int) -> list[dict] | None:
    key = f"{base_url}:{station_id}:{max_results}"
    now_ts = time.time()
    if _transit_cache["key"] == key and (now_ts - _transit_cache["fetched_at"]) < TRANSIT_CACHE_TTL:
        return _transit_cache["data"]
    url = (f"{base_url.rstrip('/')}/stops/{urllib.parse.quote(station_id)}/departures"
           f"?results={int(max_results)}&duration=90")
    data = _http_get_json(url)
    if data is None:
        return _transit_cache["data"] if _transit_cache["key"] == key else None
    raw = data if isinstance(data, list) else (data.get("departures", []) if isinstance(data, dict) else [])
    result = []
    now_local = datetime.now().astimezone()
    for dep in raw[:max_results]:
        if not isinstance(dep, dict):
            continue
        when = dep.get("when") or dep.get("plannedWhen")
        dep_time = _parse_iso_datetime(when) if isinstance(when, str) else None
        if dep_time is None:
            continue
        if dep_time.tzinfo is None:
            dep_time = dep_time.astimezone()
        minutes = round((dep_time - now_local).total_seconds() / 60)
        if minutes < 0:
            continue
        line_name = (dep.get("line") or {}).get("name", "?")
        result.append({
            "line": line_name,
            "direction": dep.get("direction", ""),
            "minutes": minutes,
        })
    _transit_cache.update({"key": key, "data": result, "fetched_at": now_ts})
    return result


def build_transit_widget_item(config: dict) -> dict | None:
    widget = config.get("transit_widget", {})
    if not isinstance(widget, dict) or not widget.get("enabled") or not widget.get("station_id"):
        return None
    departures = fetch_transit_departures(
        widget.get("base_url") or "https://v6.db.transport.rest",
        widget["station_id"],
        widget.get("max_results", 4),
    )
    if not departures:
        return None
    lines = [f"{d['line']} → {d['direction']}  ·  {d['minutes']} Min" for d in departures]
    station = (widget.get("station_name") or "").strip()
    text = (f"{station}\n" if station else "") + "\n".join(lines)
    return {
        "filename": TRANSIT_WIDGET_ID, "type": "text",
        "text": text, "icon": "🚌",
        "bg_color": valid_color(widget.get("bg_color"), "#0f172a"),
        "text_color": valid_color(widget.get("text_color"), "#ffffff"),
    }


def search_transit_stations(base_url: str, query: str) -> list[dict]:
    """Haltestellensuche für die Admin-UI (Name -> Stop-ID)."""
    if not query or len(query) < 2 or len(query) > 80:
        return []
    if not base_url.startswith("https://") or len(base_url) > 200:
        return []
    url = f"{base_url.rstrip('/')}/locations?query={urllib.parse.quote(query)}&results=6&poi=false&addresses=false"
    data = _http_get_json(url)
    if not isinstance(data, list):
        return []
    out = []
    for loc in data:
        if isinstance(loc, dict) and loc.get("id") and loc.get("name"):
            out.append({"id": str(loc["id"])[:80], "name": str(loc["name"])[:120]})
    return out


# ── QR-Code-Widget (lokal generiert, kein externer Dienst) ──────────────────
_qr_cache: dict[tuple[str, str], dict] = {}


def build_qr_widget_item(config: dict) -> dict | None:
    widget = config.get("qr_widget", {})
    if not isinstance(widget, dict) or not widget.get("enabled") or not widget.get("url") or not QRCODE_AVAILABLE:
        return None
    url = str(widget["url"])
    label = (widget.get("label") or "").strip()
    cache_key = (url, label)
    cached = _qr_cache.get(cache_key)
    if cached:
        return dict(cached)
    try:
        qr = qrcode.QRCode(border=2, box_size=10)
        qr.add_data(url)
        qr.make(fit=True)
        qr_img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
        pad = 40
        if label and PIL_AVAILABLE:
            qr_img = _render_qr_label(qr_img, label, pad)
        elif PIL_AVAILABLE:
            qw, qh = qr_img.size
            canvas = Image.new("RGB", (qw + pad * 2, qh + pad * 2), "white")
            canvas.paste(qr_img, (pad, pad))
            qr_img = canvas
        buf = io.BytesIO()
        qr_img.save(buf, format="PNG")
        data_uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception as e:
        print(f"⚠️  QR-Code-Generierung fehlgeschlagen: {e}", file=sys.stderr)
        return None
    item = {
        "filename": QR_WIDGET_ID, "type": "image",
        "url": data_uri,
        "filename_label": "📱 QR-Code" + (f": {label}" if label else ""),
        "bg_color": valid_color(widget.get("bg_color"), "#111827"),
        "text_color": valid_color(widget.get("text_color"), "#ffffff"),
    }
    if len(_qr_cache) > 8:
        _qr_cache.clear()
    _qr_cache[cache_key] = item
    return dict(item)


def _render_qr_label(qr_img: "Image.Image", label: str, pad: int) -> "Image.Image":
    """QR-Code mit Beschriftung darunter auf weißes Canvas setzen."""
    label_h = 70
    qw, qh = qr_img.size
    canvas = Image.new("RGB", (qw + pad * 2, qh + pad * 2 + label_h), "white")
    canvas.paste(qr_img, (pad, pad))
    draw = ImageDraw.Draw(canvas)
    font = None
    for font_path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    ):
        try:
            font = ImageFont.truetype(font_path, 32)
            break
        except Exception:
            continue
    if font is None:
        font = ImageFont.load_default()
    bbox = draw.textbbox((0, 0), label, font=font)
    text_width = bbox[2] - bbox[0]
    draw.text(((qw + pad * 2 - text_width) / 2, qh + pad * 2 + 12), label, fill="black", font=font)
    return canvas


# ── RSS-/News-Ticker (persistente Laufschrift, kein Playlist-Slide) ─────────
_rss_cache = {"key": None, "data": None, "fetched_at": 0.0}
RSS_CACHE_TTL = 10 * 60


def fetch_rss_headlines(feed_url: str, max_items: int = 8) -> list[str]:
    key = feed_url
    now_ts = time.time()
    if _rss_cache["key"] == key and (now_ts - _rss_cache["fetched_at"]) < RSS_CACHE_TTL:
        return list(_rss_cache["data"] or [])
    if not isinstance(feed_url, str) or urllib.parse.urlparse(feed_url).scheme not in ("http", "https"):
        return []
    try:
        req = urllib.request.Request(feed_url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=6) as resp:
            raw = resp.read(MAX_FETCH_BYTES + 1)
        if len(raw) > MAX_FETCH_BYTES:
            return []
        root = ET.fromstring(raw)
        titles = []
        for el in root.iter():
            if str(el.tag).lower().endswith("title") and el.text and el.text.strip():
                titles.append(el.text.strip())
        # Der erste <title> ist bei RSS 2.0 meist der Feed-Titel selbst.
        if len(titles) > 1:
            titles = titles[1:]
        result = titles[:max_items]
        _rss_cache.update({"key": key, "data": result, "fetched_at": now_ts})
        return result
    except Exception as e:
        print(f"⚠️  RSS-Abruf fehlgeschlagen ({feed_url}): {e}", file=sys.stderr)
        return list(_rss_cache["data"] or []) if _rss_cache["key"] == key else []


def build_rss_ticker(config: dict) -> dict | None:
    ticker = config.get("rss_ticker", {})
    if not isinstance(ticker, dict) or not ticker.get("enabled"):
        return None
    parts = []
    if ticker.get("custom_text", "").strip():
        parts.append(ticker["custom_text"].strip())
    if ticker.get("feed_url", "").strip():
        parts.extend(fetch_rss_headlines(ticker["feed_url"].strip()))
    if not parts:
        return None
    return {
        "text": "     •     ".join(parts),
        "speed": ticker.get("speed", 60),
        "bg_color": valid_color(ticker.get("bg_color"), "#111827"),
        "text_color": valid_color(ticker.get("text_color"), "#ffffff"),
    }
