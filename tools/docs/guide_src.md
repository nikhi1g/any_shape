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

```run paper_towel_holder head=6
anyshape --help
anyshape set --help
anyshape set base.diameter=250; echo "exit=$?"
anyshape --json tree cap
```

`-C DIR` runs on the project in `DIR` from anywhere. `batch` runs many commands in one call, which
is the fewest round trips for an agent; each is followed by a `batch` record with its exit code and
time:

```run paper_towel_holder
printf 'tree cap\nshow cap\n' | anyshape batch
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

```run .
anyshape new lamp --from assembly --budget 25 --gap "a desk lamp arm I can turn"
ls -A lamp
cat lamp/design.py
```

`--prompt` starts from the request itself, read by rules, not by a model. The first word that names
a template picks it (drone, car, arm, board, plane, robot; else a scene), the text becomes the gap,
a dollar amount the budget, and every number with a unit (250 grams, 300 mm, 10 minutes, 2S, 5 V)
a `@requirement` stub in `design.py` that fails until its body is written, so no number from the
request passes unchecked. `--from` and `--budget` win over the words. It ends with the next five
commands to run.

```run .
anyshape new parking --prompt "a drone of 250 grams with a camera, to look at parking lots; budget 350 dollars"
```

```run lamp
anyshape project
anyshape project budget=30 settings.fab.rate_set=hobby
anyshape project budget=-
anyshape project agents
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

```run paper_towel_holder
anyshape check --only budget
anyshape project settings.bom.shipping_usd=8 settings.bom.tax_rate=0.0825
anyshape check --only budget
anyshape undo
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

```run .
anyshape new rover --budget 40
```

Then `rover/design.py`:

```file rover/design.py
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

```run rover
anyshape project root=design:rover
anyshape build
anyshape tree
anyshape check --only requirements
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

```run paper_towel_holder
anyshape build
anyshape tree
anyshape show base
anyshape measure base
anyshape measure base post
anyshape measure base --section z=3
anyshape render --view iso
anyshape render --view iso --explode 1 --labels
anyshape render base --section x=0 --view front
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

```run paper_towel_holder
anyshape set roll_length=230
anyshape set base.diameter=205
anyshape set base.diameter=250
anyshape unset base.diameter
anyshape swap post design:tapered_post
anyshape tree --depth 1
anyshape swap post --clear
anyshape undo
anyshape redo
anyshape config list
anyshape config load wide_base
anyshape config save mine
```

`pose` moves joints, clamped to their limits; with no arguments it lists them. On the pan and tilt
camera:

```run pan_tilt_camera
anyshape pose
anyshape pose pan=30 pan/tilt=-20
anyshape pose pan=120
anyshape pose --reset
```

## 6. By hand

New to CAD? Start with [the first ten minutes by hand](tutorial_hand.md).

```
shape new NAME [--material M --process P] | list | show NAME | ops | code NAME | rm NAME
shape add NAME OP k=v ... | edit NAME ID k=v ... | del NAME ID | mv NAME ID INDEX
shape sketch NAME ID [add WORDS | set N VALUE | del N | infer]
shape refine NAME [--apply]
add PARENT NAME USE [pos=x,y,z rot=rx,ry,rz qty=N k=v ...] | remove PATH
place PATH pos=x,y,z [rot=rx,ry,rz] | place PATH --clear
place PATH flush=FACE,OTHER:FACE [offset=MM] [flip=true]         hold PATH's flat face on OTHER's
place PATH concentric=HOLE,OTHER:HOLE [offset=MM] [flip=true]    line PATH's hole or shaft up with OTHER's
```

What the hand builds in the window is data in `anyshape.json`, and these commands edit the same
data. A shape is a list of ops applied in order to one body; `hole=true` makes a primitive cut.

```run . head=12
anyshape new bracket --budget 10
cd bracket
anyshape shape new plate --material PETG --process fdm
anyshape shape add plate box size=60,30,5
anyshape shape add plate hole size=M4 kind=counterbore pos=-20,0,5
anyshape shape add plate hole size=M4 kind=counterbore pos=20,0,5
anyshape shape add plate fillet r=4 edges=vertical
anyshape shape show plate
anyshape shape ops
anyshape add '' plate shape:plate
anyshape add '' plate2 shape:plate pos=0,40,0 rot=0,0,90
anyshape place plate2 pos=0,50,0
anyshape tree
anyshape remove plate2
anyshape shape code plate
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

```run paper_towel_holder grep=^(error|warn|summary)|requirement
anyshape check
```

```run paper_towel_holder
anyshape check --list
anyshape sim tipping --force 5,0,0 --at 0,0,320
```

`calc` holds the formulas a designer reaches for, each with its source and range of validity:
beams, bolts, fits (`press_fit`, `snap_fit_strain`), gears (`gear_train`, `gear_lewis`; spur gears,
racks and belt pulleys are in `lib gear`), a tolerance stack (`calc stack dims="10+-0.1, 20, -29.8"`,
worst case and root sum square, ISO 2768-1 m where a dimension has no tolerance), motors and flight.

```run parking_drone head=4
anyshape calc --list
anyshape calc hover_power --help
anyshape calc hover_power T=0.46 D=101.6
anyshape calc battery_endurance Ah=0.85 V=14.8 P=26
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

```run pan_tilt_camera head=8
anyshape check --only motion
anyshape sim joints
anyshape sim sweep
anyshape sim reach pan/tilt/camera
anyshape sim motors
```

`sim fea` runs linear finite elements on a part: fix a face, load another. Points and boxes are in
the design frame; `port:NAME,R` and `near:x,y,z,R` hold or load a patch (a motor pad:
`--load force:0,0,2.5@port:m1,6`). An assembly of several materials is bonded and reports one row
per part. `sim tipping` counts reference objects resting on the design as payload; `--empty`
leaves them off.

```run paper_towel_holder
anyshape sim fea cap --fixed bottom --load force:0,0,-50@top
```

`wire` is the electronics: the nets, a check of voltages, currents and the battery, a wiring
diagram, a pin map for firmware and a harness cutting list (`wire harness --csv` writes it); `wire board --gerber` writes copper pads
and plated drill files to `out/gerber/`, and `wire board --kicad` the same board to `out/pcb/NAME.kicad_pcb`, each pad on
its net. `wire firmware` writes `out/firmware/main.py` for the controller: its pins, PWM at zero duty held under each
driver's `v_max` cap, and I2C. Pins
come from library entries or `buy(KEY, pins={...})`; signal pins carry `dir` (in, out, io); a wire
takes `awg`, `length`, `join="solder"` and `v_max`. On the parking drone:

```run parking_drone head=6
anyshape wire list
anyshape wire check
anyshape wire diagram
anyshape wire pins
anyshape wire harness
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

```run parking_drone head=5
anyshape lib 1404
anyshape lib --kind materials
anyshape source find xt30
anyshape source list
```

```run parking_drone head=4 tail=1
anyshape bom
anyshape bom ground
anyshape bom --csv | tail -1
anyshape make
anyshape print --no-slice
anyshape export --step --stl
anyshape draw quad/frame
anyshape report
```

## 9. With the person

```
open [--sheet]                 the window; --sheet puts the materials sheet beside the model
view focus|select|hide|show|isolate PATH ... | section x=10|off | explode K | camera VIEW | fit | shot [FILE]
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

```run paper_towel_holder
anyshape view fit
anyshape selection
anyshape note add "make the cap a snap fit" --path cap
anyshape note list
anyshape note resolve n1
anyshape stop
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
