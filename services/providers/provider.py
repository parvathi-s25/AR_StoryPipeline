"""
provider.py

Defines two things:

1.  CharacterProvider — a bundle ABC that a single provider class must
    implement.  It inherits all three pipeline interfaces so that one object
    can be passed to CharacterManager as its generator, rigger, *and*
    animator simultaneously.  CharacterManager never knows which concrete
    provider is behind those arguments.

2.  ProviderRegistry — a runtime registry that maps provider names to
    CharacterProvider instances and tracks which one is currently active.

Provider isolation rule
-----------------------
No pipeline module (character_manager, scene_builder, orchestrator, etc.)
may import a concrete provider class.  All concrete providers are
registered here at startup via ``ProviderRegistry.register()`` and
retrieved via ``ProviderRegistry.get_active()``.  The rest of the pipeline
sees only the ``CharacterGenerator``, ``CharacterRigger``, and
``CharacterAnimator`` abstract types.

Wiring example (run_pipeline.py)
---------------------------------
::

    from services.providers import ProviderRegistry, StubProvider

    registry = (
        ProviderRegistry()
        .register(StubProvider())
        # TODO: Register MeshyProvider once implemented:
        # .register(MeshyProvider(api_key=os.environ["MESHY_API_KEY"]))
        .set_active("stub")
        # TODO: Switch active provider to "meshy" for production:
        # .set_active("meshy")
    )

    provider = registry.get_active()   # returns CharacterProvider

    pipeline = PipelineOrchestrator(
        scene_file=scene_file,
        generator=provider,   # satisfies CharacterGenerator
        rigger=provider,      # satisfies CharacterRigger
        animator=provider,    # satisfies CharacterAnimator
    )

Adding MeshyProvider
--------------------
::

    # services/providers/meshy_provider.py
    from pathlib import Path
    from typing import Any
    from services.providers.provider import CharacterProvider

    class MeshyProvider(CharacterProvider):

        def __init__(self, api_key: str) -> None:
            self._api_key = api_key

        @property
        def name(self) -> str:
            return "meshy"

        def generate(self, character_definition: dict[str, Any]) -> Path:
            # TODO: Implement — POST to Meshy text-to-3D, poll, download .glb
            ...

        def rig(self, model_path: Path) -> Path:
            # TODO: Implement — POST to Meshy rigging API, poll, download .glb
            ...

        def animate(self, model_path: Path, animation: str) -> Path:
            # TODO: Implement — POST to Meshy animation API, poll, download .glb
            ...
"""

from __future__ import annotations

import logging
from abc import abstractmethod
from typing import Any

from services.character_service import (
    CharacterAnimator,
    CharacterGenerator,
    CharacterRigger,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Bundle interface
# ---------------------------------------------------------------------------


class CharacterProvider(CharacterGenerator, CharacterRigger, CharacterAnimator):
    """
    A single ABC that bundles the three character-processing stage contracts.

    Subclass this to implement a new provider.  The three methods
    ``generate``, ``rig``, and ``animate`` are inherited from the existing
    pipeline interfaces; they must be implemented by every concrete provider.

    Because ``CharacterProvider`` satisfies ``CharacterGenerator``,
    ``CharacterRigger``, and ``CharacterAnimator`` simultaneously, the
    orchestrator can pass one provider instance for all three roles while
    ``CharacterManager`` remains completely unaware of the bundling.

    Type contract
    -------------
    - ``generate(character_definition: dict[str, Any]) -> Path``
    - ``rig(model_path: Path) -> Path``
    - ``animate(model_path: Path, animation: str) -> Path``

    Every method returns a ``Path``.  ``CharacterManager._run_stage`` wraps
    each call and converts the result into a ``TaskResult`` — providers are
    not responsible for timing or error wrapping.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """
        Unique, lowercase identifier for this provider (e.g. ``"meshy"``).

        Used as the registry key.  Must be stable — changing it after
        registration breaks ``set_active`` calls that reference the old name.
        """
        ...

    # generate / rig / animate are inherited as abstract from the three
    # parent ABCs; they do not need to be re-declared here.


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


class ProviderRegistry:
    """
    Runtime registry that maps provider names to :class:`CharacterProvider`
    instances and tracks which one is currently active.

    The registry is the only place in the codebase that knows about concrete
    providers.  Everything downstream (CharacterManager, SceneBuilder,
    PipelineOrchestrator) depends only on the abstract interfaces.

    Usage::

        registry = (
            ProviderRegistry()
            .register(StubProvider())
            .set_active("stub")
        )

        provider = registry.get_active()

    Both :meth:`register` and :meth:`set_active` return ``self`` so calls can
    be chained.
    """

    def __init__(self) -> None:
        self._providers: dict[str, CharacterProvider] = {}
        self._active_name: str | None = None

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    def register(self, provider: CharacterProvider) -> ProviderRegistry:
        """Add *provider* to the registry under ``provider.name``.

        Registering a name that already exists overwrites the previous entry
        and emits a warning — this is intentional so tests can swap providers
        without rebuilding the registry.

        Args:
            provider: A concrete :class:`CharacterProvider` instance.

        Returns:
            ``self`` — enables fluent chaining.
        """
        if provider.name in self._providers:
            logger.warning(
                "Provider '%s' is already registered — overwriting.",
                provider.name,
            )

        self._providers[provider.name] = provider
        logger.info("Registered provider: '%s'", provider.name)
        return self

    def unregister(self, name: str) -> ProviderRegistry:
        """Remove the provider registered under *name*.

        If *name* is currently active the active selection is cleared so
        that a subsequent :meth:`get_active` call fails loudly rather than
        returning a removed provider.

        Args:
            name: The :attr:`CharacterProvider.name` to remove.

        Returns:
            ``self`` — enables fluent chaining.

        Raises:
            KeyError: *name* is not registered.
        """
        if name not in self._providers:
            raise KeyError(
                f"Cannot unregister '{name}': not registered. "
                f"Available: {self.list_providers()}"
            )

        del self._providers[name]
        logger.info("Unregistered provider: '%s'", name)

        if self._active_name == name:
            self._active_name = None
            logger.warning(
                "Active provider '%s' was unregistered — no active provider is set.",
                name,
            )

        return self

    # ------------------------------------------------------------------
    # Active provider
    # ------------------------------------------------------------------

    def set_active(self, name: str) -> ProviderRegistry:
        """Mark *name* as the provider returned by :meth:`get_active`.

        Args:
            name: The :attr:`CharacterProvider.name` to activate.

        Returns:
            ``self`` — enables fluent chaining.

        Raises:
            KeyError: *name* has not been registered.
        """
        if name not in self._providers:
            raise KeyError(
                f"Cannot activate '{name}': not registered. "
                f"Available: {self.list_providers()}"
            )

        self._active_name = name
        logger.info("Active provider set to: '%s'", name)
        return self

    def get_active(self) -> CharacterProvider:
        """
        Return the currently active :class:`CharacterProvider`.

        The returned object satisfies ``CharacterGenerator``,
        ``CharacterRigger``, and ``CharacterAnimator`` simultaneously and is
        passed to ``PipelineOrchestrator`` as all three constructor arguments.

        # TODO: When MeshyProvider is registered and set as active, this
        #   method returns it.  No other change is needed in any pipeline
        #   module — all provider dispatch happens through this single point.

        Raises:
            RuntimeError: No provider has been set as active yet.
        """
        if self._active_name is None:
            raise RuntimeError(
                "No active provider has been set. "
                "Call set_active() before get_active()."
            )

        return self._providers[self._active_name]

    # ------------------------------------------------------------------
    # Introspection
    # ------------------------------------------------------------------

    def list_providers(self) -> list[str]:
        """Return the names of all registered providers in insertion order."""
        return list(self._providers.keys())

    def active_name(self) -> str | None:
        """Return the name of the active provider, or ``None`` if unset."""
        return self._active_name

    def is_registered(self, name: str) -> bool:
        """Return ``True`` if *name* is registered."""
        return name in self._providers

    def __repr__(self) -> str:
        return (
            f"ProviderRegistry("
            f"providers={self.list_providers()!r}, "
            f"active={self._active_name!r})"
        )
