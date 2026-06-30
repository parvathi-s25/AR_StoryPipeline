"""
exporter.py

Writes a completed BuiltScene to a self-contained scene package on disk.

Package layout
--------------
::

    output/
      scene_<id>/
        manifest.json      AR renderer entry-point: assets, paths, provider
        scene.json         Original scene descriptor (input to the pipeline)
        metadata.json      Pipeline telemetry: version, cache stats, timing
        characters/        Placeholder directory for character model files
        environment/       Placeholder directory for environment assets
        props/             Placeholder directory for prop assets

The exporter is the only module that performs output I/O.  All other
pipeline stages return typed objects; this class serialises them.

ExportContext
-------------
Pass an :class:`~pipeline.models.ExportContext` as the second argument to
:meth:`SceneExporter.export` to populate provider name, story name, cache
counters, and execution time.  When omitted, those fields default to empty
strings / zero so the orchestrator call-site ``exporter.export(built_scene)``
remains valid without modification.
"""

from __future__ import annotations

import dataclasses
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from config.paths import OUTPUT_DIR
from pipeline.models import (
    BuiltScene,
    ExportContext,
    SceneData,
    ScenePackage,
)

logger = logging.getLogger(__name__)


class SceneExporter:
    """Writes a :class:`BuiltScene` to a structured scene package on disk."""

    def __init__(self, output_dir: Path = OUTPUT_DIR) -> None:
        self._output_dir = output_dir

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def export(
        self,
        scene: BuiltScene,
        context: ExportContext | None = None,
    ) -> ScenePackage:
        """
        Write the scene package for *scene* and return its descriptor.

        Creates the package directory tree, then writes ``manifest.json``,
        ``scene.json``, and ``metadata.json`` in that order.  The three
        asset sub-directories (``characters/``, ``environment/``,
        ``props/``) are created as empty placeholders; concrete providers
        populate them with model files.

        This method is backward-compatible: the *context* parameter is
        optional and defaults to an empty :class:`ExportContext` so existing
        call-sites that only pass *scene* continue to work.

        Args:
            scene:
                The fully assembled scene produced by
                :class:`~pipeline.scene_builder.SceneBuilder`.
            context:
                Pipeline-level metadata.  When ``None`` an empty context is
                used and provider-dependent fields in the manifests are
                empty strings or zero.

        Returns:
            A :class:`ScenePackage` containing the absolute paths of every
            file and directory in the written package.

        Raises:
            OSError: A directory could not be created or a file could not
                     be written.
        """
        ctx: ExportContext = context or ExportContext(
            story_name="",
            provider_name="",
        )

        logger.info(
            "Exporting scene %d (story=%r, provider=%r)",
            scene.scene_id,
            ctx.story_name,
            ctx.provider_name,
        )

        package = self._create_layout(scene.scene_id)

        self._write_manifest(package.manifest_path, scene, ctx)
        self._write_scene(package.scene_path, scene, ctx)
        self._write_metadata(package.metadata_path, ctx)

        logger.info("Scene package written: %s", package.package_dir)
        return package

    # ------------------------------------------------------------------
    # Directory layout
    # ------------------------------------------------------------------

    def _create_layout(self, scene_id: int) -> ScenePackage:
        """
        Create the package directory tree and return a :class:`ScenePackage`
        descriptor.

        All directories are created with ``exist_ok=True`` so re-exporting a
        scene overwrites its files without raising.
        """
        package_dir = self._output_dir / f"scene_{scene_id}"
        characters_dir = package_dir / "characters"
        environment_dir = package_dir / "environment"
        props_dir = package_dir / "props"

        for directory in (package_dir, characters_dir, environment_dir, props_dir):
            directory.mkdir(parents=True, exist_ok=True)
            logger.debug("Directory ready: %s", directory)

        return ScenePackage(
            package_dir=package_dir,
            manifest_path=package_dir / "manifest.json",
            scene_path=package_dir / "scene.json",
            metadata_path=package_dir / "metadata.json",
            characters_dir=characters_dir,
            environment_dir=environment_dir,
            props_dir=props_dir,
        )

    # ------------------------------------------------------------------
    # File writers
    # ------------------------------------------------------------------

    def _write_manifest(
        self,
        path: Path,
        scene: BuiltScene,
        ctx: ExportContext,
    ) -> None:
        """
        Write ``manifest.json`` — the primary handoff artifact for the
        WebAR renderer.

        Fields
        ------
        ``scene_id``
            Integer scene number.
        ``story_name``
            Human-readable story identifier from *ctx*.
        ``environment``
            Name of the environment asset, or ``null`` when absent.
        ``characters``
            List of processed characters with ``id``, ``animation``,
            ``status``, and ``model_path``.  ``model_path`` is ``null``
            for characters whose processing failed.
        ``props``
            List of prop names referenced in the scene.
        ``narration``
            Optional narrator text from *ctx*.
        ``audio``
            Audio file name from the original scene data, or ``null``.
        ``generated_at``
            ISO 8601 UTC timestamp of this export run.
        ``provider_name``
            Name of the active character provider from *ctx*.
        """
        audio: str | None = (
            ctx.scene_data.audio if ctx.scene_data is not None else None
        )

        manifest: dict = {
            "scene_id": scene.scene_id,
            "story_name": ctx.story_name,
            "environment": (
                scene.environment.name if scene.environment is not None else None
            ),
            "characters": [
                {
                    "id": ch.character_id,
                    "animation": ch.animation,
                    "status": ch.status,
                    "model_path": (
                        str(ch.model_path) if ch.model_path is not None else None
                    ),
                }
                for ch in scene.characters
            ],
            "props": [p.name for p in scene.props],
            "narration": ctx.narration,
            "audio": audio,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "provider_name": ctx.provider_name,
        }

        self._write_json(path, manifest)
        logger.debug("manifest.json written: %s", path)

    def _write_scene(
        self,
        path: Path,
        scene: BuiltScene,
        ctx: ExportContext,
    ) -> None:
        """
        Write ``scene.json`` — the original input descriptor for this scene.

        When ``ctx.scene_data`` is available it is serialised verbatim via
        ``dataclasses.asdict`` so the file is an exact representation of
        what the parser read.  When absent the scene descriptor is
        reconstructed from :class:`BuiltScene` so the file is always
        present and well-formed.
        """
        if ctx.scene_data is not None:
            data: dict = dataclasses.asdict(ctx.scene_data)
        else:
            data = self._scene_from_built(scene)

        self._write_json(path, data)
        logger.debug("scene.json written: %s", path)

    def _write_metadata(self, path: Path, ctx: ExportContext) -> None:
        """
        Write ``metadata.json`` — pipeline telemetry for this export run.

        Fields
        ------
        ``pipeline_version``
            Semantic version string of the pipeline from *ctx*.
        ``cache_hits``
            Characters served from the asset cache without re-processing.
        ``cache_misses``
            Characters that required the full generate → rig → animate
            pipeline.
        ``execution_time``
            Total wall-clock seconds from scene parse to export completion.
        ``provider``
            Name of the active character provider from *ctx*.
        """
        metadata: dict = {
            "pipeline_version": ctx.pipeline_version,
            "cache_hits": ctx.cache_hits,
            "cache_misses": ctx.cache_misses,
            "execution_time": ctx.execution_time,
            "provider": ctx.provider_name,
        }

        self._write_json(path, metadata)
        logger.debug("metadata.json written: %s", path)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _scene_from_built(scene: BuiltScene) -> dict:
        """
        Reconstruct a minimal scene descriptor from a :class:`BuiltScene`.

        Used as a fallback when no :class:`SceneData` is available in the
        export context.
        """
        return {
            "scene": scene.scene_id,
            "environment": (
                scene.environment.name if scene.environment is not None else None
            ),
            "characters": [
                {
                    "id": ch.character_id,
                    "animation": ch.animation,
                }
                for ch in scene.characters
            ],
            "props": [p.name for p in scene.props],
            "audio": None,
        }

    @staticmethod
    def _write_json(path: Path, data: dict) -> None:
        """Serialise *data* to *path* as indented, UTF-8 encoded JSON."""
        with path.open("w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
