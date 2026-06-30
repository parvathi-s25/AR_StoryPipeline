"""
character_manager.py

Orchestrates the three-stage character processing pipeline:

    CharacterDefinition
        ↓  cache check — return immediately on hit
        ↓  _run_stage → TaskResult
    Generate Character          ← CharacterGenerator.generate() called here
        ↓  _run_stage → TaskResult
    Rig Character               ← CharacterRigger.rig() called here
        ↓  _run_stage → TaskResult
    Animate Character           ← CharacterAnimator.animate() called here
        ↓  cache save
    ProcessedCharacter

Every provider call is routed through ``_run_stage``, which times the call,
catches any exception, and returns a ``TaskResult``.  CharacterManager
depends exclusively on the three abstract interfaces in
``services/character_service.py`` — it has no knowledge of which concrete
provider is active and must never import one directly.

Cache integration
-----------------
An optional :class:`~pipeline.cache_manager.CacheManager` can be supplied
at construction time.  When present, ``process_character`` checks the cache
before running any provider stage.  A hit returns the cached
:class:`ProcessedCharacter` immediately; a miss runs the full pipeline and
saves the result before returning.  Passing ``cache=None`` disables caching
entirely without any other behavioural change.
"""

from __future__ import annotations

import logging
import time
import traceback
from collections.abc import Callable
from pathlib import Path

from pipeline.cache_manager import CacheManager
from pipeline.models import CharacterDefinition, ProcessedCharacter, TaskResult
from services.character_service import (
    CharacterAnimator,
    CharacterGenerator,
    CharacterRigger,
)

logger = logging.getLogger(__name__)


class CharacterManager:
    """Runs a :class:`CharacterDefinition` through generate → rig → animate."""

    # ------------------------------------------------------------------
    # Typed attributes — set exclusively via __init__
    # ------------------------------------------------------------------
    _generator: CharacterGenerator
    _rigger: CharacterRigger
    _animator: CharacterAnimator
    _cache: CacheManager | None

    def __init__(
        self,
        generator: CharacterGenerator,
        rigger: CharacterRigger,
        animator: CharacterAnimator,
        cache: CacheManager | None = None,
    ) -> None:
        self._generator = generator
        self._rigger = rigger
        self._animator = animator
        self._cache = cache

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def process_character(
        self,
        character: CharacterDefinition,
        animation: str,
    ) -> ProcessedCharacter:
        """Run *character* through the cache check then all three processing stages.

        Cache behaviour
        ---------------
        When a :class:`CacheManager` was supplied at construction and a
        valid entry exists for *character* + *animation*, the cached
        :class:`ProcessedCharacter` is returned immediately and no provider
        stage is invoked.  On a miss the full generate → rig → animate
        pipeline runs and the successful result is saved to the cache before
        being returned.

        Stage behaviour
        ---------------
        Each stage produces a :class:`TaskResult`.  The first failing stage
        causes an early return with ``status="failed"``; remaining stages are
        not attempted.  Failed results are never saved to the cache.  This
        method never raises — all exceptions are captured inside
        :meth:`_run_stage`.

        Args:
            character:  Typed character definition from :class:`AssetManager`.
            animation:  Name of the animation clip (e.g. ``"walk"``).

        Returns:
            A :class:`ProcessedCharacter` with ``status="ready"`` on full
            success, or ``status="failed"`` if any stage did not complete.
        """

        # ---- Cache check ---------------------------------------------
        if self._cache is not None:
            cached = self._cache.load(character, animation)
            if cached is not None:
                logger.info(
                    "Cache hit: '%s' [%s] — skipping generate/rig/animate.",
                    character.id,
                    animation,
                )
                return cached

        # ---- Full pipeline -------------------------------------------
        logger.info(
            "Processing '%s' (id=%s) | animation='%s'",
            character.name,
            character.id,
            animation,
        )

        stages: list[TaskResult] = []

        # ---- Stage 1: Generate ----------------------------------------
        generate_result: TaskResult = self._run_stage(
            stage_name="Generate",
            character_id=character.id,
            fn=lambda: self._generator.generate(character.raw),
        )
        stages.append(generate_result)

        if not generate_result.success:
            return self._failed_character(character.id, animation, stages)

        # ---- Stage 2: Rig ---------------------------------------------
        generated_path: Path = generate_result.output_path  # type: ignore[assignment]

        rig_result: TaskResult = self._run_stage(
            stage_name="Rig",
            character_id=character.id,
            fn=lambda: self._rigger.rig(generated_path),
        )
        stages.append(rig_result)

        if not rig_result.success:
            return self._failed_character(character.id, animation, stages)

        # ---- Stage 3: Animate -----------------------------------------
        rigged_path: Path = rig_result.output_path  # type: ignore[assignment]

        animate_result: TaskResult = self._run_stage(
            stage_name="Animate",
            character_id=character.id,
            fn=lambda: self._animator.animate(rigged_path, animation),
        )
        stages.append(animate_result)

        if not animate_result.success:
            return self._failed_character(character.id, animation, stages)

        # ---- All stages succeeded ------------------------------------
        final_path: Path = animate_result.output_path  # type: ignore[assignment]

        logger.info(
            "Character '%s' ready — model: %s  (%.3fs total)",
            character.id,
            final_path,
            sum(r.execution_time for r in stages),
        )

        processed = ProcessedCharacter(
            character_id=character.id,
            animation=animation,
            status="ready",
            model_path=final_path,
            stages=stages,
        )

        # ---- Cache save ----------------------------------------------
        if self._cache is not None:
            self._cache.save(character, animation, processed)

        return processed

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _run_stage(
        stage_name: str,
        character_id: str,
        fn: Callable[[], Path],
    ) -> TaskResult:
        """
        Execute *fn*, measure wall-clock time, and return a :class:`TaskResult`.

        This is the single choke-point through which every provider call
        passes.  The ``fn`` lambda holds the actual provider method call
        (e.g. ``self._generator.generate(...)``).  Any exception raised by
        the provider is caught here, recorded in ``TaskResult.errors``, and
        logged — the caller receives a failed ``TaskResult`` rather than a
        propagated exception.

        Args:
            stage_name:   Human-readable label (``"Generate"``, ``"Rig"``,
                          ``"Animate"``).
            character_id: Used only for log context.
            fn:           Zero-argument callable that invokes the provider
                          method and returns the output :class:`Path`.

        Returns:
            A :class:`TaskResult` with ``success=True`` and a valid
            ``output_path`` on success, or ``success=False`` with a
            populated ``errors`` list on failure.
        """
        logger.debug("Stage '%s' starting for character '%s'", stage_name, character_id)
        start: float = time.perf_counter()

        try:
            output_path: Path = fn()
            elapsed: float = round(time.perf_counter() - start, 4)

            logger.debug(
                "Stage '%s' completed in %.4fs -> %s",
                stage_name,
                elapsed,
                output_path,
            )

            return TaskResult(
                success=True,
                message=f"{stage_name} completed successfully.",
                execution_time=elapsed,
                output_path=output_path,
                errors=[],
            )

        except Exception as exc:
            elapsed = round(time.perf_counter() - start, 4)
            error_detail: str = f"{type(exc).__name__}: {exc}"
            tb: str = traceback.format_exc()

            logger.error(
                "Stage '%s' failed for character '%s' after %.4fs: %s",
                stage_name,
                character_id,
                elapsed,
                error_detail,
            )
            logger.debug("Traceback:\n%s", tb)

            return TaskResult(
                success=False,
                message=f"{stage_name} failed.",
                execution_time=elapsed,
                output_path=None,
                errors=[error_detail],
            )

    @staticmethod
    def _failed_character(
        character_id: str,
        animation: str,
        stages: list[TaskResult],
    ) -> ProcessedCharacter:
        """Build a failed :class:`ProcessedCharacter` and emit a warning."""
        failed_stage: str = next(
            (s.message for s in stages if not s.success),
            "Unknown stage",
        )
        logger.warning(
            "Character '%s' marked as failed — stopped at: %s",
            character_id,
            failed_stage,
        )
        return ProcessedCharacter(
            character_id=character_id,
            animation=animation,
            status="failed",
            model_path=None,
            stages=stages,
        )
