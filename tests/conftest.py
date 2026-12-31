"""Gemeinsame Pytest-Fixtures: isolierte Datenpfade + Test-Client."""
from __future__ import annotations

import copy
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

APP_DIR = Path(__file__).resolve().parents[1] / "signage-app"
sys.path.insert(0, str(APP_DIR))

_TMP = Path(tempfile.mkdtemp(prefix="signage-test-data-"))
os.environ["SIGNAGE_DATA_DIR"] = str(_TMP)
os.environ["SIGNAGE_SECRET"] = "test-secret"
os.environ["SIGNAGE_ADMIN_PASSWORD"] = "TestPassword1234"

import config_store  # noqa: E402
from app import app as flask_app  # noqa: E402
from werkzeug.security import generate_password_hash  # noqa: E402

TEST_PASSWORD = "TestPassword1234"


def _reset_data() -> None:
    # Alles unter DATA_DIR löschen und frisch anlegen, inkl. Medienordner.
    import auth
    import state
    auth._login_attempts.clear()
    state._last_seen.clear()
    for child in _TMP.iterdir():
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()
    config_store.setup_data_dirs()
    config = copy.deepcopy(config_store.DEFAULT_CONFIG)
    config["admin_password_hash"] = generate_password_hash(TEST_PASSWORD)
    config_store.save_config(config)


@pytest.fixture()
def client():
    _reset_data()
    flask_app.config["TESTING"] = True
    with flask_app.test_client() as test_client:
        yield test_client


@pytest.fixture()
def auth_client(client):
    response = client.post("/admin/login", data={"password": TEST_PASSWORD})
    assert response.status_code == 302
    return client


@pytest.fixture()
def data_dir():
    return _TMP


@pytest.fixture()
def media_dir(data_dir):
    return data_dir / "media"
