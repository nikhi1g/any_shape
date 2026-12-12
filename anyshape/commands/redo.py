"""Redo the change `undo` stepped back. Any new saved change clears what could be redone."""
from __future__ import annotations

HELP = "redo the change undo stepped back"


def run(argv, ctx) -> int:
    from .undo import step
    return step(ctx, argv, "redo")
