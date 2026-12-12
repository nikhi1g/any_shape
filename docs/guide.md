# The Any Shape guide

`anyshape guide` prints the short form of this page in under 120 lines; an agent reads that. This
is the long form for a person: one section per group of verbs, each example run for real and its
output pasted as it came. `...` marks lines left out.

The examples run on copies of the designs in `examples/`, so nothing in the repository changes:

```
cp -R examples/paper_towel_holder examples/pan_tilt_camera examples/parking_drone /tmp/
cd /tmp/paper_towel_holder
```

Contents: [1 Output and flags](#1-output-and-flags) · [2 Start](#2-start) ·
[3 A design is Python](#3-a-design-is-python) · [4 Look](#4-look) · [5 Change](#5-change) ·
[6 By hand](#6-by-hand) · [7 Check](#7-check) · [8 Make and buy](#8-make-and-buy) ·
[9 With the person](#9-with-the-person) · [10 Work like this](#10-work-like-this)

## 1. Output and flags

```
anyshape [-C DIR] [--json] [--no-daemon] [--watch] VERB ...
```

Every command prints one record per line: a head word, then `key=value` pairs. Text with spaces is
quoted. Errors go to stderr as `error code=... msg=... hint=...`, and the hint says what to do. The
exit status is 0 when done, 1 when the command failed or the design has errors, 2 when the command
line was wrong.

```
$ anyshape --help
usage: anyshape [-C DIR] [--json] [--no-daemon] [--watch] VERB ... | --completion zsh|bash
  guide      the agent's guide; --short: the verbs only; look|change|check|make|person: one section
  new        create a project folder
  project    show or change the project's name, root, gap, budget and settings
  build      evaluate and build; one line per part built, findings, timing
  tree       the design tree: path kind definition mass cost
...
$ anyshape set --help
usage: anyshape set PATH.PARAM=VALUE ...
set parameters at any level: PATH.PARAM=VALUE ...; .PARAM is the root
anyshape set PATH.PARAM=VALUE ...: an opinion at any level of the tree.
$ anyshape set base.diameter=250; echo "exit=$?"
error code=bad_value msg="base.diameter: 250 mm is above the maximum, 210 mm" hint="a number from 170 to 210 mm"
exit=2
$ anyshape --json tree cap
{"_":"node","path":"cap","kind":"made","definition":"design:cap","mass_g":15.621,"cost_usd":0.6}
```

`-C DIR` runs on the project in `DIR` from anywhere. `batch` runs many commands in one call, which
is the fewest round trips for an agent; each is followed by a `batch` record with its exit code and
time:

```
$ printf 'tree cap\nshow cap\n' | anyshape batch
node path=cap kind=made definition=design:cap mass_g=15.621 cost_usd=0.6
batch line=1 code=0 ms=804.8
node path=cap kind=made definition=design:cap material=PETG process=fdm shape_key=36a0bd3371ce3d4b12e97d1a
doc text="Printed knob over the post's top end; its socket takes the post. On Z=0."
param name=d value=36 type=float lo=30 hi=60 unit=mm
param name=h value=30 type=float lo=28 hi=60 unit=mm
port name=socket at=0,0,10 z=0,0,1
port name=top at=0,0,30 z=0,0,1
at pos=0,0,326 local=0,0,326
props size=36,36,30 bbox=-18,-18,326,18,18,356 volume_mm3=24600.5 area_mm2=5748.3 com=0,0,341.4 faces=7 edges=10 mass_g=15.621 mass_kind=estimate inertia_g_mm2=2421.6,0,0,0,2421.6,0,0,0,2737.4
batch line=2 code=0 ms=0.5
```

`--watch` runs a command again each time the design or its files change (`anyshape --watch check`
in a side terminal). `anyshape --completion zsh` prints a completion script:
`eval "$(anyshape --completion zsh)"` in `~/.zshrc`.

The first command in a project starts its application process: one per project, with the geometry
kernel loaded, so later commands answer in milliseconds. It stops itself after 30 idle minutes, or
with `anyshape stop`. `--no-daemon` (or `ANYSHAPE_NO_DAEMON=1`) runs a verb in your own process
instead; the output is the same.

## 2. Start

```
guide [--short | look|change|check|make|person]
new NAME [--from TEMPLATE] [--prompt TEXT] [--budget USD] [--gap TEXT] | --list
project [budget=USD] [gap=TEXT] [root=REF] [name=N] [settings.SECTION.KEY=VALUE] ... | agents
status | doctor | stop
```

`anyshape guide --short` lists every verb with its arguments in under 60 lines; `anyshape guide`
is the agent's guide, and `guide check` (or `look`, `change`, `make`, `person`) one part of it.
`anyshape doctor` names each outside tool (slicer, simulator, mesher, browser): found or missing,
its version, what needs it and how to install it.

A project is a folder. Write the problem in the user's words (`--gap`) and the budget first. The
template is a starting point: `scene` is an empty assembly built by hand, `part` one parametric
part, `assembly` two parts on a joint; `drone`, `car`, `arm`, `board`, `plane` and `robot` start a
whole machine (`new --list` says what each is).

```
$ anyshape new lamp --from assembly --budget 25 --gap "a desk lamp arm I can turn"
new dir=lamp template=assembly root=design:lamp budget_usd=25
$ ls -A lamp
.anyshape
.gitignore
AGENTS.md
anyshape.json
design.py
$ cat lamp/design.py
"""lamp: two parts on a joint. `anyshape pose arm=45` turns the arm."""
from anyshape import Assembly, P, assembly, part, revolute


@part(material="PETG", process="fdm")
def base(diameter=P(120.0, 40, 400, "mm"), thickness=P(10.0, 3, 50, "mm")):
    "A disc with a socket on top."
    from build123d import Cylinder, Pos
    return Cylinder(diameter / 2, thickness), {"socket": Pos(0, 0, thickness / 2)}


@part(material="PETG", process="fdm")
def arm(length=P(150.0, 20, 600, "mm"), width=P(20.0, 5, 100, "mm")):
    "A bar standing on its foot."
    from build123d import Box, Pos
    return Box(width, width, length), {"foot": Pos(0, 0, -length / 2), "tip": Pos(0, 0, length / 2)}


@assembly
def lamp(height=P(150.0, 20, 600, "mm")):
    "A base and an arm that turns on it."
    a = Assembly()
    b = a.add("base", base())
    a.add("arm", arm(length=height), at=b["socket"], port="foot", joint=revolute(-90, 90))
    return a
```

`--prompt` starts from the request itself, read by rules, not by a model. The first word that names
a template picks it (drone, car, arm, board, plane, robot; else a scene), the text becomes the gap,
a dollar amount the budget, and every number with a unit (250 grams, 300 mm, 10 minutes, 2S, 5 V)
a `@requirement` stub in `design.py` that fails until its body is written, so no number from the
request passes unchecked. `--from` and `--budget` win over the words. It ends with the next five
commands to run.

```
$ anyshape new parking --prompt "a drone of 250 grams with a camera, to look at parking lots; budget 350 dollars"
new dir=parking template=drone root=design:parking_drone budget_usd=350 because=drone budget_from=prompt
stub name=mass_250_g value=250 unit=g text="250 grams"
stub name=cost_350_usd value=350 unit=USD text="350 dollars"
next step=1 cmd="anyshape -C parking check" why="2 stubs in design.py fail until their bodies are written"
next step=2 cmd="anyshape -C parking tree" why="the parts, their mass and cost"
next step=3 cmd="anyshape -C parking render --view iso" why="a picture in out/renders/ to read"
next step=4 cmd="anyshape -C parking bom" why="the bill against the budget"
next step=5 cmd="anyshape -C parking report" why="when check has 0 errors: out/report.html, .md and .pdf"
```

```
$ anyshape project
project name=lamp root=design:lamp budget_usd=25 gap="a desk lamp arm I can turn"
$ anyshape project budget=30 settings.fab.rate_set=hobby
project changed=budget_usd,settings.fab.rate_set
$ anyshape project budget=-
project changed=budget_usd
$ anyshape project agents
agents file=AGENTS.md action=unchanged
```

`project` changes the fields later; `-` clears one. `settings.fab.rate_set=hobby` prices printed
parts at home-printer rates instead of a print service's. `anyshape status` reports the project
and its application process without starting it.

Every project has an `AGENTS.md`: what the folder is, where the guide is, the loop and the rules,
so an agent opened in the folder, from any provider and in any terminal, can drive it at once.
`anyshape project agents` writes or refreshes it in a project made before it. A file a person
changed is never overwritten: the text goes to `AGENTS.anyshape.md` beside it, and the command says
so. `anyshape doctor` says when it is missing.

### Settings

Each module reads its own section of `settings` in `anyshape.json`, with its own default; change
one with `anyshape project settings.SECTION.KEY=VALUE` (read as JSON when it parses). The ones a
person most often sets, read from the code on 2026-12-12:

| Setting | Default | What it changes |
|---|---|---|
| `fab.rate_set` | `service` | `hobby` prices printed parts at home-printer rates |
| `fab.units` | 1 | how many of the whole design are made, for batch costs |
| `printer` | volume 250 x 210 x 220, nozzle 0.4, layer 0.2, infill 20 | the printer `print` plans for (`settings.printer.volume=[220,220,250]`) |
| `print.fill_factor` | 0.5 | share of a printed part that is plastic, for its mass before slicing |
| `bom.shipping_usd`, `bom.tax_rate` | none | shipping per order (or per supplier) and tax on bought goods, added to the total |
| `bom.stale_days` | 30 | a price older than this is flagged |
| `bom.needed_by` | none | an offer that ships later than this date is flagged |
| `bom.implied_fasteners` | true | a hand-built hole puts its screw (and for a clearance hole a washer and nut) on the bill |
| `check.clearance_min_mm` | 0.5 | the smallest gap allowed between parts that move against each other |
| `check.fit_max_mm` | 0.5 | the deepest overlap a declared press fit may have |
| `elec.min_awg`, `elec.min_runtime_h` | 26, none | thinnest wire allowed; battery life the design must reach |
| `elec.peak_s`, `elec.fuses`, `elec.connectors` | none, true, true | how long a current peak lasts; whether the harness bill adds fuses and connectors |
| `struct.slope_deg`, `struct.push_n`, `struct.push_at` | 0, 0, none | the slope and sideways push the stability check applies |
| `sim.friction` | 0.8 | ground friction in dynamics (a part's `meta.friction` wins) |
| `export.tolerance`, `export.step_schema` | 0.01 mm, `ap214` | mesh deviation of STL and 3MF; the STEP schema (`ap242` carries tolerances) |
| `report.hero` | a scene's largest sub-assembly, else the whole | the node path the report cover shows large (`""` for the whole design) |
| `app.idle_minutes` | 30 | the application process stops after this long unused |
| `build.limit_s` | none (no limit) | seconds a build may run; past it the design is one finding, `build.timeout`, at the line it was stopped |

```
$ anyshape check --only budget
info code=budget.extras msg="shipping and tax not included" kind=computed hint="set settings.bom.shipping_usd and settings.bom.tax_rate"
info code=budget.ok msg="total 28.55 USD, 1.45 left" value=28.55 limit=30 unit=USD kind=estimate
summary errors=0 warns=0 infos=2 checks=1 ms=816 slowest=budget:61ms
$ anyshape project settings.bom.shipping_usd=8 settings.bom.tax_rate=0.0825
project changed=settings.bom.shipping_usd,settings.bom.tax_rate
$ anyshape check --only budget
error code=budget.over msg="total is 38.36 USD, 8.36 over the budget" value=38.36 limit=30 unit=USD kind=estimate hint="dearest: plate1 14.99, post 6.98, base 5.98; swap one or raise the budget"
summary errors=1 warns=0 infos=0 checks=1 ms=790 slowest=budget:54ms
$ anyshape undo
undo step=1 did="project settings.bom.shipping_usd=8 settings.bom.tax_rate=0.0825" by=cli at=2026-12-12T07:21:54 changed=settings
```

## 3. A design is Python

A design is functions with defaulted parameters. Calling one builds nothing; the evaluator builds
the tree, applies every edit stored in `anyshape.json` at its path, and builds each distinct part
once.

A design is a program: `open`, `build` and every command that builds run `design.py` with your
rights. Read a project from someone else before you open it, as you would any script; Any Shape
runs only the project's own files. See `docs/security.md`.

- `@part(material=..., process=...)` returns a build123d shape, or `(shape, ports)`: ports are named
  frames in the part's own coordinates where other things attach.
- `@assembly` returns an `Assembly`. `a.add(name, spec, at=..., port=..., joint=..., qty=...)`
  places a child: its `port` lands on `at`, which is another child's port (`b["top"]`), an
  `(x, y, z)` offset, or a build123d `Location((x, y, z), (rx, ry, rz))`. Other keywords
  (`fit="press"`, `contact=True`) are stored on the child for the checks. `bond="epoxy"` (or `"ca"`,
  `"solvent"`; `{"kind": "ca", "with": "box"}` for one partner) glues it to what it touches: the
  bill gets the adhesive in grams, sized by the contact area, and `check` takes its glue line as
  intended. `finish="anodise"` (or `"powder coat"`, on `@part` or where it is added, the place
  winning) puts a surface finish on a part: `make` prices it as a lot charge plus a rate per area
  (estimates) and `make --package` sends it with the part.
- A mate places a child by its faces and holes instead of a port or coordinates:
  `from anyshape.core import mates as mate`, then `at=mate.flush(b, "top", "bottom")` sets the
  child's bottom on `b`'s top, centre on centre, and `mate.concentric(b, {"near": [20, 10, 0]}, "top")`
  lays its axis in that hole of `b`, middle on middle. `.flush(...)` or `.concentric(...)` on a mate
  adds a second one, and `* mate.offset(2)` moves the child 2 mm out of the face or along the axis.
  Selectors are those of section 6 (`top`, `bottom`, `+x`, `{"near": [x, y, z]}`), each in its
  part's own frame, the parent's first. A mate is solved on the parts as built, so it follows `set`.
  `from anyshape import *` brings `mate` too.
- `P(default, lo, hi, unit, doc)` gives a parameter its range; `set` refuses values outside it.
- `buy(KEY)` is a bought item: a library key (`anyshape lib QUERY`), or any name with a stand-in
  envelope (`size=(x, y, z)` or `dia` and `length`), `mass_g`, and an offer (`price`, `supplier`,
  `pn`, `url`, `date`). A name with a price and no envelope is a loose item (screws, wire).
- `ref(KEY)` is a real-world object from the library (a roll, a cart, a phone), and `@reference`
  defines one in code with its own geometry: checked for fit and physics, never made, bought or
  costed.
- Joints: `fixed()`, `revolute(lo, hi)`, `continuous()`, `slider(lo, hi)`; motion is about or along
  Z of the attachment frame. `effort` is N*m (N for a slider) and `velocity` deg/s (mm/s);
  without them a joint is passive. `a.couple("gear_b", "gear_a", ratio=-0.5)` makes one joint
  follow another.
- `a.wire("pack.out", "motor_left.mplus")` connects electrical pins (section 7).
- `anyshape.lib.features` has cutters and bosses for part functions: `holes`, `grid`, `polar`,
  `counterbore`, `countersink`, `heat_set_boss`, `servo_mount`, `bearing_seat`, `enclosure`,
  `safe_fillet` and more (`anyshape lib --kind features`). A cutter's top is at Z=0.
- Fits: `holes(10, 6, pts, fit="H7")` and `bearing_seat(fit=...)` take an ISO 286 hole class or a
  printed fit, `"press"`, `"slide"` or `"loose"`, which widens the hole by an estimated allowance.
  `anyshape.lib.fits` has the limits (`fits.limits(25, "g6")`) and the fit (`fits.fit(25, "H7/g6")`:
  least and most clearance, clearance, transition or interference). A hole note
  `@part(holes={"10": "H7"})` puts the class with its limits on the drawing: Ø10 H7 +0.015/0.
- `anyshape.check.stack.stack_gap(design, [("box", "inner_w"), ("lid", "w")])` inside a
  `@requirement` is the gap a chain of part sizes leaves, worst case or root-sum-square, each with
  its process tolerance (ISO 2768-1 m by default); `calc stack dims=...` does the same by hand.
- `@requirement` marks a function of the design that returns True, False, a message, or Findings;
  `anyshape check` runs it. Inside, `design.node(PATH).props` has size, mass and centre of mass,
  `design.world_shape(PATH)` the placed solid, and `anyshape.sim.statics.tipping(design, ...)` and
  `anyshape.sim.calc.run(NAME, ...)` the physics.

```
$ anyshape new rover --budget 40
new dir=rover template=scene root=scene budget_usd=40
```

Then `rover/design.py`:

```python
from anyshape import *


@part(material="PETG", process="fdm")
def deck(length=P(160.0, 80, 400, "mm"), width=P(100.0, 60, 300, "mm"), t=4.0):
    "A flat deck with four counterbored M3 holes and a motor port on each side, underneath."
    from build123d import Box, Pos, Rot
    from anyshape.lib.features import counterbore, grid
    body = Box(length, width, t)
    for x, y in grid(2, 2, length - 20, width - 20):
        body -= Pos(x, y, t / 2) * counterbore("M3", depth=t)
    return body, {
        "left": Pos(40, width / 2, -t / 2) * Rot(-90, 0, 0),
        "right": Pos(40, -width / 2, -t / 2) * Rot(90, 0, 0),
        "top": Pos(0, 0, t / 2)}


@assembly
def rover(length=P(160.0, 80, 400, "mm")):
    "A deck, two gearmotors from the library, a battery holder and a sensor tilted down."
    from build123d import Location
    a = Assembly()
    d = a.add("deck", deck(length=length))
    for side in ("left", "right"):
        a.add(f"motor_{side}", buy("tt_motor"), at=d[side])
    a.add("pack", buy("battery holder 4xAA", size=(62, 58, 16), mass_g=30, price=3.5), at=d["top"])
    a.add("sensor", buy("ultrasonic sensor", size=(45, 20, 15), mass_g=9), at=Location((70, 0, 20), (0, 20, 0)))
    a.add("ramp", ramp(), at=(0, 400, 0))
    return a


@reference
def ramp(slope=P(15.0, 0, 40, "deg")):
    "The ramp it must climb: a real-world object, never made or costed."
    from build123d import Box, Pos, Rot
    return Rot(0, -slope, 0) * Box(600, 300, 10), {}


@requirement
def light_enough(design):
    "The rover weighs under 300 g."
    m = design.node("").props["mass_g"]
    return m < 300 or f"{m:.0f} g"

```

```
$ anyshape project root=design:rover
project changed=root
$ anyshape build
built path=deck definition=design:deck ms=20.8
built path=motor_left definition=catalog:tt_motor ms=2.1
built path=pack definition="catalog:battery holder 4xAA" ms=5.9
built path=sensor definition="catalog:ultrasonic sensor" ms=0.6
built path=ramp definition=design:ramp ms=0.5
build rev=10f2a7d51801f238 nodes=7 parts=6 shapes=5 built=5 errors=0 warns=0 ms=779.3
$ anyshape tree
node path=/ kind=assembly definition=design:rover parts=5 mass_g=140.6 cost_usd=29.96
node path=deck kind=made definition=design:deck mass_g=40.379 cost_usd=20.56
node path=motor_left kind=bought definition=catalog:tt_motor mass_g=30.6 cost_usd=2.95
node path=motor_right kind=bought definition=catalog:tt_motor mass_g=30.6 cost_usd=2.95
node path=pack kind=bought definition="catalog:battery holder 4xAA" mass_g=30 cost_usd=3.5
node path=sensor kind=bought definition="catalog:ultrasonic sensor" mass_g=9
node path=ramp kind=reference definition=design:ramp
$ anyshape check --only requirements
info code=requirement.ok msg="light_enough: The rover weighs under 300 g." kind=computed
summary errors=0 warns=0 infos=1 checks=1 ms=745 slowest=requirements:1ms
```

## 4. Look

```
build                         evaluate; one line per part built, findings, timing
tree [PATH] [--depth N]       path kind definition mass cost
show PATH                     doc, parameters with ranges, ports, joint, material, props
measure [A] [B] [--face N --edge N --section z=10 --features]   size, mass, centre of mass; distance; a face, an edge, a section; the holes, planes and stock of a part
render [PATH] [--view sheet|iso|front|top|right|...] [--section x=10] [--explode K] ...
```

Paths name nodes: `""` is the root, `base` a child, `pan/tilt/head` deeper down. On the towel
holder:

```
$ anyshape build
build rev=94f45c9a96d4b1a3 nodes=7 parts=6 shapes=5 built=0 errors=0 warns=0 ms=748.7
$ anyshape tree
node path=/ kind=assembly definition=design:main parts=5 mass_g=2484.5 cost_usd=28.55
node path=base kind=made definition=design:base mass_g=129.3 cost_usd=5.98
node path=plate1 kind=bought definition=design:weight_plate mass_g=1134 cost_usd=7.5
node path=plate2 kind=bought definition=design:weight_plate mass_g=1134 cost_usd=7.5
node path=post kind=bought definition=design:dowel mass_g=71.6 cost_usd=6.98
node path=cap kind=made definition=design:cap mass_g=15.621 cost_usd=0.6
node path=roll kind=reference definition=catalog:paper_towel_roll mass_g=200
$ anyshape show base
node path=base kind=made definition=design:base material=PETG process=fdm shape_key=106b328d987593a66de90911
doc text="Printed foot: a disc with a seat for the weight plates, a boss through their holes and a bore for the post. On Z=0."
param name=diameter value=190 type=float lo=170 hi=210 unit=mm doc="the printer bed (210 mm) caps it"
param name=rim value=4 type=float lo=2 hi=30 unit=mm doc="rim above the plate seat; the boss centres the plates, so it only hides their edge"
param name=plates value=2 type=int lo=1 hi=4 doc="plates the seat is cut for"
port name=seat at=0,0,6 z=0,0,1
port name=socket at=0,0,1 z=0,0,1
at pos=0,0,0 local=0,0,0
props size=190,190,46 bbox=-95,-95,0,95,95,46 volume_mm3=203591 area_mm2=70751 com=0,0,4.663 faces=9 edges=12 mass_g=129.3 mass_kind=estimate inertia_g_mm2=313839,0,0,0,313839,0,0,0,619191
$ anyshape measure base
measure path=base kind=made material=PETG process=fdm size=190,190,46 bbox=-95,-95,0,95,95,46 volume_mm3=203591 area_mm2=70751 com=0,0,4.663 faces=9 edges=12 mass_g=129.3 mass_kind=estimate inertia_g_mm2=313839,0,0,0,313839,0,0,0,619191
$ anyshape measure base post
distance a=base b=post mm=0 touch=true centres_mm=163.8 delta=0,0,163.8
$ anyshape measure base --section z=3
section path=base axis=z at=3 area_mm2=28058.8 centroid=0,0,3 ix_mm4=63964290 iy_mm4=63964290 j_mm4=127928579 size=190,190 regions=1
$ anyshape render --view iso
render file=out/renders/paper_towel_holder-iso.png px=1400x1000
done files=1 ms=276
$ anyshape render --view iso --explode 1 --labels
render file=out/renders/paper_towel_holder-iso.png px=1400x1000
done files=1 ms=256
$ anyshape render base --section x=0 --view front
render file=out/renders/paper_towel_holder-base-front.png px=1400x1000
done files=1 ms=327
```

`render` writes PNG files under `out/renders/`; an agent reads the picture to see the design.
`--view sheet` (the default) puts iso, front, top and right on one image; `--explode 1 --labels`
takes the parts off what they stand on, in order, each named; `--section y` cuts through the middle
(`-y` keeps the other half). `measure` with no path measures the root; `--face N` and `--edge N`
take the numbers the window shows when a face or edge is picked.

## 5. Change

```
set PATH.PARAM=VALUE ...      .PARAM (or just PARAM) is the root
unset PATH.PARAM ... | PATH.*
swap PATH DEFINITION|--clear  a module:function, shape:NAME or library key
pose JOINT=VALUE ... | --reset [PATH ...] [--preview]   --preview: shown in the window, nothing saved
undo | redo [--peek]          --peek says what the next step would revert, without doing it
config save|load|rm NAME | list
```

Each change is an opinion stored by path in `anyshape.json`, one undo step, and works at any level
of the tree: a root parameter morphs the whole design, a leaf parameter changes one part.

```
$ anyshape set roll_length=230
set target=.roll_length value=230 was=280
$ anyshape set base.diameter=205
set target=base.diameter value=205 was=190
$ anyshape set base.diameter=250
error code=bad_value msg="base.diameter: 250 mm is above the maximum, 210 mm" hint="a number from 170 to 210 mm"
$ anyshape unset base.diameter
unset target=base.diameter was=205 value=190
$ anyshape swap post design:tapered_post
swap path=post definition=design:tapered_post
$ anyshape tree --depth 1
node path=/ kind=assembly definition=design:main parts=6 mass_g=2517.1 cost_usd=24.99
node path=base kind=made definition=design:base mass_g=129.3 cost_usd=5.98
node path=plate1 kind=bought definition=design:weight_plate mass_g=1134 cost_usd=7.5
node path=plate2 kind=bought definition=design:weight_plate mass_g=1134 cost_usd=7.5
node path=post kind=assembly definition=design:tapered_post parts=2 mass_g=104.2 cost_usd=3.42
node path=cap kind=made definition=design:cap mass_g=15.621 cost_usd=0.6
node path=roll kind=reference definition=catalog:paper_towel_roll mass_g=200
$ anyshape swap post --clear
swap path=post definition=design:dowel was=design:tapered_post
$ anyshape undo
undo step=5 did="swap post --clear" by=cli at=2026-12-12T07:22:12 changed=swap
$ anyshape redo
redo step=1 did="swap post --clear" by=cli at=2026-12-12T07:22:12 changed=swap
$ anyshape config list
config name=standard set=0 swap=0 pose=0 place=0
config name=short_roll set=1 swap=0 pose=0 place=0 current=true
config name=wide_base set=1 swap=0 pose=0 place=0
config name=tapered set=0 swap=1 pose=0 place=0
$ anyshape config load wide_base
config name=wide_base load=true rev=9ba53d338497c7f3
$ anyshape config save mine
config name=mine save=true
```

`pose` moves joints, clamped to their limits; with no arguments it lists them. On the pan and tilt
camera:

```
$ anyshape pose
joint path=pan kind=revolute value=0 lo=-90 hi=90
joint path=pan/tilt kind=revolute value=0 lo=-60 hi=90
$ anyshape pose pan=30 pan/tilt=-20
pose path=pan value=30
pose path=pan/tilt value=-20
$ anyshape pose pan=120
pose path=pan value=90 asked=120 clamped=true
$ anyshape pose --reset
pose path=pan value=0 reset=true
pose path=pan/tilt value=0 reset=true
```

## 6. By hand

New to CAD? Start with [the first ten minutes by hand](tutorial_hand.md).

```
shape new NAME [--material M --process P] | list | show NAME | ops | code NAME | rm NAME
shape add NAME OP k=v ... | edit NAME ID k=v ... | del NAME ID | mv NAME ID INDEX
shape sketch NAME ID [add WORDS | set N VALUE | del N | infer]
shape refine NAME [--apply]
add PARENT NAME USE [pos=x,y,z rot=rx,ry,rz qty=N k=v ...] | remove PATH
shape set NAME hole=true|false     the whole shape a hole: placed like a part, no mass or price, cuts once grouped
duplicate PATH [pos=x,y,z] | drop PATH ... | align PATH PATH ... [x=min|mid|max] [y=..] [z=..] [to=PATH]
group PATH PATH ... [name=NAME] | ungroup PATH     hand shapes joined into one, holes cut out of it; and back
lock PATH ... | unlock PATH ...    a locked part refuses hand edits
place PATH pos=x,y,z [rot=rx,ry,rz] | place PATH --clear
place PATH flush=FACE,OTHER:FACE [offset=MM] [flip=true]         hold PATH's flat face on OTHER's
place PATH concentric=HOLE,OTHER:HOLE [offset=MM] [flip=true]    line PATH's hole or shaft up with OTHER's
```

What the hand builds in the window is data in `anyshape.json`, and these commands edit the same
data. A shape is a list of ops applied in order to one body; `hole=true` makes a primitive cut.

```
$ anyshape new bracket --budget 10
new dir=bracket template=scene root=scene budget_usd=10
$ cd bracket
$ anyshape shape new plate --material PETG --process fdm
ok name=plate
$ anyshape shape add plate box size=60,30,5
ok id=a1
shape name=plate ops=1 volume_mm3=9000 size=60,30,5
$ anyshape shape add plate hole size=M4 kind=counterbore pos=-20,0,5
ok id=a2
shape name=plate ops=2 volume_mm3=8769.3 size=60,30,5
$ anyshape shape add plate hole size=M4 kind=counterbore pos=20,0,5
ok id=a3
shape name=plate ops=3 volume_mm3=8538.6 size=60,30,5
$ anyshape shape add plate fillet r=4 edges=vertical
ok id=a4
shape name=plate ops=4 volume_mm3=8469.9 size=60,30,5
$ anyshape shape show plate
info name=plate material=PETG process=fdm
op a1 box size=60,30,5
op a2 hole size=M4 kind=counterbore pos=-20,0,5
op a3 hole size=M4 kind=counterbore pos=20,0,5
op a4 fillet r=4 edges=vertical
shape name=plate ops=4 volume_mm3=8469.9 size=60,30,5
$ anyshape shape ops
box      size [pos rot hole]: box, centred on pos in X and Y, sitting on it
cylinder d h [pos rot hole]: cylinder of diameter d, height h
sphere   d [pos rot hole]: sphere of diameter d, centred on pos
cone     d1 d2 h [pos rot hole]: cone from diameter d1 at the base to d2 at the top
wedge    size [pos rot hole]: ramp: size x, y, z; tall at -X, sloping to +X
prism    n d h [pos rot hole]: regular n-sided prism; d across the corners
torus    d1 d2 [pos rot hole]: ring of diameter d1, tube diameter d2, centred on pos
text     s size h [pos rot hole]: text s, letters size high, h thick
extrude  profile h [plane offset hole both taper]: profile pushed h along the plane normal
revolve  profile [plane offset hole axis angle]: profile turned about the plane's x or y axis
fillet   r [edges]: round edges with radius r
chamfer  d [d2 edges]: bevel edges by d (and d2 on the other face)
...
$ anyshape add '' plate shape:plate
added path=plate use=shape:plate
$ anyshape add '' plate2 shape:plate pos=0,40,0 rot=0,0,90
added path=plate2 use=shape:plate
$ anyshape place plate2 pos=0,50,0
placed path=plate2 pos=0,50,0 local=0,90,0
$ anyshape tree
node path=/ kind=assembly definition=scene parts=2 mass_g=10.757 cost_usd=21.95
node path=plate kind=made definition=shape:plate mass_g=5.378 cost_usd=10.98
node path=plate2 kind=made definition=shape:plate mass_g=5.378 cost_usd=10.98
$ anyshape remove plate2
removed path=plate2 hint="undo brings it back"
$ anyshape shape code plate
from anyshape import P, part


@part(material='PETG', process='fdm')
def plate(width=P(60, 15, 240, 'mm'), depth=P(30, 7.5, 120, 'mm'), height=P(5, 1.25, 20, 'mm')):
    "Promoted from the hand-built shape plate."
    from build123d import (Align, Axis, Box, Cylinder, Pos, fillet)
    BASE = (Align.CENTER, Align.CENTER, Align.MIN)  # centred in X and Y, sitting on Z = 0
    TOP = (Align.CENTER, Align.CENTER, Align.MAX)
    # a1 box
    body = Box(width, depth, height, align=BASE)
    # a2 hole M4 counterbore, through
...
```

`shape ops` lists every op with its keys; `edges` and `open` pick by meaning (`vertical`, `top`,
`{"near": [[x, y, z]]}`), never by index, so an edit upstream does not break them. `shape code`
prints the equivalent `@part`, which promotes a hand build to code. `place PATH at=x,y,z` puts a
node at that spot in its parent, where `pos=` moves it from where the code put it. `place lid
flush=bottom,base:top offset=2` keeps a mate in `anyshape.json` instead: the lid's bottom on the base's
top, 2 mm clear, and it follows when either part changes size or pose. A face is `top`, `bottom`, `+x`,
`-x`, `+y`, `-y` or a point `x,y,z` on it in its part's own frame; OTHER is a part of the same assembly
added before PATH. `offset=` or `flip=` alone change the mate that holds, a mated part refuses `pos=`
and says why, `show` and `tree` name the mate, `--clear` frees the part, and a mate whose face is gone
is the finding `place.mate`. In the window the Mate tool (J) does the same from two clicks: a face of
the selected part, then a face of another; a mated part dragged with Move goes only the way its
offset takes it. `shape face NAME`
lists the flat faces (number, centre, normal) to sketch on with `plane=`; `pattern` with `count2`
and `step2` makes a grid; `mirror of=IDS` keeps holes as holes.

An extrude can be drawn as a sketch in place of a profile: `points=` are the corners as drawn,
`constraints=` what must hold, in words (`horizontal 0`, `vertical 1`, `parallel 0 2`,
`perpendicular 0 1`, `equal 0 2`, `coincident 0 4`, `distance 0 40`, `angle 0 1 90`, `fixed 0`; lines
and points count from 0). `--infer` on `shape add` writes the constraints a rough drawing means: a
line within 5 degrees of level or upright, a corner within 5 degrees of square, two points on one
spot, and the first point fixed where it was put (5 degrees and the 3 percent that joins two points
are estimates). `shape sketch NAME ID` solves it and says its state, `under-defined` (with the
degrees of freedom left), `fully defined` or `conflict` (naming the constraints that cannot all
hold), its solved points and each constraint with its number; `add`, `set N VALUE` (a dimension's
value) and `del N` change it, solve it and build the body again, one undo step each. The window's
polygon tool draws the same sketch and edits it through the same verb.

```
$ anyshape shape add plate extrude h=5 'points=[[0,0],[40.6,1.2],[41,29],[0.8,30.4]]' --infer
ok id=a1
$ anyshape shape sketch plate a1 add distance 0 40, distance 1 30
sketch name=plate id=a1 state="fully defined" dof=0 points=0,0,40,0,40,30,0,30 lines=0,1,1,2,2,3,3,0 free=
...
shape name=plate ops=1 volume_mm3=6000 size=40,30,5
$ anyshape shape sketch plate a1 add distance 2 50
sketch name=plate id=a1 state=conflict dof=0 ... conflict="vertical 1, vertical 3, distance 0 40, distance 2 50" hint="anyshape shape sketch plate a1 del N removes one of them"
```

`shape refine NAME` proposes how a rough build becomes a clean part, each change with its reason:
near-standard holes become metric hole ops (ISO 273 clearance through, ISO 261 tap drill blind), sizes
within 2 percent of a whole or half millimetre are rounded, walls under the process minimum are
thickened, a body that floats or nearly touches is moved into contact, outside vertical edges get a
1 mm fillet where the wall allows, and a print gets a 0.5 mm chamfer on its bed edges. It lists what
it left alone and why. `--apply` writes the changes, one undo step each.

## 7. Check

```
check [--only NAME,...] [--all] | --list | --explain CODE   every check; exit 1 on any error; --only motion,strength
calc NAME k=v ... | --list         engineering formulas with their sources
sim list|joints|edge|sweep|reach|ik|motors|settle|drive|run|drop|tipping|fea|urdf|mjcf ...
wire list|check|diagram|pins|firmware|kicad|harness|board [--gerber] [--kicad]
```

A claim about a design (it fits, it stands, it is strong enough, it is within budget) is true only
when a check that ran says so. Each finding carries its kind: computed, measured, datasheet or
estimate. Plain information rows are counted in the summary and shown with `--all`.

`safety` warns of hazards to the person using the machine, each with its source: open propellers,
lithium packs, stored energy in a joint over 10 J, pinch points a finger can enter (ISO 13854) and
moving energy over 4 J; the values are estimates from each joint's effort, range and velocity.
`rules` applies to a design tagged aircraft (`@assembly(tags=("aircraft",))`): one warning per
flying rule for its take-off mass (class, registration, remote identification, flight over
people), with its source and the date read, for a person to confirm. None says a flight is legal.

```
$ anyshape check
info code=requirement.ok msg="does_not_tip_when_torn: 5 N at 326 mm; line of action 36.4 mm inside the edge; mass 2514 g (estimate), roll left out (empty roll)" value=36.35 limit=0 unit=mm kind=estimate
info code=requirement.ok msg="roll_fits_post: post 19.1 mm in a 42 mm core; reaches 290 mm of the roll (needs 210)" kind=computed
info code=requirement.ok msg="does_not_slide_when_torn: friction 7.4 N against 5 N (friction coefficient 0.3 estimate, weight 24.7 N)" value=1.48 limit=1.2 kind=estimate
info code=requirement.ok msg="post_holds_the_pull: sways 2.47 mm at the roll's top: 2.02 leaning in the bore (0.15 mm a side over 45 mm) and 0.45 bending; 2.1 MPa in the oak dowel at the boss's top, safety factor 48.0" kind=computed
summary errors=0 warns=0 infos=15 hidden="11 (--all)" checks=16 ms=1024 slowest=mesh:139ms
```

```
$ anyshape check --list
check name=build fn=anyshape.check.params:build
check name=params fn=anyshape.check.params:params
check name=requirements fn=anyshape.check.requirements:requirements
check name=safety fn=anyshape.check.safety:safety
check name=rules fn=anyshape.check.rules:rules
check name=joints fn=anyshape.check.joints:joints
check name=clash fn=anyshape.check.clash:clash
check name=clearance fn=anyshape.check.clearance:clearance
check name=budget fn=anyshape.bom.checks:budget
check name=sourcing fn=anyshape.bom.checks:sourcing
check name=printability fn=anyshape.fab.checks:printability
check name=dfm fn=anyshape.fab.checks:dfm
check name=mesh fn=anyshape.fab.mesh:mesh
check name=stability fn=anyshape.sim.checks:stability
check name=electrical fn=anyshape.elec.checks:electrical
check name=edge fn=anyshape.sim.dynamics:edge
check name=motion fn=anyshape.check.motion:motion when="on request"
check name=strength fn=anyshape.check.strength:strength when="on request"
$ anyshape sim tipping --force 5,0,0 --at 0,0,320
tipping stable=true margin_mm=42.37 critical_slope_deg=67.65 axis=102.37,-5.11,0,102.5,0,0 com=0,0,42.12 mass_g=2714.1 mass_kind=estimate payload=roll force=5,0,0
```

`calc` holds the formulas a designer reaches for, each with its source and range of validity:
beams, bolts, fits (`press_fit`, `snap_fit_strain`), gears (`gear_train`, `gear_lewis`; spur gears,
racks and belt pulleys are in `lib gear`), a tolerance stack (`calc stack dims="10+-0.1, 20, -29.8"`,
worst case and root sum square, ISO 2768-1 m where a dimension has no tolerance), motors and flight.

```
$ anyshape calc --list
formula name=section_rect inputs=b,h out=A,I,c,Z,J doc="Rectangular section b x h: area, second moment about the axis parallel to b, fibre distance."
formula name=section_round inputs=d,di out=A,I,J,c,Z doc="Round or tube section: area, second moment, polar moment, fibre distance."
formula name=beam_cantilever_point inputs=F,L,E,I,c out=deflection,slope,M,stress,reaction doc="Cantilever, point load F at the free end."
formula name=beam_cantilever_udl inputs=w,L,E,I,c out=deflection,slope,M,stress,reaction doc="Cantilever, uniform load w along the length."
...
$ anyshape calc hover_power --help
formula name=hover_power doc="Rotor hover power for a thrust, by momentum theory with a figure of merit." source="Leishman, Principles of Helicopter Aerodynamics, 2nd ed., Eqs. 2.14 and 2.42" valid="hover out of ground effect, axial flow"
in name=T unit=N lo=0 doc="thrust per rotor"
in name=D unit=mm lo=0 doc="rotor diameter"
in name=FM default=0.65 lo=0.1 hi=1 doc="figure of merit: 0.5 to 0.7 small propellers (estimate)"
...
$ anyshape calc hover_power T=0.46 D=101.6
calc name=hover_power P_ideal=2.214 P_shaft=3.406 P_elec=4.257 v_induced=4.812 disk_loading=56.74
units P_ideal=W P_shaft=W P_elec=W v_induced=m/s disk_loading=N/m2
source kind=computed ref="Leishman, Principles of Helicopter Aerodynamics, 2nd ed., Eqs. 2.14 and 2.42" valid="hover out of ground effect, axial flow"
$ anyshape calc battery_endurance Ah=0.85 V=14.8 P=26
calc name=battery_endurance Wh=12.58 hours=0.3484 minutes=20.9 C_rate=2.067
units Wh=Wh hours=h minutes=min C_rate=1/h
warn code=calc.validity msg="discharge over 2C: check the cell's rated current"
source kind=computed ref="energy balance: t = Ah V usable eff / P" valid="average power; Peukert loss not modeled (lead-acid at high C)"
```

`sim` moves the mechanism. On the pan and tilt camera:

A design says what it does with a controller: `@controller(my_assembly)` above `step(t, sense)`
(`controller` comes with `from anyshape import *`), which reads joints and sensors by path and
returns a command for each driven joint. `sim run` drives the machine with it (`--edge 300`: on a
table that ends 300 mm ahead), a requirement can ask the same of `anyshape.sim.dynamics.rollout`,
and `wire firmware` names it above the loop it writes. `sim run --help` lists what it senses.

`check --only motion` sweeps every joint through its range, which the default run leaves out. A
child added with `keepout=True` (a hand, say: `a.add("hand", ref("hand"), at=..., keepout=True)`)
is space no part may enter, in place and in the sweep.

```
$ anyshape check --only motion
info code=motion.swept msg="2 of 2 joint motions swept in 12 steps each; 0 collide" value=2 limit=2 unit=motions kind=computed
summary errors=0 warns=0 infos=1 checks=1 ms=944 slowest=motion:73ms
$ anyshape sim joints
joint path=pan kind=revolute lo=-90 hi=90 value=0 parent_link=base axis=0,0,1 origin=0,0,84.8 unit=deg effort_nm=0.196 velocity_deg_s=500 drive=motor
joint path=pan/tilt kind=revolute lo=-60 hi=90 value=0 parent_link=pan axis=0,1,0 origin=0,6.8,100.8 unit=deg effort_nm=0.196 velocity_deg_s=500 drive=motor
dof n=2
$ anyshape sim sweep
info code=sim.sweep path=pan msg="25 steps over -90 to 90 deg; clear -90 to 90 deg; 0 pairs collide" kind=computed
info code=sim.sweep path=pan/tilt msg="26 steps over -60 to 90 deg; clear -60 to 90 deg; 0 pairs collide" kind=computed
$ anyshape sim reach pan/tilt/camera
reach tip=pan/tilt/camera joints=pan,pan/tilt samples=2000 origin=0,0,84.8 max_mm=57.75 min_mm=36.94 box=-32.8,-32.5,67.8,46.5,46.5,129.4 kind=computed
$ anyshape sim motors
motors range_s=1.35 factor=1.5 wall_s=0.374 kind=computed
joint path=pan peak=0.0027 rms=0.0014 hold=0 effort=0.196 needed=0.004 unit=N*m ok=true
joint path=pan/tilt peak=0.0066 rms=0.0035 hold=0.0045 effort=0.196 needed=0.01 unit=N*m ok=true
```

`sim fea` runs linear finite elements on a part: fix a face, load another. Points and boxes are in
the design frame; `port:NAME,R` and `near:x,y,z,R` hold or load a patch (a motor pad:
`--load force:0,0,2.5@port:m1,6`). An assembly of several materials is bonded and reports one row
per part. `sim tipping` counts reference objects resting on the design as payload; `--empty`
leaves them off.

```
$ anyshape sim fea cap --fixed bottom --load force:0,0,-50@top
fea path=cap stress_peak_mpa=0.179 disp_peak_mm=0.00242 safety_factor=262.26 sf_across_layers=131.13 yield_mpa=47 material=PETG stress_at=9.83,0.38,335.99 tets=12297 mesh_size=2.364 per_turn=24
source kind=computed material_kind=datasheet method="linear static, quadratic tetrahedra (gmsh, scikit-fem), isotropic, small strain"
file path=out/sim/paper_towel_holder-cap-fea.json
```

`wire` is the electronics: the nets, a check of voltages, currents and the battery, a wiring
diagram, a pin map for firmware and a harness cutting list (`wire harness --csv` writes it); `wire board --gerber` writes copper pads
and plated drill files to `out/gerber/`, and `wire board --kicad` the same board to `out/pcb/NAME.kicad_pcb`, each pad on
its net. `wire firmware` writes `out/firmware/main.py` for the controller: its pins, PWM at zero duty held under each
driver's `v_max` cap, and I2C. Pins
come from library entries or `buy(KEY, pins={...})`; signal pins carry `dir` (in, out, io); a wire
takes `awg`, `length`, `join="solder"` and `v_max`. On the parking drone:

```
$ anyshape wire list
net name=GND kind=gnd pins=quad/battery.gnd,quad/camera.gnd,quad/fc.gnd,quad/gps.gnd,quad/rx.gnd,quad/vtx.gnd
net name=quad/battery.out kind=power v=12,16.8 pins=quad/battery.out,quad/plug.in
net name=video kind=signal pins=quad/camera.video,quad/fc.cam_in
net name=quad/fc.5v kind=power v=4.9,5.2 pins=quad/camera.vin,quad/fc.5v,quad/gps.vcc,quad/rx.5v,quad/vtx.vin
net name=quad/fc.m1 kind=power v=0,16.8 pins=quad/fc.m1,quad/motor1.phases
net name=quad/fc.m2 kind=power v=0,16.8 pins=quad/fc.m2,quad/motor2.phases
...
$ anyshape wire check
info code=elec.battery path=quad/battery msg="850 mAh at 80% usable: 0.316 h typical, 0.0282 h at peak" value=0.316 unit=h kind=estimate
summary errors=0 warns=0 infos=4 hidden="3 (--all)" nets=12
$ anyshape wire diagram
file path=out/wiring.svg nets=12
$ anyshape wire pins
file path=out/pins.json nets=12
$ anyshape wire harness
wire a=quad/battery.gnd b=quad/fc.gnd net=GND awg=16 i=24.149 mm=90 len_kind=estimate
wire a=quad/fc.gnd b=quad/camera.gnd net=GND awg=28 i=0.12 mm=92 len_kind=estimate
wire a=quad/fc.gnd b=quad/vtx.gnd net=GND awg=28 i=0.4 mm=81 len_kind=estimate
wire a=quad/fc.gnd b=quad/gps.gnd net=GND awg=28 i=0.05 mm=83 len_kind=estimate
wire a=quad/fc.gnd b=quad/rx.gnd net=GND awg=28 i=0.05 mm=68 len_kind=estimate
wire a=quad/battery.out b=quad/plug.in net=quad/battery.out awg=16 i=24.149 mm=110 len_kind=estimate drop_pct=0.37
...
```

## 8. Make and buy

```
lib [QUERY] [--kind parts|refs|features|materials|processes]
source find QUERY [--all] [--kind K] | add KEY --supplier S --price X [--pn P --url U --date D --pack N --kind listing] | list | rm KEY
bom [PATH] [--csv] [--links] [--cut]
make [PATH] [--links] [--package]  how each made part gets made: process and why, estimate, files
print [PATH] [--no-slice]      orientation, fit, STL, 3MF, G-code, time and filament
export [PATH] [--step --iges --brep --stl --3mf --gltf --dxf --all] [--refs] [--config NAME | --configs] [--nest WxH [--gap G]]
draw [PATH|--all] [--sheet A3] [--section] [--detail [VIEW:]X,Y,R[,SCALE]] [--pdf --svg --dxf]
report [--open] [--no-pdf]     out/report.html, .md and .pdf
spec [PATH] [--all]            one sheet per part: out/spec/NAME.html and .pdf; --all adds bought parts
assemble [PATH]                out/assembly.html and .md: build steps with pictures, then a check list
```

Nothing is bought. The bill of materials is for a person: each bought line has a supplier, part
number, price, link and the date the price was read. `source find` makes search links and reads
nothing from the web; a person or agent reads the listing and records it with `source add`
(`--kind listing` when the price was read on the listing itself, else it is an estimate).
`bom PATH` is one subassembly's bill; `bom --cut` gives one row per stock bar with its pieces and
offcut. `export --configs` writes every saved variant to `out/configs/NAME/`.
`export --nest 1220x2440` packs every laser and sheet part, as many as the design uses, on
1220 x 2440 mm sheets, one stock (material and thickness) at a time: one DXF per sheet in `out/nest/`
(true outlines and holes on `CUT`, bend lines on `BEND_UP` and `BEND_DOWN`, names on `LABEL`), the sheets used, the
used fraction and the sheets' estimated price; `out/nest/nest.json` keeps the sheet count.
`make --package` writes `out/orders/`, ready to hand over: a folder per way of making (`print/`
3MF and STL, `laser/` DXF, `cnc/` STEP and drawing, `pcb/` Gerber zip and drill files, `buy/` the
bill and a cart per supplier), each with a `parts.csv`, and `index.html` and `README.txt` naming for
each folder the services that take its files, the quantity, and the estimated cost and lead time.

```
$ anyshape lib 1404
part key=outrunner_1404 name="Brushless outrunner 1404" category=motor mass_g=9 pins=1
$ anyshape lib --kind materials
material key=PLA name=PLA density=1.24 E_mpa=2200 yield_mpa=50.8 usd_kg=25 processes=fdm
material key=PETG name=PETG density=1.27 E_mpa=1500 yield_mpa=47 usd_kg=25 processes=fdm
material key=ABS name=ABS density=1.04 E_mpa=2170 yield_mpa=39 usd_kg=22 processes=fdm
material key=ASA name=ASA density=1.07 E_mpa=1600 yield_mpa=42 usd_kg=30 processes=fdm
material key=TPU95A name="TPU 95A" density=1.22 E_mpa=26 yield_mpa=8.6 usd_kg=40 processes=fdm
...
$ anyshape source find xt30
match key=xt30 name="XT30 connector pair" cat=connector offers=2 usd=1.98
match key=fc_20x20 offers=1 usd=67.99
link supplier=GetFPV cat=fpv url="https://www.getfpv.com/catalogsearch/result/?q=XT30+connector+pair"
link supplier=AliExpress cat=general url=https://www.aliexpress.us/w/wholesale-XT30-connector-pair.html
link supplier=Amazon cat=general url="https://www.amazon.com/s?k=XT30+connector+pair"
...
$ anyshape source list
offer key=propeller supplier=GetFPV standing=specialist price=5.49 pack=8 pn="Gemfan Hurricane 4024 2-blade 1.5 mm, set of 8" params={"dia_in":"4","pitch_in":"2.4","blades":"2"} date=2026-12-12 kind=datasheet url=https://www.getfpv.com/gemfan-hurricane-4024-durable-2-blade-propeller-1-5mm-shaft-set-of-8.html
offer key=fc_20x20 supplier=BetaFPV standing=maker price=67.99 pack=1 pn="Toothpick F405 2-4S AIO 20A V4" date=2026-12-12 kind=datasheet url=https://betafpv.com/products/toothpick-f405-2-4s-aio-brushless-flight-controller-20a-blheli_32-v4
offer key=lipo supplier=Pyrodrone standing=specialist price=23.99 pack=1 pn="GNB 850mAh 4S 15.2V 60C/120C XT30" params={"cells":"4","capacity_mah":"850","c_rating":"60"} date=2026-12-12 kind=datasheet url=https://pyrodrone.com/products/gaoneng-gnb-850mah-4s-15-2v-60c-120c-xt30
offer key=lipo supplier=Pyrodrone standing=specialist price=23.99 pack=1 pn="Pyrodrone Graphene 1100mAh 4S 14.8V 75C XT30, SKU F12-8693" params={"cells":"4","capacity_mah":"1100","c_rating":"75"} date=2026-12-12 kind=datasheet url=https://pyrodrone.com/products/pyrodrone-graphene-1100mah-4s-14-8v-75c-xt30
offer key=hglrc_zeus_nano_350mw supplier=RaceDayQuads standing=specialist price=22.99 pack=1 pn="HGLRC Zeus Nano 350mW 5.8GHz VTX U.FL" date=2026-12-12 kind=datasheet url=https://www.racedayquads.com/products/hglrc-zeus-nano-25-350mw-5-8ghz-16x16-20x20-25x25-vtx-u-fl
...
```

```
$ anyshape bom
made key=design:camera_cradle name="TPU cradle for a 14 mm nano camera" qty=1 unit=0.22 ext=0.22 kind=estimate process=fdm
made key=design:frame name="X frame printed solid" qty=1 unit=2.06 ext=2.06 kind=estimate process=fdm
made key=design:motor_pad name="Soft TPU pad under a motor" qty=4 unit=0.06 ext=0.24 kind=estimate process=fdm
bought key=betafpv_literadio_4_neo qty=1 unit=32.99 ext=32.99 supplier=BetaFPV standing=maker pn="LiteRadio 4 Neo, Mode 2, SKU 01080017_1" date=2026-12-12 kind=datasheet
...
total made=2.52 bought=336.66 total=339.18 budget=350 left=10.82
$ anyshape bom ground
bought key=betafpv_literadio_4_neo qty=1 unit=32.99 ext=32.99 supplier=BetaFPV standing=maker pn="LiteRadio 4 Neo, Mode 2, SKU 01080017_1" date=2026-12-12 kind=datasheet
bought key=eachine_rotg02 qty=1 unit=29.99 ext=29.99 supplier=Walmart standing=major pn="FPV Mini 5.8G 150CH UVC receiver, item 10888670447" date=2026-12-12 kind=estimate
total made=0 bought=62.98 total=62.98
$ anyshape bom --csv | tail -1
file path=out/bom.csv rows=19
$ anyshape make
make path=quad/frame material=PETG process=fdm usd=2.34 h=3.02 why="the design names fdm; sla would cost 1.90 USD" alt=sla:1.9,sls:13.31,cnc:56.93
file path=quad/frame file=out/print/parking_drone-quad-frame.3mf
file path=quad/frame file=out/print/parking_drone-quad-frame.stl
make path=quad/pad1 qty=4 also=quad/pad2,quad/pad3,quad/pad4 material=TPU95A process=fdm usd=0.06 h=0.09 why="the design names fdm" alt=sls:3.15
...
total parts=6 distinct=3 usd=2.86 kind=estimate rates=hobby by="own machine"
$ anyshape print --no-slice
print path=quad/frame up=+Z size=142.2,142.2,6 fits=true g=39.08 h=3.02 kind=computed overhang_mm2=17.1 support_cm3=0.1
file path=quad/frame file=out/print/parking_drone-quad-frame.3mf
file path=quad/frame file=out/print/parking_drone-quad-frame.stl
file path=quad/frame file=out/print/parking_drone-quad-frame.gcode
...
total parts=6 g=44.1 h=3.77 kind=computed
$ anyshape export --step --stl
files format=step dir=out/step n=15 bytes=1454111 cached=15 assembly=out/step/parking_drone.step
files format=stl dir=out/stl n=3 bytes=903852 cached=3
export files=18 cached=18 bytes=2357963 ms=7
$ anyshape draw quad/frame
drawing path=quad/frame sheet=A3 scale=1:1 holes=24 files=out/drawings/parking_drone-quad-frame.pdf,out/drawings/parking_drone-quad-frame.svg,out/drawings/parking_drone-quad-frame.dxf
$ anyshape report
file path=out/report.html bytes=1214512
file path=out/report.md bytes=39275
file path=out/report.pdf bytes=612371
report path=out/report.html gaps=0 errors=0
```

## 9. With the person

```
open [--sheet]                 the window; --sheet puts the materials sheet beside the model
view focus|select|hide|show|isolate PATH ... | section x=10|off | explode K | camera VIEW | zoom in|out|K | fit | shot [FILE]
selection                      what the person has selected: paths, face, edge, point
note add TEXT [--path P --face N --at x,y,z] | list [--all] | resolve ID
```

`anyshape open` starts the application process and opens the window: the native app when
`dist/AnyShape.app` is built, else a browser tab on `127.0.0.1`. Everything the person does there is
one of the verbs above, shown in the window's console, so the agent can read it and do the same.
The mouse and the keys are listed in the [README](../README.md#by-hand-in-the-window).
In the native app, Command K is the palette, Shift Command C runs `check`, Command F fits, and
Command 0, 1, 7, 3 are the iso, front, top and right views. Opened by `anyshape open`, it asks for
no folder permission; File > Open or a folder dropped on its icon does. `view` and `selection`
need an open window and say so otherwise:

```
$ anyshape view fit
error code=view.no_window msg="no window is open" hint="anyshape open"
$ anyshape selection
error code=view.no_window msg="no window is open" hint="anyshape open"
$ anyshape note add "make the cap a snap fit" --path cap
note id=n1 by=agent path=cap text="make the cap a snap fit"
$ anyshape note list
note id=n1 by=agent path=cap text="make the cap a snap fit"
$ anyshape note resolve n1
note id=n1 by=agent path=cap resolved=2026-12-12T07:23:07 text="make the cap a snap fit"
$ anyshape stop
stop state=off
```

## 10. Work like this

1. Write the gap and the budget first (`new --gap --budget`). Every number from the world carries
   its source and kind.
2. Build small, look (`tree`, `render`), then grow. Use `set` for sizes: it morphs the whole tree.
3. `check` after every change that matters; fix errors before warnings; read each hint.
4. `bom` against the budget; source each bought item with supplier, price, link and date.
5. `report` when it holds together, then `open --sheet` for the person.

Files land in `out/`: `step/ stl/ 3mf/ dxf/ gltf/ drawings/ renders/ print/ sim/ bom.csv
report.html`.
