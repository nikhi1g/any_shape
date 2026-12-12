"""The project's own fields: name, root, gap, budget and the modules' settings.

    project                                       show them, one row each
    project budget=20 gap="..." root=design:wedge name=N settings.fab.rate_set=hobby
    project budget=- settings.app.idle_minutes=-  `-` clears a value
    project agents                                write or refresh AGENTS.md, which agents read first

A setting's value is read as JSON when it parses (numbers, true, lists), else as text. All the
changes of one command are one save, so one `undo` takes them back.

`agents` never overwrites an AGENTS.md a person changed: it writes AGENTS.anyshape.md beside it and
says so. It is a file, not a field, so `undo` leaves it.
"""
from __future__ import annotations

from . import record

import re

import json

from ..units import dollars

HELP = "show or change the project's name, root, gap, budget and settings"
KEYS = ("name", "root", "gap", "budget", "settings.SECTION.KEY")


def _flat(d, prefix: str = "settings") -> list:
    if not isinstance(d, dict):  # a hand edit left something else here: show it as it is
        return [(prefix, d)]
    out = []
    for k, v in d.items():
        if isinstance(v, dict) and v:
            out += _flat(v, f"{prefix}.{k}")
        else:
            out.append((f"{prefix}.{k}", v))
    return out


NAME = re.compile(r"[\w .-]{1,80}")


def run(argv, ctx) -> int:
    p = ctx.project
    if argv[:1] == ["agents"]:
        return agents(argv[1:], p, ctx)
    if not argv:
        ctx.row("project", name=p.name, root=p.root_ref, budget_usd=p.budget_usd, gap=p.data.get("gap") or None)
        for k, v in _flat(p.data.get("settings") or {}):
            ctx.row("setting", key=k, value=v)
        return 0
    if not isinstance(p.data.get("settings"), dict):
        p.data["settings"] = {}  # not an object, so no setting could be read from it; undo brings it back
    changed = []
    for a in argv:
        k, sep, v = a.partition("=")
        clear = v == "-"
        if not sep:
            return ctx.fail("usage", f"{a!r} is not KEY=VALUE", hint=f"keys: {', '.join(KEYS)}", status=2)
        if k in ("budget", "budget_usd"):
            try:
                val = None if clear else dollars(v)
            except ValueError:
                return ctx.fail("usage", f"the budget is a number of dollars, not {v!r}", status=2)
            if val is not None and val < 0:
                return ctx.fail("usage", "the budget is negative", status=2)
            p.data["budget_usd"] = val
            k = "budget_usd"
        elif k in ("name", "root", "gap"):
            if k == "root" and not clear and v != "scene" and ":" not in v:
                return ctx.fail("usage", f"root is scene or module:function, not {v!r}", status=2)
            # The name becomes file names under out/: a separator or '..' would write outside the project.
            if k == "name" and not clear and (not NAME.fullmatch(v) or v.strip(" .") == ""):
                return ctx.fail("usage", f"a project name is letters, digits, _ . - and spaces, not {v!r}",
                                hint="anyshape project name=parking_drone", status=2)
            p.data[k] = {"root": "scene"}.get(k, "") if clear else v
        elif k.startswith("settings.") and len(k.split(".")) >= 3 and all(k.split(".")):
            *parents, leaf = k.split(".")[1:]
            node = p.data.setdefault("settings", {})
            for part in parents:
                if not isinstance(node.get(part), dict):
                    if clear:
                        break
                    node[part] = {}
                node = node[part]
            else:
                if clear:
                    node.pop(leaf, None)
                else:
                    try:
                        node[leaf] = json.loads(v)
                    except ValueError:
                        node[leaf] = v
        else:
            import difflib
            near = difflib.get_close_matches(k, ["name", "root", "gap", "budget"], n=1)
            return ctx.fail("usage", f"no project field {k!r}",
                            hint=f"did you mean {near[0]}?" if near else f"keys: {', '.join(KEYS)}", status=2)
        changed.append(k)
    p.save(**record(ctx))
    ctx.reload()
    ctx.row("project", changed=changed)
    ctx.emit("scene", {})
    return 0


def agents(argv, p, ctx) -> int:
    from .new import write_agents
    if argv:
        return ctx.fail("usage", f"project agents takes no arguments, got {argv[0]!r}", status=2)
    r = write_agents(p.dir)
    if r["file"] is None:
        return ctx.fail("agents.kept", r["why"], hint="move one of them aside, then anyshape project agents")
    ctx.row("agents", **r)
    return 0
