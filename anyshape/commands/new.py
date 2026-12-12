"""Create a design project: `anyshape.json`, `.gitignore`, and for code templates `design.py`.

Templates: `scene` (the default) is an empty assembly built by hand with `shape`, `add` and
`place`, no code; `part` is one parametric part; `assembly` is two parts on a joint;
`drone`, `car`, `arm`, `board`, `plane` and `robot` copy a finished example's design.py and
anyshape.json (`new --list` shows them all). The root function is named after the folder (`new doorstop --from part` makes `design:doorstop`).
NAME is a folder, made relative to the current directory or to -C DIR.
Every project gets an AGENTS.md, so any agent opened in the folder can drive it at once; when the
folder already has one a person wrote, it is kept and AGENTS.anyshape.md is written beside it.

`--prompt TEXT` starts from the request in words, with no model: the template its first naming
word picks (`--from` wins), the text as the gap, the budget from a dollar amount (`--budget` wins),
one failing @requirement stub in design.py per quantity with a unit and per promise in words (does not
tip or slide, holds, carries, reaches, fits), then the next five commands.
"""
from __future__ import annotations

import hashlib
import keyword
import os
import re
import shlex
from pathlib import Path

from ..units import dollars

HELP = "create a project folder"

GITIGNORE = ".anyshape/\nout/\n__pycache__/\n"

# What an agent opened in a project folder reads first. Under 160 words, no vendor or tool names.
AGENTS = """\
# Working in this folder

This folder is an Any Shape design project: a prompt and a budget in, real hardware out. Drive it
with the `anyshape` command from here; a person may have the same project open in a window.

- `anyshape guide --short` lists every command; `anyshape guide` teaches them.
- `anyshape project` shows the name, the problem and the budget.

## Loop

1. Change the design: edit `design.py`, or use `anyshape set`, `add`, `place` or `shape`.
2. `anyshape build`, then `check`, `bom`, `draw`, `export`, `make` and `report`.

Every output goes to `out/`.

## Rules

- Never hand-edit `anyshape.json` while the window is open: use the commands.
- Every number from the world carries its kind (measured, computed, datasheet or estimate) and its
  source.
- Buy nothing and contact no supplier: a person buys from the list.
"""
AGENTS_FILES = ("AGENTS.md", "AGENTS.anyshape.md")  # the second only when a person changed the first
# The last line holds a digest of the text above it: a file whose digest still matches is ours to
# refresh; any other file is a person's and is never overwritten.
STAMP = re.compile(r"\n<!-- anyshape agents ([0-9a-f]{12}) -->\n?\Z")


def _digest(body: str) -> str:
    return hashlib.sha256(body.encode()).hexdigest()[:12]


def agents_text() -> str:
    return f"{AGENTS}\n<!-- anyshape agents {_digest(AGENTS)} -->\n"


def agents_kind(f: Path) -> str:
    """`missing`, `current` (ours, as written today), `stale` (ours, an older text) or `person`."""
    if f.is_symlink():
        return "person"
    try:
        s = f.read_text(errors="replace").replace("\r\n", "\n")
    except FileNotFoundError:
        return "missing"
    except OSError:  # a folder by that name, or unreadable: not ours to touch
        return "person"
    m = STAMP.search(s)
    if not m or _digest(s[:m.start()]) != m.group(1):
        return "person"
    return "current" if s == agents_text() else "stale"


def write_agents(d: Path) -> dict:
    """Write or refresh the agents' file in folder `d`: AGENTS.md, or AGENTS.anyshape.md beside it when
    a person changed AGENTS.md. Returns the `agents` row: file, action, and why when not AGENTS.md."""
    for name in AGENTS_FILES:
        f = d / name
        kind = agents_kind(f)
        if kind == "person":
            continue
        if kind != "current":
            f.write_text(agents_text())
        why = None if name == AGENTS_FILES[0] else \
            "AGENTS.md was changed by a person and is kept; add a line to it: Read AGENTS.anyshape.md"
        return dict(file=name, action={"missing": "written", "stale": "refreshed"}.get(kind, "unchanged"), why=why)
    return dict(file=None, action="kept",
                why="AGENTS.md and AGENTS.anyshape.md were both changed by a person; neither was overwritten")

PART = '''"""{name}: one part. Change it with `anyshape set width=80`, or edit this file."""
from anyshape import P, part


@part(material="PETG", process="fdm")
def {func}(width=P(60.0, 10, 400, "mm"), depth=P(40.0, 10, 400, "mm"), height=P(20.0, 2, 200, "mm"),
         hole=P(6.0, 0, 50, "mm", "through hole diameter; 0 for none")):
    "A block with a through hole."
    from build123d import Box, Cylinder, Pos
    body = Box(width, depth, height)
    if hole > 0:
        body -= Cylinder(hole / 2, height)
    return body, {{"top": Pos(0, 0, height / 2), "bottom": Pos(0, 0, -height / 2)}}
'''

ASSEMBLY = '''"""{name}: two parts on a joint. `anyshape pose arm=45` turns the arm."""
from anyshape import Assembly, P, assembly, part, revolute


@part(material="PETG", process="fdm")
def base(diameter=P(120.0, 40, 400, "mm"), thickness=P(10.0, 3, 50, "mm")):
    "A disc with a socket on top."
    from build123d import Cylinder, Pos
    return Cylinder(diameter / 2, thickness), {{"socket": Pos(0, 0, thickness / 2)}}


@part(material="PETG", process="fdm")
def arm(length=P(150.0, 20, 600, "mm"), width=P(20.0, 5, 100, "mm")):
    "A bar standing on its foot."
    from build123d import Box, Pos
    return Box(width, width, length), {{"foot": Pos(0, 0, -length / 2), "tip": Pos(0, 0, length / 2)}}


@assembly
def {func}(height=P(150.0, 20, 600, "mm")):
    "A base and an arm that turns on it."
    a = Assembly()
    b = a.add("base", base())
    a.add("arm", arm(length=height), at=b["socket"], port="foot", joint=revolute(-90, 90))
    return a
'''

TEMPLATES = {"scene": None, "part": PART, "assembly": ASSEMBLY}
EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
# Starting points copied from finished examples: design.py and anyshape.json, renamed.
STARTS = {"drone": ("parking_drone", "a 250 g quadcopter with a camera"),
          "car": ("rc_car", "a 1:18 radio car, rear drive, front steering, camera"),
          "arm": ("arm_chain", "a serial robot arm of any number of joints"),
          "board": ("sensor_board", "a 40 x 30 mm circuit board in a printed case"),
          "plane": ("glider", "an 800 mm fixed-wing plane, foam wing, one motor"),
          "robot": ("butter_robot", "a table robot that drives, carries a dish and has a camera")}
LIST = {"scene": "an empty assembly built by hand, no code", "part": "one parametric part",
        "assembly": "two parts on a joint", **{k: v[1] for k, v in STARTS.items()}}
TAKEN = {"base", "arm", "P", "part", "assembly", "Assembly", "revolute"}


def func_name(folder: str) -> str:
    """The root function's name: the folder as a Python name, or `main` when it cannot be one."""
    f = re.sub(r"\W+", "_", folder).strip("_").lower()
    if not f or not f.isidentifier() or keyword.iskeyword(f) or f in TAKEN:
        return "main"
    return f


USAGE = "new NAME [--from TEMPLATE] [--prompt TEXT] [--budget USD] [--gap TEXT] | --list"


def run(argv, ctx) -> int:
    from ..cli import parser
    p = parser("new")
    p.add_argument("name", nargs="?")
    p.add_argument("--list", action="store_true")
    p.add_argument("--from", dest="template")
    p.add_argument("--budget", type=dollars)
    p.add_argument("--gap", default="")
    p.add_argument("--prompt", default="")
    try:
        a = p.parse_args(argv)
    except ValueError as e:
        return ctx.fail("usage", str(e), hint=USAGE, status=2)
    if a.list:
        for k, v in LIST.items():
            ctx.row("template", name=k, about=v, example=STARTS[k][0] if k in STARTS else None)
        return 0
    if not a.name:
        return ctx.fail("usage", "NAME is required", hint="new NAME [--from TEMPLATE], or new --list", status=2)
    brief, why = None, {}
    if a.prompt.strip():
        from ..prompting import read
        brief = read(a.prompt)
        why = {"because": a.template is None and brief.because or None,
               "budget_from": a.budget is None and brief.budget_usd is not None and "prompt" or None}
        a.gap = a.gap or " ".join(a.prompt.split())
        a.template = a.template or brief.template
        a.budget = brief.budget_usd if a.budget is None else a.budget
    a.template = a.template or "scene"
    if a.template not in STARTS and a.template not in TEMPLATES:
        return ctx.fail("usage", f"no template {a.template!r}", hint=f"one of {', '.join(LIST)}", status=2)
    if a.budget is not None and a.budget < 0:
        return ctx.fail("usage", "the budget is negative", status=2)
    base = Path(getattr(ctx, "_project_dir", None) or os.getcwd())
    d = (base / os.path.expanduser(a.name)).resolve()
    # Serialize the existence checks and creation of both files. The nested save takes its own lock.
    from ..project import Project
    with Project(d)._lock("new.lock"):
        made = _start(a, d, ctx) if a.template in STARTS else _template(a, d, ctx)
    if made is None:
        return 1
    rel = os.path.relpath(d, os.getcwd())
    rel = rel if not rel.startswith("..") else str(d)
    ctx.row("new", dir=rel, template=a.template, root=made, budget_usd=a.budget, **why)
    if brief is not None:
        made = _stubs(d, brief, ctx)
        for k, (cmd, what) in enumerate(_next(rel, a.template, made), 1):
            ctx.row("next", step=k, cmd=cmd, why=what)
    return _agents(d, ctx)


def _agents(d: Path, ctx) -> int:
    """The new project's AGENTS.md; a row only when a person's file there kept it from being written."""
    r = write_agents(d)
    if r["why"]:
        ctx.row("agents", **r)
    return 0


def _template(a, d: Path, ctx) -> str | None:
    """A scene, part or assembly project in `d`; its root, or None after a failure row."""
    from ..project import FILE, Project
    if (d / FILE).exists():
        ctx.fail("new.exists", f"{d / FILE} already exists", hint="anyshape -C DIR status")
        return None
    src = TEMPLATES[a.template]
    if (src or a.prompt.strip()) and (d / "design.py").exists():
        ctx.fail("new.exists", f"{d / 'design.py'} already exists", hint="pick another NAME")
        return None
    d.mkdir(parents=True, exist_ok=True)
    name = d.name
    func = func_name(name)
    if src:
        (d / "design.py").write_text(src.format(name=name, func=func))
    if not (d / ".gitignore").exists():
        (d / ".gitignore").write_text(GITIGNORE)
    root = f"design:{func}" if src else "scene"
    Project(d, {"name": name, "root": root, "gap": a.gap, "budget_usd": a.budget}).save()
    return root


def _start(a, d: Path, ctx) -> str | None:
    """A copy of a finished example's design in `d`; its root, or None after a failure row."""
    import json
    from ..project import FILE, Project
    ex = EXAMPLES / STARTS[a.template][0]
    for f in (FILE, "design.py"):
        if (d / f).exists():
            ctx.fail("new.exists", f"{d / f} already exists", hint="pick another NAME")
            return None
    data = json.loads((ex / FILE).read_text())
    data.update(name=d.name, gap=a.gap, budget_usd=a.budget)
    src = (ex / "design.py").read_text()
    mod, _, was = data["root"].partition(":")
    func = func_name(d.name)
    # The root takes the project's name unless that name is already a word in the design.
    if was and func != was and not re.search(rf"\b{func}\b", src):
        # its definition and calls, and the root passed as an argument: @controller(butter_robot)
        src = re.sub(rf"\b{was}\b(?=\s*\()|(?<=\(){was}\b(?=\s*[,)])", func, src)
        data["root"] = f"{mod}:{func}"
    d.mkdir(parents=True, exist_ok=True)
    (d / "design.py").write_text(src)
    if not (d / ".gitignore").exists():
        (d / ".gitignore").write_text(GITIGNORE)
    Project(d, data).save()
    return data["root"]


STUBS_HEAD = ("# Requirements read from the request by `anyshape new --prompt`: each fails until it is\n"
              "# filled in, so nothing the request asks for passes unchecked.\n")


def _stubs(d: Path, brief, ctx) -> int:
    """Appends one failing @requirement per quantity and per need of the request to design.py (made for a
    scene); returns how many."""
    from ..prompting import need_stubs, stubs
    f = d / "design.py"
    src = f.read_text() if f.exists() else f"{d.name + ': the requirements of the request, the scene built by hand.'!r}\n"
    taken = set(re.findall(r"\b[A-Za-z_]\w*\b", src))
    code, names = stubs(brief.quantities, taken, brief.budget_text, src)
    more, needs = need_stubs(brief.needs, taken | set(names))
    if not names and not needs:
        return 0
    body = "\n\n".join(x for x in (code, more) if x)
    f.write_text(f"{src.rstrip()}\n\n\n{STUBS_HEAD}from anyshape import requirement  # noqa: E402\n\n\n{body}")
    for n, q in zip(names, brief.quantities):
        ctx.row("stub", name=n, value=q.value, unit=q.unit, sense=q.sense or None, text=q.text)
    for (n, blanks), q in zip(needs, brief.needs):
        ctx.row("stub", name=n, about=q.about, fill=",".join(blanks), text=q.text)
    return len(names) + len(needs)


def _next(rel: str, template: str, stubs: int) -> list[tuple[str, str]]:
    """The five commands a driving agent runs next on a new project."""
    c = f"anyshape -C {shlex.quote(rel)}"
    first = (f"{c} check", "what holds and what does not, before any change" if not stubs else
             "1 stub in design.py fails until it is filled in" if stubs == 1 else
             f"{stubs} stubs in design.py fail until they are filled in")
    if template in STARTS or TEMPLATES.get(template):
        return [first, (f"{c} tree", "the parts, their mass and cost"),
                (f"{c} render --view iso", "a picture in out/renders/ to read"),
                (f"{c} bom", "the bill against the budget"),
                (f"{c} report", "when check has 0 errors: out/report.html, .md and .pdf")]
    return [first, (f"{c} shape new body", "a first part, made by hand; `shape ops` lists every op"),
            (f"{c} shape add body box size=100,60,40", "its first solid, in mm"),
            (f"{c} add '' body shape:body", "the part placed in the scene"),
            (f"{c} render --view iso", "a picture in out/renders/ to read")]
