"""Medien-Bibliothek: Datei-Uploads, Namensbereinigung, Bildkomprimierung."""
from __future__ import annotations

import sys
import threading
from datetime import datetime
from pathlib import Path

from config_store import MEDIA_DIR, build_hours_widget_item, load_config
from widgets import (
    build_countdown_widget_item, build_qr_widget_item,
    build_transit_widget_item, build_weather_widget_item,
)

try:
    from PIL import Image
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".mp4", ".webm", ".mov"}
VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov"}
IMAGE_EXTENSIONS = ALLOWED_EXTENSIONS - VIDEO_EXTENSIONS
# .gif bewusst ausgenommen (Animation würde beim Neuspeichern verloren gehen)
IMAGE_COMPRESS_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
MAX_IMAGE_DIMENSION = 2560  # px, längste Seite

filename_lock = threading.Lock()


def allowed_file(filename: str) -> bool:
    return Path(filename).suffix.lower() in ALLOWED_EXTENSIONS


def safe_filename(filename: str) -> str:
    """Bereinigt einen Upload-Namen und reserviert ihn sofort (TOCTOU-sicher),
    damit zwei gleichzeitige Uploads mit identischem Namen sich nicht
    gegenseitig überschreiben."""
    from werkzeug.utils import secure_filename

    safe = secure_filename(filename)
    if not safe:
        safe = "unnamed" + Path(filename).suffix.lower()
    stem, ext = Path(safe).stem, Path(safe).suffix
    stem = stem[:100]
    with filename_lock:
        fp = MEDIA_DIR / f"{stem}{ext}"
        counter = 1
        while fp.exists():
            safe = f"{stem}_{counter}{ext}"
            fp = MEDIA_DIR / safe
            counter += 1
        fp.touch()  # Namen sofort reservieren
    return safe


def maybe_compress_image(filepath: Path) -> None:
    """Verkleinert zu große Bilder beim Upload automatisch (max. 2560px lange
    Seite). GIFs bleiben unangetastet. Schlägt die Kompression fehl, bleibt das
    Original liegen – der Upload darf dadurch nie scheitern."""
    if not PIL_AVAILABLE or filepath.suffix.lower() not in IMAGE_COMPRESS_EXTENSIONS:
        return
    try:
        with Image.open(filepath) as img:
            width, height = img.size
            if max(width, height) <= MAX_IMAGE_DIMENSION:
                return
            scale = MAX_IMAGE_DIMENSION / max(width, height)
            resized = img.resize((round(width * scale), round(height * scale)), Image.LANCZOS)
            save_kwargs = {}
            if filepath.suffix.lower() in (".jpg", ".jpeg"):
                if resized.mode in ("RGBA", "P"):
                    resized = resized.convert("RGB")
                save_kwargs = {"quality": 85, "optimize": True}
            resized.save(filepath, **save_kwargs)
    except Exception as e:
        print(f"⚠️  Bildkomprimierung übersprungen für {filepath.name}: {e}", file=sys.stderr)


def get_media_files() -> list[dict]:
    """Alle Bibliotheks-Einträge: Dateien + Text-Slides + aktive Widgets, in
    Playlist-Reihenfolge, danach alphabetisch."""
    config = load_config()
    playlist = config.get("playlist", []) if isinstance(config.get("playlist"), list) else []
    files: list[dict] = []
    try:
        entries = sorted(MEDIA_DIR.iterdir())
    except OSError:
        entries = []
    for path in entries:
        if path.suffix.lower() in ALLOWED_EXTENSIONS and path.is_file():
            stat = path.stat()
            files.append({
                "filename": path.name,
                "type": "video" if path.suffix.lower() in VIDEO_EXTENSIONS else "image",
                "size": stat.st_size,
                "mtime": datetime.fromtimestamp(stat.st_mtime).isoformat(),
            })
    for slide_id, slide in (config.get("text_slides") or {}).items():
        if not isinstance(slide, dict):
            continue
        files.append({
            "filename": slide_id,
            "type": "text",
            "text": slide.get("text", ""),
            "bg_color": slide.get("bg_color", "#111827"),
            "text_color": slide.get("text_color", "#ffffff"),
            "icon": slide.get("icon", ""),
            "mtime": slide.get("created_at", ""),
        })
    opening = config.get("opening_hours", {})
    if isinstance(opening, dict) and opening.get("enabled") and opening.get("display_mode", "banner") == "slide":
        files.append(build_hours_widget_item(config))
    for builder in (build_weather_widget_item, build_countdown_widget_item,
                    build_transit_widget_item, build_qr_widget_item):
        item = builder(config)
        if item:
            files.append(item)
    by_name = {item["filename"]: item for item in files}
    ordered: list[dict] = []
    for name in playlist:
        if name in by_name:
            ordered.append(by_name.pop(name))
    ordered.extend(sorted(by_name.values(), key=lambda item: item["filename"]))
    return ordered
