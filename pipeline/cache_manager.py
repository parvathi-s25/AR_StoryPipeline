"""
cache_manager.py

Manages the processed-character asset cache.

Responsibilities
----------------
- Compute a deterministic SHA-256 cache key from a CharacterDefinition
  and an animation name.
- Check whether a ProcessedCharacter for that key already exists on disk.
- Load and reconstruct a ProcessedCharacter from the cache index.
- Save a completed ProcessedCharacter into the index.
- Invalidate (remove) individual cache entries.

Index file
----------
All entries are persisted in ``cache/cache_index.json``.  Each key is a
SHA-256 hex digest; each value is a :class:`CacheRecord`.  Model paths are
stored relative to the project root so the index stays valid when the
repository is relocated.

Thread safety
-------------
A module-level ``threading.Lock`` serialises every read and write of the
in-memory index so the class is safe to use from multiple threads within a
single process.  Cross-process safety relies on the atomic ``os.replace``
swap used during flush.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config.paths import CACHE_DIR, ROOT_DIR
from pipeline.models import CharacterDefinition, ProcessedCharacter

logger = logging.getLogger(__name__)

_INDEX_FILENAME: str = "cache_index.json"


# ---------------------------------------------------------------------------
# Internal record — serialisation contract for one row in the index file
# ---------------------------------------------------------------------------


@dataclass
class CacheRecord:
    """
    One entry in ``cache_index.json``.

    All fields are plain strings so the record round-trips through
    ``json.dump`` / ``json.load`` without a custom encoder.

    Attributes:
        character_id: The character's ``id`` field from its definition.
        animation:    The animation clip name (e.g. ``"walk"``).
        model_path:   Path to the animated ``.glb`` file, relative to the
                      project root.  Absolute paths are stored as-is with a
                      warning when the file lives outside the project.
        status:       ``"ready"`` for a completed, valid cache entry.
        cached_at:    ISO 8601 UTC timestamp of when the entry was written.
        cache_key:    The SHA-256 hex digest that indexes this record.
    """

    character_id: str
    animation: str
    model_path: str
    status: str
    cached_at: str
    cache_key: str


# ---------------------------------------------------------------------------
# CacheManager
# ---------------------------------------------------------------------------


class CacheManager:
    """
    Manages the processed-character asset cache.

    Parameters
    ----------
    cache_dir:
        Directory that contains cache sub-directories and the index file.
        Defaults to ``config.paths.CACHE_DIR``.  Overriding this is useful
        in tests to isolate the cache from production data.

    Usage
    -----
    Typical call-site pattern inside CharacterManager::

        cache = CacheManager()

        if cache.exists(character, animation):
            return cache.load(character, animation)

        processed = ... # run the full generate → rig → animate pipeline

        cache.save(character, animation, processed)
        return processed
    """

    def __init__(self, cache_dir: Path = CACHE_DIR) -> None:
        self._cache_dir = cache_dir
        self._index_path = cache_dir / _INDEX_FILENAME
        self._lock = threading.Lock()
        self._index: dict[str, CacheRecord] | None = None  # lazy-loaded

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def compute_hash(
        self,
        character: CharacterDefinition,
        animation: str,
    ) -> str:
        """
        Return a deterministic SHA-256 hex digest for *character* + *animation*.

        The hash is computed over the canonical JSON serialisation of the
        character's ``raw`` definition dict and the animation name.
        ``sort_keys=True`` ensures that Python's dict insertion-order never
        affects the digest.  Any change to the character definition or the
        animation name produces a different key and therefore a cache miss.

        Args:
            character: The fully loaded character definition.
            animation: The animation clip name (e.g. ``"walk"``).

        Returns:
            64-character lowercase hex string (SHA-256 digest).
        """
        payload: dict[str, Any] = {
            "character": character.raw,
            "animation": animation,
        }
        serialised: str = json.dumps(payload, sort_keys=True, ensure_ascii=True)
        digest: str = hashlib.sha256(serialised.encode("utf-8")).hexdigest()

        logger.debug(
            "compute_hash('%s', '%s') -> %s…",
            character.id,
            animation,
            digest[:12],
        )
        return digest

    def exists(self, character: CharacterDefinition, animation: str) -> bool:
        """
        Return ``True`` when a valid, file-backed cache entry exists.

        An entry is considered valid only when **all three** conditions hold:

        1. The SHA-256 key is present in the index.
        2. The recorded ``status`` is ``"ready"``.
        3. The model file still exists on disk at the recorded path.

        If the index has an entry but the file has been deleted, the stale
        entry is removed automatically (self-healing) and ``False`` is
        returned.

        This method never raises — any unexpected error is logged and
        ``False`` is returned so the caller falls back to re-processing.

        Args:
            character: The character definition to look up.
            animation: The animation clip name.

        Returns:
            ``True`` if the cache is warm and the file is present.
        """
        cache_key = self.compute_hash(character, animation)

        try:
            with self._lock:
                record = self._load_index().get(cache_key)

            if record is None:
                logger.debug("Cache miss (no record)  key=%s…", cache_key[:12])
                return False

            if record.status != "ready":
                logger.debug(
                    "Cache miss (status=%r)  key=%s…", record.status, cache_key[:12]
                )
                return False

            model_path: Path = self._resolve_path(record.model_path)
            if not model_path.exists():
                logger.warning(
                    "Cache record found but model file is missing: %s — "
                    "removing stale entry.",
                    model_path,
                )
                self.invalidate(character, animation)
                return False

            logger.debug(
                "Cache hit  key=%s…  path=%s", cache_key[:12], model_path
            )
            return True

        except Exception:
            logger.exception(
                "Unexpected error in CacheManager.exists() — treating as cache miss."
            )
            return False

    def load(
        self,
        character: CharacterDefinition,
        animation: str,
    ) -> ProcessedCharacter | None:
        """
        Reconstruct and return a cached :class:`ProcessedCharacter`.

        Performs the same validity checks as :meth:`exists` (index presence,
        status, file on disk) before constructing the result.

        The returned :class:`ProcessedCharacter` has an empty ``stages``
        list because stage-level timing is not persisted — only the final
        output path matters for cache consumers.

        Args:
            character: The character definition to look up.
            animation: The animation clip name.

        Returns:
            A :class:`ProcessedCharacter` with ``status="ready"`` and a
            valid ``model_path``, or ``None`` on a cache miss.
        """
        cache_key = self.compute_hash(character, animation)

        with self._lock:
            record = self._load_index().get(cache_key)

        if record is None:
            logger.debug("Cache load miss  key=%s…", cache_key[:12])
            return None

        if record.status != "ready":
            logger.debug(
                "Cache load skipped (status=%r)  key=%s…",
                record.status,
                cache_key[:12],
            )
            return None

        model_path: Path = self._resolve_path(record.model_path)
        if not model_path.exists():
            logger.warning(
                "Cache load: model file missing at %s — invalidating.", model_path
            )
            self.invalidate(character, animation)
            return None

        logger.info(
            "Cache load: '%s' [%s] <- %s",
            character.id,
            animation,
            model_path,
        )

        return ProcessedCharacter(
            character_id=record.character_id,
            animation=record.animation,
            status="ready",
            model_path=model_path,
            stages=[],
        )

    def save(
        self,
        character: CharacterDefinition,
        animation: str,
        processed: ProcessedCharacter,
    ) -> None:
        """
        Persist *processed* in the cache index.

        Only entries with ``status == "ready"`` and a non-``None``
        ``model_path`` are stored.  Attempting to save a failed result is a
        no-op: a warning is emitted and the method returns immediately
        without modifying the index.

        If an entry for the same key already exists it is overwritten so
        that re-runs with identical inputs always reflect the most recent
        output.

        Args:
            character: The character definition that was processed.
            animation: The animation clip that was applied.
            processed: The pipeline result to persist.
        """
        if processed.status != "ready" or processed.model_path is None:
            logger.warning(
                "CacheManager.save: refusing to cache a failed result "
                "for '%s' [%s] (status=%r).",
                character.id,
                animation,
                processed.status,
            )
            return

        cache_key = self.compute_hash(character, animation)
        model_path_stored = self._to_relative(processed.model_path)

        record = CacheRecord(
            character_id=processed.character_id,
            animation=processed.animation,
            model_path=model_path_stored,
            status=processed.status,
            cached_at=datetime.now(timezone.utc).isoformat(),
            cache_key=cache_key,
        )

        with self._lock:
            index = self._load_index()
            index[cache_key] = record
            self._flush_index(index)

        logger.info(
            "Cache save: '%s' [%s] -> %s  (key=%s…)",
            character.id,
            animation,
            processed.model_path,
            cache_key[:12],
        )

    def invalidate(self, character: CharacterDefinition, animation: str) -> bool:
        """
        Remove the cache entry for *character* + *animation*.

        Args:
            character: The character definition to invalidate.
            animation: The animation clip name.

        Returns:
            ``True`` if an entry was found and removed.
            ``False`` if no matching entry existed.
        """
        cache_key = self.compute_hash(character, animation)

        with self._lock:
            index = self._load_index()

            if cache_key not in index:
                logger.debug(
                    "invalidate: no entry for key=%s…", cache_key[:12]
                )
                return False

            del index[cache_key]
            self._flush_index(index)

        logger.info(
            "Cache invalidated: '%s' [%s]  (key=%s…)",
            character.id,
            animation,
            cache_key[:12],
        )
        return True

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _load_index(self) -> dict[str, CacheRecord]:
        """
        Return the in-memory index, reading from disk on the first call.

        Subsequent calls return the cached copy without I/O.  Must be
        called with ``self._lock`` held.

        If the index file is corrupt (invalid JSON or unexpected structure),
        the error is logged and an empty index is returned so the pipeline
        can continue without a cache rather than crashing.
        """
        if self._index is not None:
            return self._index

        if not self._index_path.exists():
            logger.debug(
                "Cache index not found at %s — starting empty.", self._index_path
            )
            self._index = {}
            return self._index

        try:
            with self._index_path.open("r", encoding="utf-8") as fh:
                raw: dict[str, dict[str, str]] = json.load(fh)

            self._index = {
                key: CacheRecord(**entry) for key, entry in raw.items()
            }
            logger.debug(
                "Cache index loaded: %d record(s) from %s",
                len(self._index),
                self._index_path,
            )

        except json.JSONDecodeError as exc:
            logger.error(
                "Cache index is not valid JSON (%s) — resetting to empty index.", exc
            )
            self._index = {}

        except (TypeError, KeyError) as exc:
            logger.error(
                "Cache index has unexpected structure (%s) — resetting to empty index.",
                exc,
            )
            self._index = {}

        return self._index

    def _flush_index(self, index: dict[str, CacheRecord]) -> None:
        """
        Write *index* to disk atomically using a temp-file swap.

        Writes the serialised index to ``<index_path>.tmp`` first, then
        calls ``os.replace`` to swap it into place.  ``os.replace`` is
        atomic on both POSIX systems and Windows, so a crash mid-write
        leaves the previous index intact rather than a partial file.

        Must be called with ``self._lock`` held.

        Raises:
            OSError: If the write or rename fails.  The temp file is
                     cleaned up before re-raising.
        """
        self._cache_dir.mkdir(parents=True, exist_ok=True)

        serialisable: dict[str, dict] = {
            key: asdict(record) for key, record in index.items()
        }

        tmp_path = self._index_path.with_suffix(".tmp")

        try:
            with tmp_path.open("w", encoding="utf-8") as fh:
                json.dump(serialisable, fh, indent=2, ensure_ascii=False)

            os.replace(tmp_path, self._index_path)
            logger.debug("Cache index flushed: %d record(s)", len(index))

        except OSError:
            logger.exception(
                "Failed to flush cache index to %s.", self._index_path
            )
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    @staticmethod
    def _resolve_path(stored: str) -> Path:
        """
        Convert a stored path string to an absolute :class:`Path`.

        Relative paths are resolved against ``ROOT_DIR``; absolute paths
        are returned unchanged.
        """
        p = Path(stored)
        return p if p.is_absolute() else ROOT_DIR / p

    @staticmethod
    def _to_relative(path: Path) -> str:
        """
        Return *path* as a string relative to ``ROOT_DIR`` when possible.

        Falls back to the absolute string representation when the path is
        outside the project root, emitting a warning so the operator is
        aware.
        """
        try:
            return str(path.relative_to(ROOT_DIR))
        except ValueError:
            logger.warning(
                "model_path '%s' is outside the project root — "
                "storing absolute path in cache index.",
                path,
            )
            return str(path)
