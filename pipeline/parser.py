"""
parser.py

Reads, validates, and deserialises a scene JSON file into a typed SceneData
object.  Raises early with a clear message on missing or malformed input so
that downstream stages receive only valid data.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from pipeline.models import CharacterEntry, SceneData

logger = logging.getLogger(__name__)


class SceneParser:
    """Parses a scene JSON file and returns a validated :class:`SceneData`."""

    def __init__(self, scene_file: str | Path) -> None:
        self._scene_file = Path(scene_file)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def load(self) -> SceneData:
        """Load and validate the scene file.

        Returns:
            A fully populated :class:`SceneData` instance.

        Raises:
            FileNotFoundError: The scene file does not exist on disk.
            ValueError: A required field is absent or has an unexpected type.
            json.JSONDecodeError: The file is not valid JSON.
        """
        if not self._scene_file.exists():
            raise FileNotFoundError(
                f"Scene file not found: {self._scene_file}"
            )

        logger.info("Loading scene: %s", self._scene_file)

        with self._scene_file.open("r", encoding="utf-8") as fh:
            raw: dict = json.load(fh)

        scene_data = self._parse(raw)

        logger.debug(
            "Scene %d parsed — environment=%r  characters=%d  props=%d",
            scene_data.scene,
            scene_data.environment,
            len(scene_data.characters),
            len(scene_data.props),
        )
        return scene_data

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _parse(raw: dict) -> SceneData:
        if "scene" not in raw:
            raise ValueError("Scene JSON is missing required field 'scene'.")

        try:
            scene_id = int(raw["scene"])
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"Field 'scene' must be an integer, got {raw['scene']!r}."
            ) from exc

        characters: list[CharacterEntry] = []
        for entry in raw.get("characters", []):
            if "id" not in entry:
                raise ValueError(
                    f"Character entry is missing required field 'id': {entry!r}"
                )
            characters.append(
                CharacterEntry(
                    id=entry["id"],
                    animation=entry.get("animation", "idle"),
                )
            )

        return SceneData(
            scene=scene_id,
            environment=raw.get("environment", ""),
            characters=characters,
            props=raw.get("props", []),
            audio=raw.get("audio"),
        )
