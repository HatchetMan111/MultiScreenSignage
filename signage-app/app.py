#!/usr/bin/env python3
"""MultiScreenSignage – Flask-Einstieg.

Schlanker Digital-Signage-Server: Medien, Playlists, Layouts, Screens,
Zeitpläne, Widgets und Notfall-Override für Proxmox-LXC oder jeden
Linux-Host. Start hinter Waitress: `waitress-serve app:app`.
"""
from __future__ import annotations

import os
import secrets
import sys
from datetime import timedelta

from flask import Flask, jsonify, render_template, request
from werkzeug.security import generate_password_hash

import config_store
from config_store import DATA_DIR, MEDIA_DIR, MAX_UPLOAD_BYTES
from api import api
from web import web

HOST = os.environ.get("SIGNAGE_HOST", "0.0.0.0")
PORT = int(os.environ.get("SIGNAGE_PORT", "8080"))


def _bootstrap_admin_password() -> None:
    """Setzt beim ersten Start ein Admin-Passwort aus SIGNAGE_ADMIN_PASSWORD
    (falls noch kein Hash in config.json steht). Der Installer schreibt den
    Hash direkt – dieser Weg ist für manuellen Start/Docker gedacht."""
    env_password = os.environ.get("SIGNAGE_ADMIN_PASSWORD", "").strip()
    config = config_store.load_config()
    if env_password and not config.get("admin_password_hash"):
        with config_store.config_transaction() as cfg:
            if not cfg.get("admin_password_hash"):
                cfg["admin_password_hash"] = generate_password_hash(env_password)
                cfg["force_password_change"] = False
                print("✓ Admin-Passwort aus SIGNAGE_ADMIN_PASSWORD gesetzt.", file=sys.stderr)


def create_app() -> Flask:
    config_store.setup_data_dirs()
    _bootstrap_admin_password()
    application = Flask(__name__)
    application.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES
    application.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    application.config["SESSION_COOKIE_HTTPONLY"] = True
    application.config["SESSION_COOKIE_SECURE"] = os.environ.get("SIGNAGE_SECURE_COOKIES", "0") == "1"
    application.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=7)
    application.secret_key = os.environ.get("SIGNAGE_SECRET") or secrets.token_hex(32)
    if not os.environ.get("SIGNAGE_SECRET"):
        print("⚠️  SIGNAGE_SECRET nicht gesetzt – Sessions werden bei jedem Neustart ungültig. "
              "Für stabile Logins die Umgebungsvariable SIGNAGE_SECRET setzen.", file=sys.stderr)

    @application.after_request
    def set_security_headers(response):
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.path.startswith(("/admin", "/api/")):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @application.context_processor
    def inject_globals():
        return {"app_version": "2.0"}

    application.register_blueprint(web)
    application.register_blueprint(api)

    @application.errorhandler(404)
    def _not_found(_error):
        if request.path.startswith("/api/"):
            return jsonify({"status": "error", "message": "Nicht gefunden"}), 404
        return render_template(
            "error.html", title="Seite nicht gefunden",
            message="Diese Adresse gibt es nicht. Vielleicht ist der Link veraltet.",
        ), 404

    @application.errorhandler(413)
    def _too_large(_error):
        max_mb = MAX_UPLOAD_BYTES // (1024 * 1024)
        return jsonify({"status": "error", "message": f"Datei zu groß (max. {max_mb} MB)"}), 413

    @application.errorhandler(500)
    def _server_error(error):
        application.logger.exception("Unerwarteter Fehler: %s", error)
        if request.path.startswith("/api/"):
            return jsonify({"status": "error", "message": "Interner Serverfehler – bitte Log prüfen"}), 500
        return render_template(
            "error.html", title="Etwas ist schiefgelaufen",
            message="Der Server konnte die Anfrage nicht verarbeiten. Bitte kurz warten und erneut versuchen.",
        ), 500

    return application


app = create_app()


if __name__ == "__main__":
    print("=" * 56, file=sys.stderr)
    print("  🖼️  MultiScreenSignage", file=sys.stderr)
    print(f"  Admin:  http://{HOST if HOST != '0.0.0.0' else 'localhost'}:{PORT}/admin", file=sys.stderr)
    print(f"  Player: http://{HOST if HOST != '0.0.0.0' else 'localhost'}:{PORT}/player", file=sys.stderr)
    print(f"  Daten:  {DATA_DIR}", file=sys.stderr)
    print("=" * 56, file=sys.stderr)
    app.run(host=HOST, port=PORT, debug=False)
