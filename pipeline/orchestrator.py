"""
orchestrator.py

Top-level pipeline controller.

PipelineOrchestrator sequences the four pipeline stages in order:

  1. SceneParser   — parse and validate the scene JSON file
  2. SceneBuilder  — load every asset and run each character through
                     generate → rig → animate
  3. SceneExporter — write the scene package to disk
  4. Return        — hand the ScenePackage back to the caller

This class owns no business logic.  Every stage is handled by its own
focused module; PipelineOrchestrator is only responsible for wiring and
sequencing those modules.

Provider injection
------------------
Concrete providers (StubProvider, MeshyProvider, …) are never imported
here.  They arrive from run_pipeline.py already typed as the three
abstract service interfaces (CharacterGenerator, CharacterRigger,
CharacterAnimator).  CharacterManager — and therefore this class — stays
completely decoupled from any specific API or tool.

To switch from StubProvider to MeshyProvider, change one line in
run_pipeline.py (registry.set_active("meshy")).  Nothing here changes.

Cache
-----
A :class:`~pipeline.cache_manager.CacheManager` is constructed and
injected into :class:`~pipeline.character_manager.CharacterManager` when
``config.settings.USE_CACHE`` is ``True``.  Setting it to ``False``
passes ``cache=None``, which disables caching with no other effect.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

from config.settings import USE_CACHE
from pipeline.asset_manager import AssetManager
from pipeline.cache_manager import CacheManager
from pipeline.character_manager import CharacterManager
from pipeline.exporter import SceneExporter
from pipeline.models import ExportContext, ScenePackage
from pipeline.parser import SceneParser
from pipeline.scene_builder import SceneBuilder
from services.character_service import (
    CharacterAnimator,
    CharacterGenerator,
    CharacterRigger,
)

logger = logging.getLogger(__name__)


class PipelineOrchestrator:
    """Sequences parse → build → export and returns the written ScenePackage."""

    def __init__(
        self,
        scene_file: str | Path,
        generator: CharacterGenerator,
        rigger: CharacterRigger,
        animator: CharacterAnimator,
    ) -> None:
        self._parser = SceneParser(scene_file)

        cache: CacheManager | None = CacheManager() if USE_CACHE else None

        asset_manager = AssetManager()
        character_manager = CharacterManager(
            generator=generator,
            rigger=rigger,
            animator=animator,
            cache=cache,
        )

        self._scene_builder = SceneBuilder(
            asset_manager=asset_manager,
            character_manager=character_manager,
        )
        self._exporter = SceneExporter()

        if cache is not None:
            logger.debug("Cache enabled — index: %s", cache._index_path)
        else:
            logger.debug("Cache disabled (USE_CACHE=False).")

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def run(self) -> ScenePackage:
        """Execute the full pipeline and return the written ScenePackage.

        Stages
        ------
        1. Parse   — load and validate the scene JSON.
        2. Build   — resolve assets; run each character through
                     generate → rig → animate via the active provider,
                     with a cache check before each character.
        3. Export  — write manifest.json, scene.json, metadata.json
                     and create the characters/ directory under
                     ``output/scene_<id>/``.

        Returns:
            A :class:`ScenePackage` describing every file and directory
            in the written package.  ``package.manifest_path`` contains
            the character ``model_path`` values produced by the active
            provider.  When MeshyProvider is active those paths point to
            real downloaded GLB files; when StubProvider is active they
            are deterministic placeholder paths.

        Raises:
            FileNotFoundError: The scene file or the environment asset
                is missing.
            ValueError: The scene JSON is malformed.
        """
        start = time.perf_counter()

        logger.info("=" * 60)
        logger.info("Starting AR Storytelling Pipeline")
        logger.info("=" * 60)

        # ---- Stage 1: Parse -------------------------------------------
        scene_data = self._parser.load()

        logger.info(
            "Scene %d parsed — %d character(s), %d prop(s)",
            scene_data.scene,
            len(scene_data.characters),
            len(scene_data.props),
        )

        # ---- Stage 2: Build -------------------------------------------
        built_scene = self._scene_builder.build(scene_data)

        # ---- Stage 3: Export ------------------------------------------
        context = ExportContext(
            story_name=str(scene_data.scene),
            provider_name="",
            execution_time=round(time.perf_counter() - start, 3),
            scene_data=scene_data,
        )
        package = self._exporter.export(built_scene, context)

        # ---- Done -----------------------------------------------------
        logger.info("=" * 60)
        logger.info(
            "Pipeline completed in %.3fs — output: %s",
            time.perf_counter() - start,
            package,
        )
        logger.info("=" * 60)

        return package
