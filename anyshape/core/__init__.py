"""The evaluator: a project's code and opinions in, a `Design` out (docs/design.md section 3).

Importing this package loads nothing heavy; the kernel is imported inside part functions only.
"""
from __future__ import annotations

from typing import Any


def build(project: Any, provider: Any = None) -> Any:
    """Evaluate `project` (an `anyshape.project.Project`) into an `anyshape.model.Design`. With the
    setting build.limit_s, a design that runs past it is one finding, build.timeout (`core.limit`)."""
    from .evaluate import build as _build
    from .limit import build as limited
    return limited(_build, project, provider)


__all__ = ["build"]
