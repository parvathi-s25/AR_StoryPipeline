"""
stub_provider.py

StubProvider — the reference concrete implementation of CharacterProvider.

This provider performs no external I/O and calls no APIs.  It is the
canonical example of how a new provider (MeshyProvider, TripoProvider, …)
must be structured:

    1.  Subclass CharacterProvider.
    2.  Implement the ``name`` property.
    3.  Implement generate(), rig(), and animate().
    4.  Register with ProviderRegistry at startup.

StubProvider is suitable for local development, offline CI, and unit tests.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from config.paths import ANIMATED_DIR, GENERATED_DIR, RIGGED_DIR
from services.providers.provider import CharacterProvider

logger = logging.getLogger(__name__)


class StubProvider(CharacterProvider):
    """
    No-op provider that mirrors paths into the cache directories without
    calling any external service.

    All three methods are deterministic — given the same inputs they always
    return the same output paths — which makes this provider safe to use in
    tests that assert on file paths.

    To add a real provider, copy this file, rename the class, fill in the
    three methods with real API calls, and register it alongside this one::

        registry = (
            ProviderRegistry()
            .register(StubProvider())
            .register(MeshyProvider(api_key=os.environ["MESHY_API_KEY"]))
            .set_active("meshy")
        )
    """

    @property
    def name(self) -> str:
        return "stub"

    # ------------------------------------------------------------------
    # CharacterGenerator
    # ------------------------------------------------------------------

    def generate(self, character_definition: dict[str, Any]) -> Path:
        """Return a placeholder path under cache/models/ without any I/O."""
        character_id: str = character_definition.get("id", "unknown")
        output_path = GENERATED_DIR / f"{character_id}.glb"
        logger.debug("[StubProvider] generate '%s' -> %s", character_id, output_path)
        return output_path

    # ------------------------------------------------------------------
    # CharacterRigger
    # ------------------------------------------------------------------

    def rig(self, model_path: Path) -> Path:
        """Return a placeholder path under cache/rigged/ without any I/O."""
        output_path = RIGGED_DIR / model_path.name
        logger.debug("[StubProvider] rig '%s' -> %s", model_path.name, output_path)
        return output_path

    # ------------------------------------------------------------------
    # CharacterAnimator
    # ------------------------------------------------------------------

    def animate(self, model_path: Path, animation: str) -> Path:
        """Return a placeholder path under cache/animated/ without any I/O."""
        stem = f"{model_path.stem}_{animation}"
        output_path = ANIMATED_DIR / f"{stem}.glb"
        logger.debug(
            "[StubProvider] animate '%s' + '%s' -> %s",
            model_path.name,
            animation,
            output_path,
        )
        return output_path
