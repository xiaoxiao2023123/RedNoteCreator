"""Small per-thread SQLite connection owner; all data stays in the chosen directory."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser().resolve()
        self._connections: dict[int, sqlite3.Connection] = {}
        self._lock = threading.RLock()

    @property
    def conn(self) -> sqlite3.Connection:
        identity = threading.get_ident()
        with self._lock:
            if identity not in self._connections:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                connection = sqlite3.connect(self.path, timeout=20, check_same_thread=False)
                connection.row_factory = sqlite3.Row
                connection.execute("PRAGMA journal_mode=WAL")
                connection.execute("PRAGMA foreign_keys=ON")
                self._connections[identity] = connection
            return self._connections[identity]

    def initialize(self) -> None:
        self.conn.execute("PRAGMA user_version=1")

    def close(self) -> None:
        with self._lock:
            for connection in self._connections.values():
                connection.close()
            self._connections.clear()
