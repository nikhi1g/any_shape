"""R22: rebuilding an edited design does not keep the old design modules, or their shapes, alive."""
from __future__ import annotations

import gc
import shutil
import types
from pathlib import Path

import psutil

from anyshape.core import build
from anyshape.project import Project

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "doorstop"


def _live(file: Path) -> int:
    """Live modules run from `file`, counted as module objects and as namespaces (a function's
    __globals__ outlives its module object)."""
    gc.collect()
    f = {str(file), str(file.resolve())}  # a temporary directory may sit behind a symlink
    mods = sum(1 for o in gc.get_objects()
               if isinstance(o, types.ModuleType) and getattr(o, "__file__", None) in f)
    spaces = sum(1 for o in gc.get_objects()
                 if type(o) is dict and o.get("__file__") in f and "__builtins__" in o)
    return max(mods, spaces)


def test_rebuilds_keep_one_design_module_and_flat_memory(tmp_path):
    root = tmp_path / "doorstop"
    shutil.copytree(EXAMPLE, root, ignore=shutil.ignore_patterns(".anyshape", "out"))
    src = root / "design.py"
    text = src.read_text(encoding="utf-8")
    proc = psutil.Process()
    rss, design, counts = [], None, []
    for i in range(200):
        src.write_text(f"{text}\n# edit {i}\n", encoding="utf-8")  # touched: the module runs again
        design = build(Project.load(root))
        assert not [f for f in design.findings if f.severity == "error"], design.findings
        if i % 20 == 19:
            counts.append(_live(src))
        rss.append(proc.memory_info().rss)
    assert max(counts) <= 1, counts
    grew = (rss[-1] - rss[99]) / 2**20
    assert grew < 5, f"RSS grew {grew:.1f} MB over the last 100 rebuilds"
