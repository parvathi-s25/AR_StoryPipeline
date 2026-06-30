"""
models.py

Typed data containers shared across the pipeline.
All fields that travel through the pipeline are represented here so that
every stage operates on known, validated types instead of raw dicts.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# Scene parsing
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CharacterEntry:
    """A character reference as it appears in a scene JSON file."""

    id: str
    animation: str


@dataclass
class SceneData:
    """Fully parsed and validated scene descriptor."""

    scene: int
    environment: str
    characters: list[CharacterEntry]
    props: list[str]
    audio: str | None = None


# ---------------------------------------------------------------------------
# Asset definitions
# ---------------------------------------------------------------------------


@dataclass
class CharacterDefinition:
    """Character metadata loaded from assets/characters/<id>.json."""

    id: str
    name: str
    type: str
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class EnvironmentDefinition:
    """Environment metadata loaded from assets/environments/<name>.json."""

    name: str
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class PropDefinition:
    """Prop metadata loaded from assets/props/<name>.json."""

    name: str
    raw: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Stage results
# ---------------------------------------------------------------------------


@dataclass
class TaskResult:
    """
    Outcome of a single character-processing stage (generate / rig / animate).

    Attributes:
        success:        ``True`` when the stage completed without error.
        message:        Human-readable summary of what happened.
        execution_time: Wall-clock seconds the stage took to run.
        output_path:    File produced by the stage; ``None`` on failure.
        errors:         Zero or more error strings captured during the stage.
    """

    success: bool
    message: str
    execution_time: float
    output_path: Path | None
    errors: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Pipeline output
# ---------------------------------------------------------------------------


@dataclass
class ProcessedCharacter:
    """
    Result produced by CharacterManager for a single character.

    ``model_path`` is ``None`` when ``status == "failed"`` — the field is
    intentionally optional so callers are forced to check the status before
    using the path.

    ``stages`` preserves the per-stage :class:`TaskResult` objects in order
    (generate → rig → animate) so callers can inspect exactly which stage
    failed and why.
    """

    character_id: str
    animation: str
    status: str                        # "ready" | "failed"
    model_path: Path | None            # None when status == "failed"
    stages: list[TaskResult] = field(default_factory=list)


@dataclass
class BuiltScene:
    """Assembled scene ready for export."""

    scene_id: int
    environment: EnvironmentDefinition | None
    characters: list[ProcessedCharacter] = field(default_factory=list)
    props: list[PropDefinition] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Export context and package
# ---------------------------------------------------------------------------


@dataclass
class ExportContext:
    """
    Pipeline-level metadata supplied to :class:`SceneExporter` at export time.

    Carries information that lives outside :class:`BuiltScene`: performance
    counters, provider identity, and story-level metadata required by
    ``manifest.json`` and ``metadata.json``.

    All fields that have defaults are optional so callers can construct a
    minimal context when full pipeline telemetry is not available.

    Attributes:
        story_name:        Human-readable story identifier (e.g. ``"vamana"``).
        provider_name:     Name of the active :class:`CharacterProvider`
                           (e.g. ``"stub"``, ``"meshy"``).
        pipeline_version:  Semantic version string of this pipeline release.
        execution_time:    Total wall-clock seconds for the scene from parse
                           to export.
        cache_hits:        Number of characters served from the cache.
        cache_misses:      Number of characters that required full processing.
        narration:         Optional narrator text for this scene.
        scene_data:        The original parsed :class:`SceneData`; when
                           present it is serialised verbatim into
                           ``scene.json``.  When absent the exporter
                           reconstructs the scene descriptor from
                           :class:`BuiltScene`.
    """

    story_name: str
    provider_name: str
    pipeline_version: str = "1.0.0"
    execution_time: float = 0.0
    cache_hits: int = 0
    cache_misses: int = 0
    narration: str | None = None
    scene_data: SceneData | None = None


@dataclass
class ScenePackage:
    """
    Descriptor of a written scene output package.

    Returned by :meth:`SceneExporter.export` — contains the absolute paths
    of every file and directory in the package so callers never need to
    re-compute the layout.

    The class implements ``__fspath__`` and ``__str__`` so that existing
    code treating the export result as a path-like object (e.g.
    ``str(package)``, ``Path(package)``, ``os.fspath(package)``) continues
    to work, resolving to the package directory.

    Package layout::

        output/
          scene_<id>/          ← package_dir
            manifest.json      ← manifest_path
            scene.json         ← scene_path
            metadata.json      ← metadata_path
            characters/        ← characters_dir
            environment/       ← environment_dir
            props/             ← props_dir
    """

    package_dir: Path
    manifest_path: Path
    scene_path: Path
    metadata_path: Path
    characters_dir: Path
    environment_dir: Path
    props_dir: Path

    def __str__(self) -> str:
        return str(self.package_dir)

    def __fspath__(self) -> str:
        """Make ScenePackage usable wherever os.fspath() is expected."""
        return str(self.package_dir)
