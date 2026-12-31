"""Session-Login, Brute-Force-Schutz und Auth-Dekoratoren."""
from __future__ import annotations

import threading
import time
from functools import wraps

from flask import jsonify, redirect, request, session, url_for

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


def remaining_attempts(ip: str) -> int:
    """Wie viele Fehlversuche sind im aktuellen Zeitfenster noch erlaubt?"""
    cutoff = time.time() - LOGIN_LOCKOUT_SECONDS
    with _login_attempts_lock:
        recent = [t for t in _login_attempts.get(ip, []) if t > cutoff]
    return max(0, LOGIN_MAX_ATTEMPTS - len(recent))


def safe_next_url(next_url: str | None, fallback: str) -> str:
    """Open-Redirect-Schutz: nur relative Pfade innerhalb der App erlauben.
    Absolute URLs, protokollrelative // und Backslash-Varianten (/\evil.com)
    würden sonst nach dem Login nach außen führen."""
    if not next_url or not next_url.startswith("/"):
        return fallback
    if next_url.startswith(("//", "/\\", "/%")):
        return fallback
    return next_url


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("admin_logged_in"):
            return redirect(url_for("web.login", next=request.path))
        return f(*args, **kwargs)
    return decorated


def api_login_required(f):
    """Für Fetch/AJAX-Endpunkte: klares 401-JSON statt Redirect auf Login-HTML."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("admin_logged_in"):
            return jsonify({"status": "error", "message": "Nicht angemeldet – bitte neu einloggen"}), 401
        return f(*args, **kwargs)
    return decorated
