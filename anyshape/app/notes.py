"""Notes pinned to geometry, human to agent and back: `notes.jsonl` in the project folder.

Append-only: each line is the whole note as it now stands, and the last line of an id wins, so a
reader never sees half a change and nothing is ever rewritten.
"""
from __future__ import annotations

import json
import os
import time
from typing import Any

FILE = "notes.jsonl"


def _path(project) -> str:
    return str(project.dir / FILE)


def _append(project, note: dict) -> None:
    line = (json.dumps(note, separators=(",", ":")) + "\n").encode()
    fd = os.open(_path(project), os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        # A writer killed mid-line must not swallow the next note and make its id reusable.
        end = os.fstat(fd).st_size
        if end and os.pread(fd, 1, end - 1) != b"\n":
            line = b"\n" + line
        if os.write(fd, line) != len(line):
            raise OSError("incomplete note write")
    finally:
        os.close(fd)


MAX_TEXT = 2000


def all_notes(project, bad: list | None = None) -> list[dict]:
    """Every note in the order it was first written, each as it now stands. Lines that are not a
    note (a torn last line after a crash, a hand edit) are left out; their numbers go in `bad`."""
    notes: dict[str, dict] = {}
    try:
        with open(_path(project), encoding="utf-8", errors="replace") as f:
            for i, ln in enumerate(f, 1):
                if not ln.strip():
                    continue
                try:
                    n = json.loads(ln)
                except ValueError:
                    n = None
                if not isinstance(n, dict) or n.get("id") in (None, ""):
                    if bad is not None:
                        bad.append(i)
                    continue
                n["id"] = str(n["id"])
                notes[n["id"]] = {**notes.get(n["id"], {}), **n}
    except FileNotFoundError:
        pass
    return [{"text": "", **n} for n in notes.values()]


def add(project, text: str, path: str = "", face: int | None = None, at: Any = None, by: str = "agent") -> dict:
    text = text.strip()
    if not text:
        raise ValueError("a note needs text")
    if len(text) > MAX_TEXT:  # every note list prints it whole, to people and agents alike
        raise ValueError(f"a note is at most {MAX_TEXT} characters; this one has {len(text)}")
    # Allocate and append under the same lock. Atomic appends alone can reuse an id.
    with project._lock():
        taken = {n["id"] for n in all_notes(project)}
        n = len(taken) + 1
        while f"n{n}" in taken:  # hand-edited ids may sit anywhere
            n += 1
        note = {"id": f"n{n}", "text": text, "path": path.strip("/"), "face": face, "at": at, "by": by,
                "t": time.strftime("%Y-%m-%dT%H:%M:%S")}
        note = {k: v for k, v in note.items() if v not in (None, "") or k == "path"}
        _append(project, note)
    return note


def resolve(project, note_id: str, by: str = "agent") -> dict | None:
    """Mark a note done. None when there is no such note."""
    with project._lock():
        for n in all_notes(project):
            if n["id"] == note_id:
                if n.get("resolved"):
                    return n
                done = {"id": note_id, "resolved": time.strftime("%Y-%m-%dT%H:%M:%S"), "resolved_by": by}
                _append(project, done)
                return {**n, **done}
    return None
