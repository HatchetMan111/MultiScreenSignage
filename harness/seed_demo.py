#!/usr/bin/env python3
"""Legt wenige, gestaltete Platzhalter-Motive + Demo-Konfiguration an
(für UI-Tests/Vorschaubilder — kein Ersatz für echtes Content-Design).

Eigene Motive für den produktiven Einsatz besser mit KI-Tools (z. B.
ChatGPT/DALL·E, Adobe Firefly, Midjourney, Ideogram) oder Canva gestalten,
im Zielformat exportieren und im Admin hochladen.

Aufruf:
    SIGNAGE_DATA_DIR=/tmp/signage-demo python3 harness/seed_demo.py
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "signage-app"))

DATA_DIR = Path(os.environ.get("SIGNAGE_DATA_DIR", "/tmp/signage-demo")).resolve()
MEDIA_DIR = DATA_DIR / "media"
PASSWORD = os.environ.get("DEMO_PASSWORD", "DemoPasswort1234")

_FONT_DIRS = (
    "/usr/share/fonts/truetype/lato/",
    "/usr/share/fonts/truetype/dejavu/",
    "/usr/share/fonts/dejavu/",
)


def _font(size: int, weight: str = "bold"):
    files = {
        "black": ("Lato-Black.ttf", "DejaVuSans-Bold.ttf"),
        "bold": ("Lato-Bold.ttf", "DejaVuSans-Bold.ttf"),
        "regular": ("Lato-Regular.ttf", "DejaVuSans.ttf"),
    }[weight]
    for directory in _FONT_DIRS:
        for name in files:
            try:
                return ImageFont.truetype(directory + name, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _gradient(width: int, height: int, top: tuple, bottom: tuple) -> Image.Image:
    img = Image.new("RGB", (width, height), top)
    draw = ImageDraw.Draw(img)
    for y in range(height):
        t = y / max(1, height - 1)
        color = tuple(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        draw.line([(0, y), (width, y)], fill=color)
    return img


def _with_overlay(base: Image.Image, draw_fn) -> Image.Image:
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(layer))
    return Image.alpha_composite(base.convert("RGBA"), layer).convert("RGB")


def _spaced(draw: ImageDraw.ImageDraw, xy: tuple, text: str, font, fill, tracking: int = 10) -> None:
    x, y = xy
    for char in text:
        draw.text((x, y), char, font=font, fill=fill)
        x += draw.textlength(char, font=font) + tracking


def make_tageskarte() -> None:
    """Dunkles, elegantes Tageskarten-Motiv (1920×1080)."""
    img = _gradient(1920, 1080, (9, 16, 30), (27, 43, 70))

    def art(d):
        d.ellipse((1120, 90, 1880, 850), fill=(226, 161, 59, 22))
        d.ellipse((1180, 150, 1820, 790), outline=(226, 161, 59, 110), width=4)
        d.ellipse((1310, 230, 1790, 710), fill=(244, 236, 220, 255), outline=(226, 161, 59, 255), width=6)
        d.ellipse((1350, 270, 1750, 670), outline=(190, 150, 96, 150), width=4)
        d.ellipse((1455, 375, 1645, 565), fill=(230, 202, 156, 255))
        for cx, cy, r, alpha in ((1230, 250, 14, 180), (1190, 760, 9, 140), (1850, 800, 18, 90), (1410, 860, 7, 120)):
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(226, 161, 59, alpha))

    img = _with_overlay(img, art)
    d = ImageDraw.Draw(img)
    _spaced(d, (130, 292), "HEUTE IM HAUS", _font(40, "bold"), (226, 161, 59), 5)
    d.text((122, 350), "Tageskarte", font=_font(156, "black"), fill=(250, 248, 244))
    d.line((132, 560, 620, 560), fill=(226, 161, 59), width=6)
    d.text((130, 606), "Suppe · Hauptgang · Dessert", font=_font(54, "regular"), fill=(202, 211, 226))
    d.rounded_rectangle((130, 742, 640, 846), radius=52, outline=(226, 161, 59), width=4)
    d.text((385, 794), "Tagesmenü · 14,90 €", font=_font(44, "bold"), fill=(250, 248, 244), anchor="mm")
    d.text((130, 988), "Demo-Motiv · MultiScreenSignage", font=_font(30, "regular"), fill=(128, 142, 162))
    img.save(MEDIA_DIR / "tageskarte.png", optimize=True)


def make_getraenke() -> None:
    """Warmes Getränkekarten-Motiv (1920×1080)."""
    img = _gradient(1920, 1080, (248, 240, 227), (232, 207, 176))

    def art(d):
        d.ellipse((1130, 80, 1890, 840), fill=(122, 74, 44, 20))
        d.ellipse((1190, 140, 1830, 780), outline=(122, 74, 44, 70), width=4)
        d.ellipse((1270, 690, 1830, 840), fill=(72, 42, 24, 255))
        d.ellipse((1310, 710, 1790, 800), fill=(248, 240, 227, 255))
        d.rounded_rectangle((1360, 470, 1710, 725), radius=70, fill=(94, 56, 34, 255))
        d.ellipse((1360, 420, 1710, 540), fill=(94, 56, 34, 255))
        d.ellipse((1380, 440, 1690, 520), fill=(55, 32, 18, 255))
        d.arc((1665, 505, 1815, 655), start=-80, end=80, fill=(94, 56, 34, 255), width=30)
        for x in (1450, 1525, 1600):
            d.arc((x, 300, x + 64, 430), start=250, end=70, fill=(170, 95, 55, 170), width=9)
        for cx, cy, r, alpha in ((1220, 230, 12, 110), (1870, 820, 16, 70), (1410, 860, 7, 90)):
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(122, 74, 44, alpha))

    img = _with_overlay(img, art)
    d = ImageDraw.Draw(img)
    _spaced(d, (130, 292), "FRISCH GEBRÜHT", _font(40, "bold"), (170, 95, 55), 5)
    d.text((122, 350), "Getränkekarte", font=_font(132, "black"), fill=(42, 28, 20))
    d.line((132, 560, 620, 560), fill=(170, 95, 55), width=6)
    d.text((130, 606), "Kaffee · Tee · Limonade", font=_font(54, "regular"), fill=(92, 66, 48))
    d.rounded_rectangle((130, 742, 520, 846), radius=52, fill=(94, 56, 34))
    d.text((325, 794), "Hausgemacht", font=_font(44, "bold"), fill=(248, 240, 227), anchor="mm")
    d.text((130, 988), "Demo-Motiv · MultiScreenSignage", font=_font(30, "regular"), fill=(128, 100, 78))
    img.save(MEDIA_DIR / "getraenke.png", optimize=True)


def main() -> None:
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    existing_hash = None
    config_file = DATA_DIR / "config.json"
    if config_file.exists():
        try:
            existing_hash = json.loads(config_file.read_text(encoding="utf-8")).get("admin_password_hash")
        except Exception:
            existing_hash = None

    # Bewusst nur zwei gestaltete Bild-Motive + ein Text-Slide:
    # Demo zeigt das System, ersetzt aber kein echtes Content-Design.
    make_tageskarte()
    make_getraenke()

    hours = {str(d): {"open": "08:00", "close": "22:00"} for d in range(7)}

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
        "playlist": ["tageskarte.png", "text_mittag", "getraenke.png"],
        "text_slides": {
            "text_mittag": {
                "text": "Mittagsmenü: Tomatensuppe · Käsespätzle · Apfelstrudel",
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
        "qr_widget": {
            "enabled": True,
            "url": "https://example.com/speisekarte",
            "label": "Speisekarte digital",
            "bg_color": "#111827",
            "text_color": "#ffffff",
        },
        "screens": {
            "scr_speisekarte": {
                "name": "Speisekarte",
                "playlist": ["tageskarte.png", "getraenke.png"],
                "layout": "split_2up",
                "item_zone": {"tageskarte.png": "main", "getraenke.png": "secondary"},
                "display_duration": 10,
                "transition": "fade",
                "shuffle": False,
                "show_clock": True,
                "show_filename": False,
                "ken_burns": False,
                "background_color": "#0b1020",
                "secondary_background_color": "#0b1020",
                "created_at": datetime.now().isoformat(),
            }
        },
    }
    (DATA_DIR / "config.json").write_text(json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Demo-Daten geschrieben: {DATA_DIR} (Passwort: {PASSWORD})")


if __name__ == "__main__":
    main()
