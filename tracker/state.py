"""Persistent record of announcements already written to the sheet."""

from __future__ import annotations

import json
import logging
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger(__name__)


class SeenStore:
    """A capped, insertion-ordered set of announcement keys backed by a JSON file.

    De-duplication is belt-and-braces: this file is the fast path, and the
    tracker also reconciles against the keys already in the sheet at startup so
    a lost state file (a fresh CI runner, say) cannot produce duplicate rows.
    """

    def __init__(self, path: str | Path, max_keys: int = 20000) -> None:
        self.path = Path(path)
        self.max_keys = max_keys
        self._keys: dict[str, None] = {}
        self.last_run: str | None = None
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("Could not read state file %s (%s); starting empty", self.path, exc)
            return
        keys = raw.get("seen_keys", []) if isinstance(raw, dict) else raw
        if isinstance(keys, list):
            self._keys = {str(k): None for k in keys}
        if isinstance(raw, dict):
            self.last_run = raw.get("last_run")

    def __contains__(self, key: str) -> bool:
        return key in self._keys

    def __len__(self) -> int:
        return len(self._keys)

    def add(self, key: str) -> None:
        self._keys.pop(key, None)
        self._keys[key] = None

    def add_many(self, keys) -> int:
        before = len(self._keys)
        for key in keys:
            self.add(key)
        return len(self._keys) - before

    def filter_new(self, announcements):
        """Return only the announcements whose keys have not been seen."""
        fresh, batch_keys = [], set()
        for announcement in announcements:
            key = announcement.key
            if key in self._keys or key in batch_keys:
                continue
            batch_keys.add(key)
            fresh.append(announcement)
        return fresh

    def save(self) -> None:
        """Write atomically so an interrupted run can't corrupt the file."""
        if len(self._keys) > self.max_keys:
            excess = len(self._keys) - self.max_keys
            for key in list(self._keys)[:excess]:
                del self._keys[key]

        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "last_run": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "seen_keys": list(self._keys),
        }
        fd, tmp_path = tempfile.mkstemp(dir=str(self.path.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle)
            os.replace(tmp_path, self.path)
        except Exception:
            Path(tmp_path).unlink(missing_ok=True)
            raise
        self.last_run = payload["last_run"]
