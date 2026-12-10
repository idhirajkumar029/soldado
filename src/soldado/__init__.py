"""Soldado: an open, enterprise-owned data layer for AI activity.

Turns raw AI interaction logs into a layered, provenance-tracked graph, and serves each
consumer only the slice it needs.
"""

__version__ = "0.5.0a1"

from soldado.engine import BuildResult, Engine  # noqa: E402

__all__ = ["BuildResult", "Engine", "__version__"]
