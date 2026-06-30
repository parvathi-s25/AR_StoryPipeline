"""
stub_character_service.py

No-op implementations of the character service interfaces.

These classes perform no external I/O and call no APIs.  They are intended
for local development, CI, and unit-testing so the pipeline can run
end-to-end without a live 3-D generation service.

Swap these out for real implementations in production by injecting a
different concrete class into PipelineOrchestrator.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from config.paths import ANIMATED_DIR, GENERATED_DIR, RIGGED_DIR
from services.character_service import (
    CharacterAnimator,
    CharacterGenerator,
    CharacterRigger,
)

logger = logging.getLogger(__name__)


class StubCharacterGenerator(CharacterGenerator):
    """Returns a deterministic placeholder path without calling any service."""

    def generate(self, character_definition: dict[str, Any]) -> Path:
        character_id: str = character_definition.get("id", "unknown")
        output_path = GENERATED_DIR / f"{character_id}.glb"
        logger.debug("[STUB] generate '%s' -> %s", character_id, output_path)
        return output_path


class StubCharacterRigger(CharacterRigger):
    """Mirrors the model filename into the rigged cache directory."""

    def rig(self, model_path: Path) -> Path:
        output_path = RIGGED_DIR / model_path.name
        logger.debug("[STUB] rig '%s' -> %s", model_path.name, output_path)
        return output_path


class StubCharacterAnimator(CharacterAnimator):
    """Appends the animation name to the stem and places it in the animated directory."""

    def animate(self, model_path: Path, animation: str) -> Path:
        stem = f"{model_path.stem}_{animation}"
        output_path = ANIMATED_DIR / f"{stem}.glb"
        logger.debug(
            "[STUB] animate '%s' + '%s' -> %s",
            model_path.name,
            animation,
            output_path,
        )
        return output_path
