"""
services/providers

Public surface of the provider sub-package.

Import from here rather than from individual modules so that internal
reorganisation never breaks call-sites:

    from services.providers import CharacterProvider, ProviderRegistry
    from services.providers import StubProvider
"""

from services.providers.provider import CharacterProvider, ProviderRegistry
from services.providers.stub_provider import StubProvider

__all__ = [
    "CharacterProvider",
    "ProviderRegistry",
    "StubProvider",
]
