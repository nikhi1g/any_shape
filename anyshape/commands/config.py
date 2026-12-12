"""anyshape config save|load|rm NAME | list: named variants of the design."""
from __future__ import annotations

import json
import re

from . import changed, findings_at
from ..project import ProjectError

HELP = "named variants: config save|load|rm NAME, config list"
USAGE = "anyshape config save NAME | load NAME | rm NAME | list"
FIELDS = ("set", "swap", "pose", "place", "shapes", "add")  # shapes and add: a hand-built design itself


def run(argv: list, ctx) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        if argv:
            ctx.text(f"{USAGE}\n{HELP}")
            return 0
        argv = ["list"]
    verb, rest = argv[0], argv[1:]
    try:
        data = ctx.project.data
    except ProjectError as e:
        return ctx.fail(e.code, str(e), hint=e.hint)
    configs = data.setdefault("configs", {})
    if not isinstance(configs, dict):
        return ctx.fail("bad_project", f"configs in anyshape.json is a {type(configs).__name__}, not an object",
                        hint="fix configs in anyshape.json by hand")
    if verb == "list":
        if rest:
            return ctx.fail("usage", "config list takes no arguments", hint=USAGE, status=2)
        now = {f: data.get(f) or {} for f in FIELDS}
        for name, c in configs.items():
            ctx.row("config", name=name, **{f: len(c.get(f) or {}) for f in FIELDS if f in c},
                    current=True if all((c.get(f) or {}) == now[f] for f in FIELDS if f in c) else None)
        return 0
    if verb not in ("save", "load", "rm") or len(rest) != 1:
        return ctx.fail("usage", f"config {' '.join(argv)}", hint=USAGE, status=2)
    name = rest[0]
    if verb == "save" and not re.fullmatch(r"[A-Za-z0-9_\-]+", name):
        return ctx.fail("usage", f"config name {name!r}: letters, digits, _ and - only", hint=USAGE, status=2)
    if verb == "save":
        configs[name] = json.loads(json.dumps({f: data.get(f) or {} for f in FIELDS}))
    elif name not in configs:
        return ctx.fail("no_config", f"no config {name!r}", hint=f"configs: {', '.join(configs) or 'none'}")
    elif verb == "rm":
        configs.pop(name)
    else:
        for f in FIELDS:  # a field the config lacks (saved before it was kept) stays as it is
            if f in configs[name]:
                data[f] = json.loads(json.dumps(configs[name][f] or {}))
    d = changed(ctx)
    ctx.row("config", name=name, **{verb: True}, rev=d.rev if verb == "load" else None)
    return 1 if verb == "load" and findings_at(ctx, d, [""]) else 0
