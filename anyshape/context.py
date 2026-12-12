"""What a command receives.

Every verb is `run(argv, ctx) -> int` in `anyshape/commands/<verb>.py`. It reads the project and
the evaluated design from `ctx`, writes records with `ctx.row`, and returns an exit code:
0 done, 1 the design has errors or the command failed, 2 the command line was wrong.

The same function runs in two hosts: headless (this process, for tests and `--no-daemon`) and
the daemon (the long-lived application, kernel warm, window attached).
"""
from __future__ import annotations

import json
import sys
from typing import Any, Callable

from .model import Design, line
from .project import Project, ProjectError


class Host:
    """Where commands run. The daemon subclasses this in `anyshape/app/daemon.py`."""

    def design(self, project: Project) -> Design:
        raise NotImplementedError

    def emit(self, event: str, data: dict) -> None:
        """Tell every open window something (see docs/design.md, events). No window: no-op."""

    def ask_ui(self, what: str, data: dict | None = None, timeout: float = 5.0) -> dict | None:
        """Ask an open window for something only it knows (selection, screenshot). None without one."""
        return None


class HeadlessHost(Host):
    """Builds in this process and remembers the last design per project while nothing changed."""

    def __init__(self) -> None:
        self._last: dict = {}  # project dir -> (stamp, Design); one entry per project, so bounded

    def design(self, project: Project) -> Design:
        stamp = project.stamp()
        hit = self._last.get(project.dir)
        if hit and hit[0] == stamp:
            return hit[1]
        from .core import build
        design = build(project)
        self._last[project.dir] = (stamp, design)
        return design


class Ctx:
    def __init__(self, host: Host | None = None, project_dir: str | None = None, json_mode: bool = False,
                 out: Callable[[str], None] | None = None, err: Callable[[str], None] | None = None):
        self.host = host or HeadlessHost()
        self.json = json_mode
        self._project_dir = project_dir
        self._project: Project | None = None
        self._out = out or (lambda s: print(s, file=sys.stdout))
        self._err = err or (lambda s: print(s, file=sys.stderr))

    # -- inputs --------------------------------------------------------------------------
    @property
    def project(self) -> Project:
        """The project for this command. Raises ProjectError when there is none."""
        if self._project is None:
            self._project = Project.find(self._project_dir)
        return self._project

    def reload(self) -> Project:
        """Read the project file again, after this command changed it."""
        self._project = Project.load(self.project.dir)
        return self._project

    def design(self) -> Design:
        """The evaluated design, built now if anything changed since the last build."""
        return self.host.design(self.project)

    # -- outputs -------------------------------------------------------------------------
    def row(self, head: str, /, **kv: Any) -> None:  # `/`: a key named head (a port) is a key
        """One record. Text: `head k=v k=v`. With --json: one JSON object per line, `_` is the head."""
        if self.json:
            self._out(json.dumps({"_": head, **{k: v for k, v in kv.items() if v is not None}},
                                 separators=(",", ":"), default=str))
        else:
            self._out(line(head, **kv))

    def text(self, s: str) -> None:
        """Free text for people (guides, help). With --json it is a `text` record."""
        if self.json:
            self._out(json.dumps({"_": "text", "text": s}))
        else:
            self._out(s)

    def fail(self, code: str, msg: str, hint: str = "", status: int = 1) -> int:
        """Report an error on stderr and return the exit status: `return ctx.fail("no_node", ...)`."""
        self._err(line("error", code=code, msg=msg, hint=hint or None))
        return status

    def emit(self, event: str, data: dict | None = None) -> None:
        self.host.emit(event, data or {})

    def ask_ui(self, what: str, data: dict | None = None, timeout: float = 5.0) -> dict | None:
        return self.host.ask_ui(what, data, timeout)


__all__ = ["Ctx", "Host", "HeadlessHost", "Project", "ProjectError"]
