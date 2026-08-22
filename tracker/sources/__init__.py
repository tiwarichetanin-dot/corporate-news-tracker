"""Announcement sources (one module per exchange)."""

from __future__ import annotations

from tracker.config import Config
from tracker.sources.base import Source
from tracker.sources.bse import BSESource
from tracker.sources.nse import NSESource

_REGISTRY = {"nse": NSESource, "bse": BSESource}


def build_sources(config: Config) -> list[Source]:
    """Instantiate the sources named in the config, in config order."""
    return [_REGISTRY[name](config) for name in config.sources]


__all__ = ["Source", "NSESource", "BSESource", "build_sources"]
