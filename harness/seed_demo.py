#!/usr/bin/env python3
"""Legt fiktive Demo-Inhalte in SIGNAGE_DATA_DIR an (für UI-Tests/Vorschaubild).

Aufruf:
    SIGNAGE_DATA_DIR=/tmp/signage-demo python3 harness/seed_demo.py
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "signage-app"))

DATA_DIR = Path(os.environ.get("SIGNAGE_DATA_DIR", "/tmp/signage-demo")).resolve()
MEDIA_DIR = DATA_DIR / "media"
PASSWORD = os.environ.get("DEMO_PASSWORD", "DemoPasswort1234")


def _font(size: int):
    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    ):
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    return ImageFont.load_default()


def make_card(filename: str, title: str, subtitle: str, bg: tuple, accent: tuple) -> None:
    img = Image.new("RGB", (1920, 1080), bg)
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, 1920, 22], fill=accent)
    draw.rectangle([80, 80, 1840, 1000], outline=accent, width=4)
    draw.text((120, 360), title, font=_font(140), fill=(255, 255, 255))
    draw.text((124, 560), subtitle, font=_font(64), fill=accent)
    draw.text((124, 860), "Demo-Inhalt · MultiScreenSignage", font=_font(38), fill=(190, 196, 210))
    img.save(MEDIA_DIR / filename, optimize=True)


def main() -> None:
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    existing_hash = None
    config_file = DATA_DIR / "config.json"
    if config_file.exists():
        try:
            existing_hash = json.loads(config_file.read_text(encoding="utf-8")).get("admin_password_hash")
        except Exception:
            existing_hash = None
    make_card("speisekarte.png", "Tageskarte", "Suppe · Hauptgang · Dessert", (20, 32, 52), (226, 161, 59))
    make_card("getraenke.png", "Getränkekarte", "Kaffee · Tee · Limonade", (15, 52, 48), (120, 200, 170))
    make_card("aktion.png", "Kaffee & Kuchen", "Heute nur 4,90 €", (52, 26, 60), (235, 170, 230))
    make_card("willkommen.png", "Willkommen", "Schön, dass Sie da sind", (28, 28, 36), (226, 161, 59))

    today = datetime.now().weekday()
    hours = {str(d): {"open": "08:00", "close": "22:00"} for d in range(7)}
    hours[str(today)] = {"open": "08:00", "close": "22:00"}

    config = {
        "display_duration": 8,
        "transition": "fade",
        "shuffle": False,
        "show_clock": True,
        "show_filename": False,
        "ken_burns": False,
        "layout": "fullscreen",
        "background_color": "#0b1020",
        "secondary_background_color": "#0b1020",
        "admin_password_hash": existing_hash or generate_password_hash(PASSWORD),
        "force_password_change": False,
        "playlist": ["speisekarte.png", "text_menue", "aktion.png", "willkommen.png"],
        "text_slides": {
            "text_menue": {
                "text": "Mittagsmenü: Tomatensuppe, Käsespätzle, Apfelstrudel",
                "bg_color": "#7c2d12",
                "text_color": "#ffffff",
                "icon": "🍽️",
                "created_at": datetime.now().isoformat(),
            }
        },
        "opening_hours": {
            "enabled": True,
            "display_mode": "banner",
            "hours": hours,
            "bg_color": "#0f766e",
            "text_color": "#ffffff",
            "closed_text": "Heute geschlossen",
            "open_prefix": "Geöffnet bis",
        },
        "countdown_widget": {
            "enabled": True,
            "target_datetime": (datetime.now() + timedelta(days=12)).strftime("%Y-%m-%dT18:00"),
            "label": "Sommerfest",
            "bg_color": "#7c3aed",
            "text_color": "#ffffff",
        },
        "qr_widget": {
            "enabled": True,
            "url": "https://example.com/speisekarte",
            "label": "Speisekarte digital",
            "bg_color": "#111827",
            "text_color": "#ffffff",
        },
        "rss_ticker": {
            "enabled": True,
            "feed_url": "",
            "custom_text": "Aktion: Kaffee & Kuchen 4,90 € · Live-Musik am Freitag ab 19 Uhr",
            "bg_color": "#111827",
            "text_color": "#ffffff",
            "speed": 45,
        },
        "screens": {
            "scr_speisekarte": {
                "name": "Speisekarte",
                "playlist": ["speisekarte.png", "getraenke.png", "aktion.png"],
                "layout": "split_2up",
                "item_zone": {"speisekarte.png": "main", "getraenke.png": "secondary"},
                "display_duration": 10,
                "transition": "fade",
                "shuffle": False,
                "show_clock": True,
                "show_filename": False,
                "ken_burns": False,
                "background_color": "#0b1020",
                "secondary_background_color": "#0b1020",
                "created_at": datetime.now().isoformat(),
            },
            "scr_empfang": {
                "name": "Empfang",
                "playlist": ["willkommen.png", "text_menue"],
                "layout": "fullscreen",
                "created_at": datetime.now().isoformat(),
            },
        },
    }
    (DATA_DIR / "config.json").write_text(json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Demo-Daten geschrieben: {DATA_DIR} (Passwort: {PASSWORD})")


if __name__ == "__main__":
    main()
