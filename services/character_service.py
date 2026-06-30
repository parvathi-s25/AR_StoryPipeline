"""
character_service.py

Abstract interfaces for the three character-processing stages.

Any concrete implementation (cloud API, local tool, stub) must subclass
these ABCs.  CharacterManager depends only on these contracts — it has no
knowledge of how they are fulfilled.

Provider contract
-----------------
Each method receives the minimum data it needs and returns the Path of the
file it produced.  CharacterManager wraps every call in ``_run_stage``,
which captures timing and exceptions and converts the result into a
TaskResult — so the provider never needs to handle TaskResult directly.

No provider module should be imported anywhere in the pipeline.  Concrete
providers are registered in run_pipeline.py via ProviderRegistry and
injected into PipelineOrchestrator; all pipeline modules see only these
abstract types.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any


class CharacterGenerator(ABC):
    """
    Generates a 3-D model file from a character definition.

    Implementations might call a generative 3-D API, load a pre-built asset
    from a registry, or produce a stub for offline development.
    """

    @abstractmethod
    def generate(self, character_definition: dict[str, Any]) -> Path:
        """
        Produce a 3-D model for the given character.

        Args:
            character_definition:
                Raw character metadata dict (the content of the
                assets/characters/<id>.json file).

        Returns:
            Absolute path to the generated model file (.glb or equivalent).

        # TODO: MeshyProvider — submit ``character_definition`` to the
        #   Meshy text-to-3D endpoint, poll the task until status is
        #   "SUCCEEDED", download the output .glb to cache/models/, and
        #   return its absolute Path.
        #   Reference: CharacterGenerator interface (this method).
        #   Entry point: CharacterManager._run_stage("Generate", fn=...).
        """
        ...


class CharacterRigger(ABC):
    """
    Applies a skeletal rig to an existing 3-D model.

    The rig must be compatible with the animation clips used by
    CharacterAnimator.
    """

    @abstractmethod
    def rig(self, model_path: Path) -> Path:
        """
        Rig the model located at *model_path*.

        Args:
            model_path: Path to the raw generated model (.glb).

        Returns:
            Absolute path to the rigged model file.

        # TODO: MeshyProvider — submit the .glb at ``model_path`` to the
        #   Meshy rigging endpoint, poll until complete, download the
        #   rigged .glb to cache/rigged/, and return its absolute Path.
        #   Reference: CharacterRigger interface (this method).
        #   Entry point: CharacterManager._run_stage("Rig", fn=...).
        """
        ...


class CharacterAnimator(ABC):
    """
    Bakes an animation clip into a rigged 3-D model.
    """

    @abstractmethod
    def animate(self, model_path: Path, animation: str) -> Path:
        """
        Apply *animation* to the model at *model_path*.

        Args:
            model_path: Path to the rigged model (.glb).
            animation:  Name of the clip to apply (e.g. ``"walk"``,
                        ``"idle"``, ``"namaste"``).

        Returns:
            Absolute path to the fully animated model file.

        # TODO: MeshyProvider — submit the rigged .glb at ``model_path``
        #   and the ``animation`` clip name to the Meshy animation endpoint,
        #   poll until complete, download the animated .glb to
        #   cache/animated/, and return its absolute Path.
        #   Reference: CharacterAnimator interface (this method).
        #   Entry point: CharacterManager._run_stage("Animate", fn=...).
        """
        ...
