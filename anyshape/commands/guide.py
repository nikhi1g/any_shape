"""The agent's guide: how to drive Any Shape from a terminal in few tokens."""
from __future__ import annotations

HELP = "the agent's guide; --short: the verbs only; look|change|check|make|person: one section"

GUIDE = """\
Any Shape: a prompt and a budget in, real hardware out. You drive it with `anyshape VERB`;
a person sees the same project in a window and may change it by hand. Both edit one folder.

OUTPUT  one record per line, `head key=value ...`; --json gives one JSON object per line.
        Errors go to stderr as `error code=... msg=... hint=...`; follow the hint.
        Exit 0 done, 1 failed or the design has errors, 2 usage.
UNITS   mm, g, degrees, N, MPa, USD. +Z is up. Paths: "" is the root, "arm/forearm" a child.
FLAGS   anyshape [-C DIR] [--json] [--no-daemon] VERB ...; anyshape VERB --help for arguments.
        anyshape batch < steps.txt runs one command per line in one call (fewest round trips);
        --watch VERB runs it again whenever the design changes; --completion zsh|bash.

START
  anyshape new NAME --prompt "the request, in their words" [--budget USD]   template, gap and budget
                                         from the words, a failing requirement per number or promise
  anyshape new NAME --from part|assembly|scene --budget USD --gap "the problem, in their words"
  cd NAME, then write design.py (code) or build by hand (scene: shape, add, place)
  anyshape open                          the window for the person; --sheet adds the report
  anyshape project budget=USD gap=TEXT root=design:NAME settings.fab.rate_set=hobby   change them later

A DESIGN IS PYTHON (design.py; more files beside it may import each other)
  from anyshape import *
  @part(material="PETG", process="fdm")
  def plate(w=P(80, 20, 300, "mm"), t=4.0):           # every parameter has a default; P adds a range
      from build123d import Box, Pos                   # the kernel is imported inside the function
      return Box(w, w, t), {"top": Pos(0, 0, t / 2), "bottom": Pos(0, 0, -t / 2)}  # shape, ports
  @assembly
  def main(w=120.0):
      a = Assembly()
      b = a.add("base", plate(w=w))
      a.add("lid", plate(), at=b["top"], port="bottom", joint=slider(0, 50))  # lid's bottom on base's top
      a.add("motor", buy("gearmotor", size=(37, 37, 60), mass_g=220, price=18.5), at=(0, 0, 30))
      a.add("roll", ref("paper_towel_roll"), at=(200, 0, 0))  # a real-world object: fit, physics, no cost
      return a
  @requirement
  def holds_a_roll(design): ...                        # True, False, a message, or Findings
  Joints: fixed(), revolute(lo, hi), continuous(), slider(lo, hi); motion is about or along Z.
  An actuated joint: revolute(-90, 90, effort=2.5, velocity=60): N*m and deg/s (N and mm/s on a slider).
  @reference def cart(...) models a real-world object in code, like ref(KEY): fit and physics, no cost.
  Features: from anyshape.lib.features import holes, grid, counterbore, heat_set_boss, ...; a cutter's
  top is at Z=0, so plate - Pos(x, y, top) * counterbore("M3", 6) cuts down from the face at `top`.
  In a requirement: design.node(P).props, design.world_shape(P), and the physics helpers, such as
  tipping(design, slope_deg=8) from anyshape.sim.statics.
  A library part by its key: buy("tt_motor"); anyshape lib QUERY finds keys, lib KEY shows its pins.
  Turned: at=Location((70, 0, 20), (0, 20, 0)), degrees, after `from build123d import Location`.
  Keywords of add land in meta: fit="press" (a press fit, not a clash), contact=True (touches by design).
  Pins: a.wire("pack.out", "motor_l.mplus") joins two pins, each `child.pin`; wire check checks them.
  Keep-out: a.add("hand", ref("hand", size=(90, 40, 120)), keepout=True) is space no part may enter.
  A 400 joint arm is a for loop. The root definition is `root` in anyshape.json (design:NAME after new).

LOOK
  anyshape build                         evaluate; one line per part built, findings, timing
  anyshape tree [PATH] [--depth N]       path kind definition mass cost
  anyshape show PATH                     params with ranges, ports, joint, material, props
  anyshape measure [A] [B]               size, volume, mass, centre of mass; with B: distance; no A: root
                  [--face N] [--edge N] [--section z=10]   one face or edge, or the cut at a plane
                  [--features]           holes, planes, stock, sheet thickness, read from the faces
  anyshape render [PATH] --view iso      a picture in out/renders/; read it to see the design
                  --explode 1 --labels (parts lifted off what they stand on, named); --section y
  anyshape status                        the project and its application process
  anyshape doctor                        the outside tools: found or missing, how to install each

CHANGE (each is saved in anyshape.json, one undo step, any level of the tree)
  anyshape set arm/forearm.length=240 height=300     unset PATH.PARAM removes an opinion
  anyshape swap PATH module:function|KEY|--clear     replace what a node is
  anyshape pose arm/elbow=45 | --reset               move joints
  anyshape undo | redo
  anyshape config save|load|rm NAME | list           named variants
  anyshape diff A [B]                                what changed: A, B configs or @N (N saves ago)
  By hand, no code:  shape new NAME; shape add NAME box size=40,20,5; shape add NAME cylinder d=5
  h=12 hole=true; shape add NAME hole size=M3 kind=clearance|counterbore|countersink|tap|insert
  pos=x,y,z; add PARENT NAME shape:NAME pos=0,0,10; place PATH pos=x,y,z rot=rx,ry,rz; remove PATH;
  duplicate PATH [pos=x,y,z]; drop PATH (to the ground); mirror PATH x; align A B x=mid z=min [to=B];
  import FILE.step|.stl [to=none: a shape only, for swap]; shape set NAME hole=true: a hole, no mass or bill;
  group A B [name=G] joins hand shapes and cuts the holes out; ungroup G undoes it; lock PATH | unlock PATH.
  shape ops lists every op and key; shape show NAME gives the ops in the words shape edit takes
  (a failing op: error code=direct.op, by its id); shape code NAME prints the @part for code.

CHECK (a claim is true only when a check that ran says so)
  anyshape check [--only NAME,...] [--all] | --list | --explain CODE   --all adds the info rows; the checks:
        build params mass requirements joints clash clearance budget sourcing printability dfm stability
        electrical; only when named, motion: --only motion sweeps every joint through its range
  anyshape calc NAME k=v | --list        engineering formulas, with sources
  anyshape sim list|joints|edge|sweep|reach|ik|settle|drive|run|drop|motors|tipping|fea|urdf|mjcf
  anyshape wire list|check|diagram|pins|kicad|harness [--csv]|board   nets, voltages, the power budget

MAKE AND BUY (nothing is bought: a person buys from the list)
  anyshape bom [PATH] [--csv] [--cut]    every item, cost against the budget; --cut: bars cut from stock
  anyshape source add KEY --supplier S --price X --url U --date D --kind listing [--pn P --pack N]
                                         --kind listing when read on the listing itself, else an estimate
  anyshape source find QUERY | list | rm KEY
  anyshape lib [QUERY] [--kind parts|refs|features|materials|processes]
  anyshape make [PATH] [--links]         per made part: process and why, estimate, files, services
  anyshape make --package                out/orders/: print, laser, cnc, pcb, buy folders to hand over
  anyshape print [PATH] [--no-slice]     orient, fit, STL/3MF, slice; a part too big is split with dowel holes
  Settings that matter here: fab.rate_set hobby|service, printer.volume (anyshape project settings.X=V).
  anyshape export [PATH] --step --stl --3mf --dxf --gltf | --all   [--config NAME | --configs]
  anyshape export --nest 1220x2440 [--gap 5]   laser and sheet parts packed on stock sheets, a DXF each
  anyshape draw [PATH|--all] --sheet A3  engineering drawings, third angle
  anyshape report                        out/report.html, .md and .pdf: design, BOM, checks, how to make it
  anyshape spec [PATH] [--all]           out/spec/NAME.html and .pdf, a sheet per part; --all: bought too
  anyshape assemble [PATH]               out/assembly.html and .md: build steps in order, then a check list

WITH THE PERSON
  anyshape note list | add TEXT --path P | resolve ID     notes pinned to geometry, both ways
  anyshape selection                     what they have selected: paths, face, edge, point
  anyshape view focus|select|hide|show|isolate PATH ... | section x=10|off | explode K
  anyshape view camera iso|top|top-front-right|persp | zoom in | fit | shot [FILE]   shot: the 3D view only
  anyshape stop                          end the application process; nothing is lost

WORK LIKE THIS
  1. Write the gap and the budget first (new --prompt, or --gap --budget). Every number from the world
     carries its source and kind: measured, computed, datasheet or estimate.
  2. Build small, look (tree, render), then grow. Use set for sizes: it morphs the whole tree.
  3. check after every change that matters; fix errors before warnings; read each hint.
  4. bom against the budget; source each bought item with supplier, price, link and date.
  5. report when it holds together, then open --sheet for the person.
  Files land in out/: step stl 3mf dxf gltf drawings renders print sim bom.csv report.html.
  The first command starts the project's application process (kernel warm, milliseconds per
  command after that); it stops itself when idle. --no-daemon runs a verb in your process.
"""


# verb group -> verbs; a verb in the table but in no group lands under OTHER, so --short cannot go stale
GROUPS = {
    "START": "guide new project open status doctor stop batch",
    "LOOK": "build tree show measure render",
    "CHANGE": "set unset swap pose undo redo config diff shape import add remove place duplicate drop mirror align group ungroup lock unlock",
    "CHECK": "check calc sim wire",
    "MAKE": "bom source lib make print export draw report spec assemble",
    "PERSON": "note selection view",
}
# `guide VERBGROUP` -> the heading of that section of the full guide
SECTIONS = {"look": "LOOK", "change": "CHANGE", "check": "CHECK", "make": "MAKE AND BUY",
            "person": "WITH THE PERSON"}
WIDTH = 100
PACK = 32  # a verb and its arguments this short share their line


def _subverbs(args: str) -> str:
    """`list | sweep [--steps N] | settle|drive [...]` -> `list|sweep|settle|drive`."""
    names: list = []
    for alt in args.split(" | "):
        for w in (alt.split() or [""])[0].split("|"):
            if w and w not in names:
                names.append(w)
    return "|".join(names)


def short() -> str:
    """The verbs grouped with their arguments, from the verb table, lines of at most WIDTH."""
    import textwrap

    from anyshape.cli import VERBS
    groups = {g: [v for v in vs.split() if v in VERBS] for g, vs in GROUPS.items()}
    seen = {v for vs in groups.values() for v in vs}
    groups["OTHER"] = [v for v in VERBS if v not in seen]
    out = []
    for g, verbs in groups.items():
        if not verbs:
            continue
        out.append(g)
        bare, packed = [v for v in verbs if not VERBS[v]], False
        for v in verbs:
            if VERBS[v]:
                lines = textwrap.wrap(f"{v} {VERBS[v]}", WIDTH, initial_indent="  ",
                                      subsequent_indent="      ", break_on_hyphens=False)
                if len(lines) > 3 and " | " in VERBS[v]:  # a long sub-verb grammar: its names; VERB --help has the rest
                    lines = [f"  {v} {_subverbs(VERBS[v])} ..."]
                tight = len(lines) == 1 and len(lines[0]) <= PACK
                if tight and packed and len(out[-1]) + len(lines[0]) < WIDTH:  # `remove PATH   drop PATH ...` share a line
                    out[-1] += " " + lines[0]
                else:
                    out += lines
                packed = tight
        if bare:
            out.append("  " + " | ".join(bare))
    return "\n".join(out)


def section(name: str) -> str | None:
    """One section of the full guide, its heading line through the line before the next heading."""
    head = SECTIONS.get(name)
    if head is None:
        return None
    lines, out = GUIDE.splitlines(), []
    for line in lines:
        if out and line and not line[0].isspace():
            break
        if out or line.split(" (")[0] == head:
            out.append(line)
    return "\n".join(out).rstrip("\n")


def run(argv, ctx) -> int:
    if not argv:
        ctx.text(GUIDE.rstrip("\n"))
        return 0
    if argv == ["--short"]:
        ctx.text(short())
        return 0
    if len(argv) == 1 and argv[0] in SECTIONS:
        ctx.text(section(argv[0]))
        return 0
    return ctx.fail("usage", f"guide takes --short or one of {', '.join(SECTIONS)}, got {argv[0]!r}",
                    status=2)
