"""Konfiguration, Anzeige-Regeln und gemeinsame Validierung.

Single Source of Truth für: Datenpfade, Default-Konfiguration, Layouts/Zonen,
Zeitplan-/Öffnungszeiten-Logik, Screen-Auflösung und Eingabe-Validierung.
"""
from __future__ import annotations

import copy
import json
import os
import re
import secrets
import sys
import threading
from contextlib import contextmanager
from datetime import date, datetime, time as dtime
from pathlib import Path

from werkzeug.security import generate_password_hash

APP_DIR = Path(__file__).parent.resolve()
# SIGNAGE_DATA_DIR erlaubt Tests und abweichende Datenpfade (config.json + media/)
# ohne die App-Dateien anzufassen. Standard: App-Verzeichnis.
DATA_DIR = Path(os.environ.get("SIGNAGE_DATA_DIR", str(APP_DIR))).resolve()
MEDIA_DIR = DATA_DIR / "media"
CONFIG_FILE = DATA_DIR / "config.json"


def server_timezone_label() -> str:
    """Anzeigename der Container-Zeitzone (IANA-Name, sonst Kürzel/Offset)."""
    try:
        lines = Path("/etc/timezone").read_text(encoding="utf-8").splitlines()
        if lines and lines[0].strip():
            return lines[0].strip()
    except OSError:
        pass
    try:
        target = os.path.realpath("/etc/localtime")
        marker = "/zoneinfo/"
        if marker in target:
            return target.split(marker, 1)[1]
    except OSError:
        pass
    now = datetime.now().astimezone()
    return now.tzname() or now.strftime("UTC%z")


def server_time_payload(now: datetime | None = None) -> dict:
    """Uhrzeit des Servers inkl. Zeitzone und ISO-Zeitstempel mit Millisekunden.

    Die Admin-UI tickt damit sekundengenau weiter (statt nur alle 15 s zu
    springen) und kann die Abweichung zur Browser-Uhr ehrlich anzeigen.
    """
    aware = (now or datetime.now()).astimezone()
    return {
        "server_time": aware.strftime("%H:%M:%S"),
        "server_timezone": server_timezone_label(),
        "server_now": aware.isoformat(timespec="milliseconds"),
    }

# Widget-Pseudo-IDs: keine Dateien, sondern dynamisch erzeugte Slides.
HOURS_WIDGET_ID = "__hours_widget__"
WEATHER_WIDGET_ID = "__widget_weather__"
COUNTDOWN_WIDGET_ID = "__widget_countdown__"
TRANSIT_WIDGET_ID = "__widget_transit__"
QR_WIDGET_ID = "__widget_qr__"
WIDGET_PSEUDO_IDS = (HOURS_WIDGET_ID, WEATHER_WIDGET_ID, COUNTDOWN_WIDGET_ID,
                     TRANSIT_WIDGET_ID, QR_WIDGET_ID)

VALID_LAYOUTS = ("fullscreen", "main_ticker", "main_sidebar", "split_2up", "grid_4")
# Zonen: "main" + "secondary" sind die klassischen Split-Bereiche; "third" und
# "fourth" kommen im 2×2-Raster-Layout (grid_4) hinzu.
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
VALID_TRANSITIONS = ("fade", "slide", "none")

# Felder, die zwischen Screens unabhängig sind. Alles andere (Medienbibliothek,
# item_schedule, text_slides, emergency, opening_hours) ist bewusst GLOBAL und
# gilt für alle Screens gleich – z.B. soll ein Notfall-Alarm immer alle
# Bildschirme erreichen, nicht nur einen.
SCREEN_FIELDS = (
    "playlist", "layout", "item_zone", "display_duration", "transition",
    "shuffle", "show_clock", "show_filename", "ken_burns",
    "background_color", "background_image", "secondary_background_color",
)

MAX_TEXT_SLIDE_LENGTH = 280
MIN_PASSWORD_LENGTH = 12
MAX_UPLOAD_BYTES = 500 * 1024 * 1024

# Absichtlich KEIN Default-Passwort: der Installer setzt einen Hash aus dem
# gewählten/generierten Admin-Passwort (oder SIGNAGE_ADMIN_PASSWORD beim
# manuellen Start). Ohne Hash ist der Login gesperrt statt auf "admin" zu lauten.
DEFAULT_CONFIG = {
    "display_duration": 8,
    "transition": "fade",
    "shuffle": False,
    "show_clock": True,
    "show_filename": False,
    "ken_burns": False,
    "layout": "fullscreen",
    "background_color": "#000000",
    "background_image": "",
    "secondary_background_color": "#000000",
    "hidden_items": [],
    "admin_password_hash": "",
    "force_password_change": False,
    "playlist": [],
    "item_schedule": {},   # {key: {"days":[0-6], "start":"HH:MM", "end":"HH:MM", "expires":"YYYY-MM-DD"}}
    "text_slides": {},     # {id: {"text":..., "bg_color":..., "text_color":..., "icon":..., "created_at":...}}
    "item_zone": {},       # {key: "secondary"} – fehlender Eintrag = "main" (Standard-Bereich)
    "emergency": None,     # None oder {"text":..., "bg_color":..., "text_color":..., "icon":...}
    "opening_hours": {
        "enabled": False,
        "display_mode": "banner",  # "banner" (immer sichtbar, unten), "slide" oder "off"
        "hours": {},        # {"0":{"open":"08:00","close":"18:00"}, ...} Mo=0..So=6
        "bg_color": "#0f766e",
        "text_color": "#ffffff",
        "closed_text": "Geschlossen",
        "open_prefix": "Geöffnet bis",
    },
    "weather_widget": {
        "enabled": False,
        "latitude": None, "longitude": None, "location_name": "",
        "unit": "celsius",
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
        "base_url": "https://v6.db.transport.rest",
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
    # {screen_id: {"name", "playlist", "layout", "item_zone", "display_duration", …}}
    # Der "Default-Screen" ist bewusst KEIN Eintrag hier – er besteht aus den
    # Top-Level-Feldern von config selbst. Dadurch bleiben bestehende
    # Installationen ohne Migration lauffähig (siehe resolve_screen()).
}

# Abschnitte, deren Unterfelder beim Laden mit den Defaults gemerged werden,
# damit neue Optionen in alten config.json-Dateien nie fehlen.
_DICT_SECTIONS = ("opening_hours", "weather_widget", "countdown_widget",
                  "transit_widget", "qr_widget", "rss_ticker")

_HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_HHMM_RE = re.compile(r"^(\d{1,2}):(\d{2})$")

_config_lock = threading.Lock()


# ── Laden / Speichern ───────────────────────────────────────────────────────

def _merge_defaults(data: object) -> dict:
    """Baut eine vollständige Konfiguration, ohne DEFAULT_CONFIG zu teilen.

    deepcopy ist zwingend: bei verschachtelten Dicts (opening_hours, widgets)
    würde sonst jede Änderung an einer frisch geladenen Config das globale
    DEFAULT_CONFIG mitverändern (Lost-Update/Leak zwischen Requests).
    """
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    if not isinstance(data, dict):
        return cfg
    for key, value in data.items():
        if key in _DICT_SECTIONS and isinstance(value, dict):
            section = copy.deepcopy(DEFAULT_CONFIG[key])
            section.update(value)
            cfg[key] = section
        else:
            cfg[key] = copy.deepcopy(value)
    return cfg


def _read_config_file() -> dict:
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            print(f"⚠️  config.json ungültig oder nicht lesbar ({e}) – "
                  f"verwende Standard-Konfiguration, bis sie neu gespeichert wird.", file=sys.stderr)
            return copy.deepcopy(DEFAULT_CONFIG)
        return _merge_defaults(data)
    return copy.deepcopy(DEFAULT_CONFIG)


def _write_config_file_locked(config: dict) -> None:
    # Muss innerhalb von _config_lock aufgerufen werden. Atomar: erst
    # Temp-Datei, dann per rename ersetzen, damit nie halbe JSON-Dateien
    # gelesen werden.
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(CONFIG_FILE)


def load_config() -> dict:
    """Für reine Lesezugriffe. Für Lese-Ändern-Schreiben-Zyklen IMMER
    config_transaction() verwenden – load_config()+save_config() als zwei
    getrennte Schritte wäre nicht nebenläufigkeitssicher (Lost Updates)."""
    with _config_lock:
        config = _read_config_file()
        if config.get("admin_password"):
            # Migration alter Klartext-Passwörter aus früheren Versionen
            config["admin_password_hash"] = generate_password_hash(str(config.pop("admin_password")))
            _write_config_file_locked(config)
        if not isinstance(config.get("screens"), dict):
            config["screens"] = {}
        return config


def save_config(config: dict) -> None:
    with _config_lock:
        _write_config_file_locked(config)


@contextmanager
def config_transaction():
    """Hält den Lock über den GESAMTEN Lese-Ändern-Schreiben-Zyklus.
    Nutzung: `with config_transaction() as config: config["x"] = y`"""
    with _config_lock:
        config = _read_config_file()
        if not isinstance(config.get("screens"), dict):
            config["screens"] = {}
        yield config
        _write_config_file_locked(config)


def ensure_section(config: dict, key: str) -> dict:
    """Liefert einen Dict-Abschnitt der Config, legt ihn bei Bedarf als
    tiefe Kopie des Defaults an (nie eine Referenz auf DEFAULT_CONFIG)."""
    section = config.get(key)
    if not isinstance(section, dict):
        section = copy.deepcopy(DEFAULT_CONFIG[key])
        config[key] = section
    return section


# ── Validierung ─────────────────────────────────────────────────────────────

def valid_color(value: object, fallback: str = "#000000") -> str:
    text = str(value or "").strip()
    return text if _HEX_COLOR_RE.match(text) else fallback


def parse_hhmm(value: object) -> dtime:
    if not isinstance(value, str):
        raise ValueError("Uhrzeit muss im Format HH:MM vorliegen")
    match = _HHMM_RE.match(value.strip())
    if not match:
        raise ValueError(f"Ungültige Uhrzeit: {value!r} (Format HH:MM erwartet)")
    return dtime(int(match.group(1)), int(match.group(2)))


def parse_iso_date(value: object) -> date:
    if not isinstance(value, str):
        raise ValueError("Datum muss Text sein")
    return date.fromisoformat(value)


def valid_transition(value: object, fallback: str = "fade") -> str:
    return value if value in VALID_TRANSITIONS else fallback


def valid_layout(value: object, fallback: str = "fullscreen") -> str:
    return value if value in VALID_LAYOUTS else fallback


def clamp_int(value: object, low: int, high: int, fallback: int) -> int:
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return fallback


# ── Öffnungszeiten ──────────────────────────────────────────────────────────

def compute_hours_status(config: dict, now: datetime | None = None) -> dict:
    """Berechnet den aktuellen Öffnungsstatus aus der Wochentag-Konfiguration.
    Behandelt Zeitfenster über Mitternacht (z.B. 18:00–01:00): dafür wird
    sowohl das heutige als auch das gestrige Fenster geprüft."""
    now = now or datetime.now()
    opening = config.get("opening_hours", {}) if isinstance(config.get("opening_hours"), dict) else {}
    hours = opening.get("hours", {}) if isinstance(opening.get("hours"), dict) else {}
    t = now.time()
    open_prefix = opening.get("open_prefix", "Geöffnet bis")

    today = hours.get(str(now.weekday()))
    if isinstance(today, dict) and today.get("open") and today.get("close"):
        try:
            start, end = parse_hhmm(today["open"]), parse_hhmm(today["close"])
            if start <= end:
                if start <= t <= end:
                    return {"open_now": True, "text": f"{open_prefix} {today['close']} Uhr"}
            elif t >= start:
                return {"open_now": True, "text": f"{open_prefix} {today['close']} Uhr"}
        except (ValueError, TypeError):
            pass

    yesterday = hours.get(str((now.weekday() - 1) % 7))
    if isinstance(yesterday, dict) and yesterday.get("open") and yesterday.get("close"):
        try:
            start, end = parse_hhmm(yesterday["open"]), parse_hhmm(yesterday["close"])
            if start > end and t <= end:
                return {"open_now": True, "text": f"{open_prefix} {yesterday['close']} Uhr"}
        except (ValueError, TypeError):
            pass

    return {"open_now": False, "text": opening.get("closed_text", "Geschlossen")}


def build_hours_widget_item(config: dict, now: datetime | None = None) -> dict:
    status = compute_hours_status(config, now)
    opening = config.get("opening_hours", {}) if isinstance(config.get("opening_hours"), dict) else {}
    return {
        "filename": HOURS_WIDGET_ID,
        "type": "text",
        "text": status["text"],
        "bg_color": valid_color(opening.get("bg_color"), "#0f766e"),
        "text_color": valid_color(opening.get("text_color"), "#ffffff"),
        "icon": "✅" if status["open_now"] else "🔒",
    }


def is_item_active(key: str, config: dict, now: datetime | None = None) -> bool:
    """Prüft, ob ein Playlist-Item laut Zeitplan/Ablaufdatum gerade aktiv ist."""
    schedules = config.get("item_schedule", {})
    rule = schedules.get(key) if isinstance(schedules, dict) else None
    if not isinstance(rule, dict) or not rule:
        return True
    now = now or datetime.now()
    expires = rule.get("expires")
    if expires:
        try:
            if now.date() > parse_iso_date(expires):
                return False
        except (ValueError, TypeError):
            pass
    days = rule.get("days")
    if isinstance(days, list) and days:
        try:
            if now.weekday() not in {int(d) for d in days}:
                return False
        except (TypeError, ValueError):
            pass
    start, end = rule.get("start"), rule.get("end")
    if start and end:
        try:
            t = now.time()
            s, e = parse_hhmm(start), parse_hhmm(end)
            if s <= e:
                if not (s <= t <= e):
                    return False
            elif not (t >= s or t <= e):  # Fenster über Mitternacht
                return False
        except (ValueError, TypeError):
            pass
    return True


# ── Screens ─────────────────────────────────────────────────────────────────

def new_screen_id() -> str:
    return "scr_" + secrets.token_hex(8)


def valid_pseudo_ids(config: dict) -> set:
    """Alle aktuell gültigen Nicht-Datei-IDs (Text-Slides + aktive Slide-Widgets).
    Der RSS-Ticker ist kein Playlist-Slide (permanente Laufschrift)."""
    ids = set(config.get("text_slides", {}).keys()) if isinstance(config.get("text_slides"), dict) else set()
    opening = config.get("opening_hours", {}) if isinstance(config.get("opening_hours"), dict) else {}
    if opening.get("enabled") and opening.get("display_mode", "banner") == "slide":
        ids.add(HOURS_WIDGET_ID)
    weather = config.get("weather_widget", {}) if isinstance(config.get("weather_widget"), dict) else {}
    if weather.get("enabled"):
        ids.add(WEATHER_WIDGET_ID)
    countdown = config.get("countdown_widget", {}) if isinstance(config.get("countdown_widget"), dict) else {}
    if countdown.get("enabled"):
        ids.add(COUNTDOWN_WIDGET_ID)
    transit = config.get("transit_widget", {}) if isinstance(config.get("transit_widget"), dict) else {}
    if transit.get("enabled"):
        ids.add(TRANSIT_WIDGET_ID)
    qr = config.get("qr_widget", {}) if isinstance(config.get("qr_widget"), dict) else {}
    if qr.get("enabled") and qr.get("url"):
        ids.add(QR_WIDGET_ID)
    return ids


def normalize_playlist(items: object, config: dict) -> list[str] | None:
    """Filtert eine Playlist auf existierende Dateien/Pseudo-IDs. Gibt None
    zurück, wenn keine Liste übergeben wurde (Aufrufer behält dann den alten
    Wert, statt ihn versehentlich zu leeren)."""
    if not isinstance(items, list):
        return None
    pseudo = valid_pseudo_ids(config)
    cleaned: list[str] = []
    for raw in items:
        if not isinstance(raw, str):
            continue
        name = Path(raw).name
        if name != raw:
            continue  # keine Pfade/Verzeichniswechsel in der Playlist
        if (MEDIA_DIR / name).is_file() or name in pseudo:
            if name not in cleaned:
                cleaned.append(name)
    return cleaned


def resolve_screen(config: dict, screen_id: str | None) -> dict:
    """Effektive Anzeige-Einstellungen für einen Screen (None/"default" =
    Standard-Screen; benannte Screens erben fehlende Felder vom Standard).
    Wirft KeyError, wenn screen_id gesetzt ist, aber nicht existiert."""
    base = {key: copy.deepcopy(config.get(key, DEFAULT_CONFIG.get(key))) for key in SCREEN_FIELDS}
    if not screen_id or screen_id == "default":
        base["name"] = "Standard-Screen"
        return base
    screens = config.get("screens", {}) if isinstance(config.get("screens"), dict) else {}
    screen = screens.get(screen_id)
    if not isinstance(screen, dict):
        raise KeyError(screen_id)
    base.update({key: copy.deepcopy(value) for key, value in screen.items() if key in SCREEN_FIELDS})
    base["name"] = screen.get("name", screen_id)
    return base


def screen_target(config: dict, screen_id: str | None) -> dict | None:
    """Beschreibbares Dict für Schreibzugriffe in einer config_transaction()."""
    if not screen_id or screen_id == "default":
        return config
    screens = config.get("screens", {}) if isinstance(config.get("screens"), dict) else {}
    target = screens.get(screen_id)
    return target if isinstance(target, dict) else None


def purge_pseudo_id(config: dict, pseudo_id: str) -> None:
    """Entfernt eine Widget-Pseudo-ID aus Playlist, Zone und Zeitplan des
    Standard-Screens und aller benannten Screens (keine Geister-Slides)."""
    playlist = config.get("playlist")
    if isinstance(playlist, list):
        config["playlist"] = [name for name in playlist if name != pseudo_id]
    if isinstance(config.get("item_zone"), dict):
        config["item_zone"].pop(pseudo_id, None)
    if isinstance(config.get("item_schedule"), dict):
        config["item_schedule"].pop(pseudo_id, None)
    for screen in config.get("screens", {}).values() if isinstance(config.get("screens"), dict) else []:
        if not isinstance(screen, dict):
            continue
        if isinstance(screen.get("playlist"), list):
            screen["playlist"] = [name for name in screen["playlist"] if name != pseudo_id]
        if isinstance(screen.get("item_zone"), dict):
            screen["item_zone"].pop(pseudo_id, None)


def setup_data_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
