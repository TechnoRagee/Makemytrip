"""
Cache clears that Redis has not confirmed yet, kept on disk so that a Redis outage or an application
restart cannot lose them.

Each clear is one small file, written before Redis is contacted and deleted only after Redis has done
it. Separate files need no locking between processes, and a clear that is recorded while an earlier one
is being carried out is never removed with it.
"""

import json
import os
import uuid
from pathlib import Path
from typing import Dict, List

from flight_aggregator.cache.sections import CACHE_SECTIONS
from flight_aggregator.core.config import settings
from flight_aggregator.core.logging import logger

DEFAULT_DIR = Path(__file__).resolve().parents[4] / "logs" / "pending_cache_clears"

# A long outage with many edits: replace the single clears by one that clears every section
MAX_FILES = 200


def everything() -> List[str]:
    return [pattern for patterns in CACHE_SECTIONS.values() for pattern in patterns]


class PendingClears:
    def __init__(self) -> None:
        self._unsaved: Dict[str, List[str]] = {}  # only if the folder cannot be written

    @property
    def folder(self) -> Path:
        return Path(settings.CACHE_PENDING_DIR) if settings.CACHE_PENDING_DIR else DEFAULT_DIR

    def _files(self) -> List[str]:
        try:
            with os.scandir(self.folder) as entries:
                return [e.name for e in entries if e.name.endswith(".json")]
        except OSError:
            return []

    def any(self) -> bool:
        """Cheap enough for every cache read (one directory listing)."""
        return bool(self._unsaved) or bool(self._files())

    def add(self, patterns: List[str]) -> str:
        """Record a clear and return its token for done()."""
        older = self._files()
        if len(older) >= MAX_FILES:
            patterns = everything() + [p for p in patterns if p not in everything()]
        token = f"{uuid.uuid4().hex}.json"
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            temporary = self.folder / f"{token}.tmp"
            with open(temporary, "w", encoding="utf-8") as f:
                json.dump(patterns, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temporary, self.folder / token)
        except OSError as exc:
            logger.error(f"Cannot save a pending cache clear in {self.folder}; a restart would lose it: {exc}")
            self._unsaved[token] = patterns
            return token
        if len(older) >= MAX_FILES:
            self.done(older)  # covered by the file just written
        return token

    def read(self) -> Dict[str, List[str]]:
        """Token -> patterns. A damaged file counts as "clear everything"."""
        found = dict(self._unsaved)
        for name in self._files():
            try:
                patterns = json.loads((self.folder / name).read_text(encoding="utf-8"))
                if not isinstance(patterns, list) or not all(isinstance(p, str) for p in patterns):
                    raise ValueError("not a list of patterns")
                found[name] = patterns
            except FileNotFoundError:
                continue  # another process has just carried it out
            except (OSError, ValueError) as exc:
                logger.warning(f"Unreadable pending cache clear {name}, clearing every section: {exc}")
                found[name] = everything()
        return found

    def done(self, tokens: List[str]) -> None:
        for token in tokens:
            if self._unsaved.pop(token, None) is None:
                try:
                    (self.folder / token).unlink(missing_ok=True)
                except OSError as exc:
                    logger.warning(f"Cannot remove finished cache clear {token}; it will be repeated: {exc}")


pending_clears = PendingClears()
