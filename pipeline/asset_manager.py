"""
asset_manager.py

Resolves and loads typed asset definitions from the assets/ directory.
All I/O is isolated here so the rest of the pipeline works with typed
objects instead of raw file paths or dicts.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from config.paths import CHARACTERS_DIR, ENVIRONMENTS_DIR, PROPS_DIR
from pipeline.models import CharacterDefinition, EnvironmentDefinition, PropDefinition

logger = logging.getLogger(__name__)


class AssetManager:
    """Loads character, environment, and prop definitions from disk."""

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_character(self, character_id: str) -> CharacterDefinition:
        """Return the definition for *character_id*.

        Raises:
            FileNotFoundError: No matching JSON file exists under
                ``assets/characters/``.
        """
        raw = self._load_json(CHARACTERS_DIR, character_id)
        logger.debug("Loaded character definition: %s", character_id)
        return CharacterDefinition(
            id=raw["id"],
            name=raw["name"],
            type=raw["type"],
            raw=raw,
        )

    def get_environment(self, environment_name: str) -> EnvironmentDefinition:
        """Return the definition for *environment_name*.

        Raises:
            FileNotFoundError: No matching JSON file exists under
                ``assets/environments/``.
        """
        raw = self._load_json(ENVIRONMENTS_DIR, environment_name)
        logger.debug("Loaded environment definition: %s", environment_name)
        return EnvironmentDefinition(name=environment_name, raw=raw)

    def get_prop(self, prop_name: str) -> PropDefinition:
        """Return the definition for *prop_name*.

        Raises:
            FileNotFoundError: No matching JSON file exists under
                ``assets/props/``.
        """
        raw = self._load_json(PROPS_DIR, prop_name)
        logger.debug("Loaded prop definition: %s", prop_name)
        return PropDefinition(name=prop_name, raw=raw)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _load_json(directory: Path, name: str) -> dict:
        filepath = directory / f"{name}.json"
        if not filepath.exists():
            raise FileNotFoundError(
                f"Asset not found: {filepath}"
            )
        with filepath.open("r", encoding="utf-8") as fh:
            return json.load(fh)
