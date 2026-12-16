"""
Cache clears that must happen, kept on disk so that neither a Redis outage nor a crash can lose them.

A database edit and the clearing of its cached pages happen in two systems. The order that makes a crash
harmless at every point is a write-ahead intent:

  1. begin()    "these patterns are being changed" is on disk      <token>.open
  2.            the database transaction runs and commits
  3. finish()   the intent becomes a clear that must be done       <token>.json
  4.            Redis is cleared
  5. done()     the file is removed

While an intent is open, cached pages it covers are not used: they may already be out of date. The writing
process keeps the file fresh. If that process dies, the file is no longer refreshed, and after
LEASE_SECONDS anyone who looks turns it into a clear. A crash before the commit only costs an
unnecessary clear.

Every entry is its own file: no locking between processes is needed, and an entry that is recorded
while an earlier one is carried out is never removed with it.
"""

import fnmatch
import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Dict, List, Tuple

from flight_aggregator.cache.sections import CACHE_SECTIONS
from flight_aggregator.core.config import settings
from flight_aggregator.core.logging import logger

DEFAULT_DIR = Path(__file__).resolve().parents[4] / "logs" / "pending_cache_clears"

# A long outage with many edits: replace the single clears by one that clears every section
MAX_FILES = 200

# An open intent counts as abandoned when its process has not refreshed it for this long
LEASE_SECONDS = 30.0
REFRESH_SECONDS = 5.0


def everything() -> List[str]:
    return [pattern for patterns in CACHE_SECTIONS.values() for pattern in patterns]


class PendingClears:
    def __init__(self) -> None:
        self._unsaved: Dict[str, List[str]] = {}  # only if the folder cannot be written
        self._unsaved_open: Dict[str, List[str]] = {}
        self._refreshers: Dict[str, threading.Event] = {}

    @property
    def folder(self) -> Path:
        return Path(settings.CACHE_PENDING_DIR) if settings.CACHE_PENDING_DIR else DEFAULT_DIR

    def _list(self) -> Tuple[List[str], List[str]]:
        """Names of the clears to do and of the open intents. Abandoned intents become clears here."""
        due, still_open = [], []
        try:
            with os.scandir(self.folder) as entries:
                for e in entries:
                    if e.name.endswith(".json"):
                        due.append(e.name)
                    elif e.name.endswith(".open"):
                        try:
                            # os.stat, not e.stat(): Windows caches directory entries' times
                            abandoned = time.time() - os.stat(e.path).st_mtime > LEASE_SECONDS
                        except OSError:
                            continue  # just finished
                        if abandoned:
                            due.append(self._promote(e.name))
                        else:
                            still_open.append(e.name)
        except OSError:
            pass
        return due, still_open

    def _files(self) -> List[str]:
        return self._list()[0]

    def _promote(self, open_name: str) -> str:
        name = open_name[: -len(".open")] + ".json"
        try:
            os.replace(self.folder / open_name, self.folder / name)
        except FileNotFoundError:
            pass  # another process was faster
        return name

    def any(self) -> bool:
        """Cheap enough for every cache read (one directory listing)."""
        return bool(self._unsaved) or bool(self._files())

    def being_changed(self, key: str) -> bool:
        """Whether a running edit covers this cache key, so that its cached value must not be used."""
        patterns = [p for group in self._unsaved_open.values() for p in group]
        for name in self._list()[1]:
            patterns += self._load(name) or []
        return any(fnmatch.fnmatchcase(key, p) for p in patterns)

    def begin(self, patterns: List[str]) -> str:
        """Record an edit before it starts. Pass the token to finish() afterwards, also if it failed."""
        token = uuid.uuid4().hex
        if not self._write(f"{token}.open", patterns):
            self._unsaved_open[token] = patterns
            return token
        stop = self._refreshers[token] = threading.Event()

        def refresh() -> None:
            while not stop.wait(REFRESH_SECONDS):
                try:
                    os.utime(self.folder / f"{token}.open")
                except OSError:
                    return

        threading.Thread(target=refresh, name="cache-clear-intent", daemon=True).start()
        return token

    def finish(self, token: str, patterns: List[str]) -> str:
        """The edit is over: from now on this is a clear to do. Returns the token for done()."""
        stop = self._refreshers.pop(token, None)
        if stop:
            stop.set()
        if self._unsaved_open.pop(token, None) is None:
            try:
                os.replace(self.folder / f"{token}.open", self.folder / f"{token}.json")
                return f"{token}.json"
            except OSError:
                pass  # taken for abandoned (e.g. the computer slept): record it anew
        return self.add(patterns)

    def add(self, patterns: List[str]) -> str:
        """Record a clear and return its token for done()."""
        older = self._files()
        if len(older) >= MAX_FILES:
            patterns = everything() + [p for p in patterns if p not in everything()]
        token = f"{uuid.uuid4().hex}.json"
        if not self._write(token, patterns):
            self._unsaved[token] = patterns
            return token
        if len(older) >= MAX_FILES:
            self.done(older)  # covered by the file just written
        return token

    def _write(self, name: str, patterns: List[str]) -> bool:
        """Completely on disk when this returns True, also after a power failure."""
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            temporary = self.folder / f"{name}.tmp"
            with open(temporary, "w", encoding="utf-8") as f:
                json.dump(patterns, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temporary, self.folder / name)
            if os.name == "posix":  # the new name is part of the folder
                fd = os.open(self.folder, os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            return True
        except OSError as exc:
            logger.error(f"Cannot save a pending cache clear in {self.folder}; a crash would lose it: {exc}")
            return False

    def _load(self, name: str):
        """Patterns of one file, or None if it has just been carried out. Damaged: everything."""
        try:
            patterns = json.loads((self.folder / name).read_text(encoding="utf-8"))
            if not isinstance(patterns, list) or not all(isinstance(p, str) for p in patterns):
                raise ValueError("not a list of patterns")
            return patterns
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            logger.warning(f"Unreadable pending cache clear {name}, clearing every section: {exc}")
            return everything()

    def read(self) -> Dict[str, List[str]]:
        """Token -> patterns. A damaged file counts as "clear everything"."""
        found = dict(self._unsaved)
        for name in self._files():
            patterns = self._load(name)
            if patterns is not None:
                found[name] = patterns
        return found

    def done(self, tokens: List[str]) -> None:
        for token in tokens:
            if self._unsaved.pop(token, None) is None:
                try:
                    (self.folder / token).unlink(missing_ok=True)
                except OSError as exc:
                    logger.warning(f"Cannot remove finished cache clear {token}; it will be repeated: {exc}")


pending_clears = PendingClears()
