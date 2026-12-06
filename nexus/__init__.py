"""NEXUS AI - open-source intelligence orchestration infrastructure."""

from nexus.version import __version__

__all__ = ["__version__", "NexusClient"]


def __getattr__(name: str):
    if name == "NexusClient":
        from nexus.sdk.client import NexusClient

        return NexusClient
    raise AttributeError(name)
