"""SpecPlane specification graph kernel and CLI."""

from __future__ import annotations

if __package__:
    from .telemetry import VERSION
else:
    from telemetry import VERSION  # type: ignore[no-redef]

__all__ = ["VERSION"]
