"""
run_pipeline.py

Entry point for the AR Storytelling Pipeline.

Provider wiring
---------------
This is the only module that imports and instantiates concrete providers.
No pipeline module below this level (orchestrator, scene_builder,
character_manager, etc.) may import a provider directly — they depend only
on the abstract interfaces (CharacterGenerator, CharacterRigger,
CharacterAnimator).

To switch from StubProvider to MeshyProvider:
  1. Implement MeshyProvider in services/providers/meshy_provider.py.
  2. In _build_registry() below, register and activate it (see TODOs).
  3. No other file needs to change.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import os
from config.settings import LOG_LEVEL
from pipeline.orchestrator import PipelineOrchestrator
from services.providers import ProviderRegistry, StubProvider
from services.providers.provider import CharacterProvider
from services.providers.meshy_provider import MeshyProvider


def _configure_logging() -> None:
    level: int = getattr(logging, LOG_LEVEL.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
        datefmt="%H:%M:%S",
    )


def _build_registry() -> ProviderRegistry:
    """
    Register all available providers and select the active one.

    This function is the single authoritative location where concrete
    provider classes are instantiated.  Nothing downstream knows which
    class is in use — it receives only the abstract CharacterProvider
    returned by ``get_active()``.

    Returns:
        A configured :class:`ProviderRegistry` with an active provider set.
    """
    registry = ProviderRegistry().register(StubProvider())
    
    api_key = os.environ.get("MESHY_API_KEY")
    if api_key:
        registry.register(MeshyProvider(api_key=api_key))
        registry.set_active("meshy")
    else:
        logger = logging.getLogger(__name__)
        logger.warning("MESHY_API_KEY environment variable not found. Falling back to 'stub' provider.")
        registry.set_active("stub")
        
    return registry



def main() -> None:
    _configure_logging()

    if len(sys.argv) != 2:
        print("Usage: python run_pipeline.py <path/to/scene.json>")
        sys.exit(1)

    scene_file: Path = Path(sys.argv[1])

    registry: ProviderRegistry = _build_registry()

    # TODO: When MeshyProvider is active, provider here is a MeshyProvider
    #   instance.  CharacterManager receives it typed as CharacterGenerator,
    #   CharacterRigger, and CharacterAnimator — it never sees MeshyProvider
    #   directly.
    provider: CharacterProvider = registry.get_active()

    pipeline = PipelineOrchestrator(
        scene_file=scene_file,
        generator=provider,   # CharacterGenerator
        rigger=provider,      # CharacterRigger
        animator=provider,    # CharacterAnimator
    )

    output = pipeline.run()
    print(f"\nDone. Scene package: {output}")


if __name__ == "__main__":
    main()
