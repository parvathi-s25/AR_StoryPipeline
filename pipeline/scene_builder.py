"""
scene_builder.py

Assembles a BuiltScene by driving AssetManager and CharacterManager
for every element described in a SceneData object.

SceneBuilder is the single place that knows the order in which pipeline
stages are called; it does not perform I/O or character processing itself.

Character failures are non-fatal: a character that cannot be processed is
included in the scene with status="failed" and a warning is emitted so the
remaining characters are still attempted.
"""

from __future__ import annotations

import logging

from pipeline.asset_manager import AssetManager
from pipeline.character_manager import CharacterManager
from pipeline.models import BuiltScene, ProcessedCharacter, SceneData

logger = logging.getLogger(__name__)


class SceneBuilder:
    """Converts a parsed :class:`SceneData` into a fully assembled :class:`BuiltScene`."""

    def __init__(
        self,
        asset_manager: AssetManager,
        character_manager: CharacterManager,
    ) -> None:
        self._asset_manager = asset_manager
        self._character_manager = character_manager

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def build(self, scene: SceneData) -> BuiltScene:
        """Assemble all assets for *scene*.

        Character processing failures are logged and recorded inside the
        returned :class:`BuiltScene` rather than propagated as exceptions, so
        a single broken character does not abort the entire build.

        Args:
            scene: Validated scene data produced by :class:`SceneParser`.

        Returns:
            A :class:`BuiltScene` ready for export.  Inspect
            ``built.characters`` to find any entries with
            ``status == "failed"``.

        Raises:
            FileNotFoundError: The environment asset is missing.  This is
                treated as fatal because a scene without its environment
                cannot be rendered.
        """
        logger.info("Building scene %d", scene.scene)

        built = BuiltScene(scene_id=scene.scene, environment=None)

        self._load_environment(scene, built)
        self._process_characters(scene, built)
        self._load_props(scene, built)

        ready = sum(1 for c in built.characters if c.status == "ready")
        failed = len(built.characters) - ready

        logger.info(
            "Scene %d assembled — %d character(s) ready, %d failed, %d prop(s)",
            scene.scene,
            ready,
            failed,
            len(built.props),
        )
        return built

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _load_environment(self, scene: SceneData, built: BuiltScene) -> None:
        if not scene.environment:
            return
        built.environment = self._asset_manager.get_environment(
            scene.environment
        )
        logger.debug("Environment loaded: %s", scene.environment)

    def _process_characters(self, scene: SceneData, built: BuiltScene) -> None:
        for entry in scene.characters:

            # Asset load failure: skip this character but continue the loop.
            try:
                character_def = self._asset_manager.get_character(entry.id)
            except FileNotFoundError:
                logger.error(
                    "Character asset '%s' not found — skipping.",
                    entry.id,
                )
                continue

            # CharacterManager never raises; status reflects success/failure.
            processed: ProcessedCharacter = self._character_manager.process_character(
                character_def, entry.animation
            )

            if processed.status == "failed":
                # Identify which stage failed for the log message.
                failed_stage = next(
                    (r.message for r in processed.stages if not r.success),
                    "unknown stage",
                )
                logger.warning(
                    "Character '%s' failed at '%s' — adding to scene with status 'failed'.",
                    entry.id,
                    failed_stage,
                )
            else:
                logger.info(
                    "Character '%s' [%s] ready at %s",
                    entry.id,
                    entry.animation,
                    processed.model_path,
                )

            built.characters.append(processed)

    def _load_props(self, scene: SceneData, built: BuiltScene) -> None:
        for prop_name in scene.props:
            prop_def = self._asset_manager.get_prop(prop_name)
            built.props.append(prop_def)
            logger.debug("Prop loaded: %s", prop_name)
