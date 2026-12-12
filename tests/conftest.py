"""Fixtures every owner's tests may use.

    def test_x(make_project, run):
        proj = make_project({"design.py": SRC}, root="design:main")
        code, out, err = run(proj, "tree")
"""
from __future__ import annotations

import json
import os
import re
import textwrap
from pathlib import Path

import pytest

os.environ.setdefault("ANYSHAPE_NO_DAEMON", "1")


@pytest.fixture
def make_project(tmp_path):
    """Write a project folder and return its `anyshape.project.Project`.

    `files` maps a relative path to its text (dedented); `data` are `anyshape.json` fields.
    """
    def make(files: dict | None = None, name: str = "demo", **data):
        from anyshape.project import Project
        root = tmp_path / name
        root.mkdir(parents=True, exist_ok=True)
        for rel, text in (files or {}).items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(textwrap.dedent(text))
        proj = Project(root, {"name": name, **data})
        proj.save()
        return Project.load(root)
    return make


@pytest.fixture
def run():
    """Run a verb headless in this process: `run(project_or_dir, "tree", "--depth", "1")`.

    Returns (exit code, stdout lines, stderr lines). One host per test, so the in-process design
    cache behaves as it does for a sequence of commands.
    """
    from anyshape.context import Ctx, HeadlessHost
    host = HeadlessHost()

    def go(project, verb: str, *argv: str, json_mode: bool = False):
        import importlib
        out: list[str] = []
        err: list[str] = []
        where = str(getattr(project, "dir", project))
        ctx = Ctx(host, where, json_mode, out.append, err.append)
        mod = importlib.import_module(f"anyshape.commands.{verb}")
        code = mod.run(list(argv), ctx)
        return code, out, err
    return go


_KV = re.compile(r'([^\s=]+)=("(?:[^"\\]|\\.)*"|\S*)')


def rows(lines: list[str]) -> list[dict]:
    """Parse `head k=v ...` lines into dicts with `_` as the head. Quoted values are decoded;
    everything else stays text, as printed."""
    out = []
    for ln in lines:
        head, _, rest = ln.partition(" ")
        d = {"_": head}
        for k, v in _KV.findall(rest):
            d[k] = json.loads(v) if v.startswith('"') else v
        out.append(d)
    return out


@pytest.fixture
def parse():
    return rows


def here() -> Path:
    return Path(__file__).resolve().parent
