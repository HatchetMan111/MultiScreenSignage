"""Leichter In-Memory-Status: wann hat welcher Player zuletzt gepollt?

Bewusst NICHT in config.json (würde bei jedem Player-Poll unnötigen
Disk-I/O + Lock-Contention auslösen). Nach einem Dienst-Neustart gilt ein
Screen wieder als "noch nie online" – für diesen Zweck ausreichend.
"""
from __future__ import annotations

import threading
from datetime import datetime

_lock = threading.Lock()
_last_seen: dict[str, datetime] = {}


def touch(key: str) -> None:
    with _lock:
        _last_seen[key] = datetime.now()


def snapshot() -> dict[str, datetime]:
    with _lock:
        return dict(_last_seen)


def remove(key: str) -> None:
    with _lock:
        _last_seen.pop(key, None)
