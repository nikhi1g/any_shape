# A tour of Any Shape

One design from a prompt to parts, then the ways to work, with real output. Installing: [README](../README.md).

## First run

Outputs are real; `...` marks lines left out.

```
$ anyshape new wedge --from part --budget 5 --gap 'a door blows shut; hold it open'
new dir=wedge template=part root=design:wedge budget_usd=5
$ cd wedge
$ anyshape build
built path=/ definition=design:wedge ms=3.5
build rev=d6d6d689f8cb7a8b nodes=1 parts=1 shapes=1 built=1 errors=0 warns=0 ms=728.2
$ anyshape set width=80 hole=0
set target=.width value=80 was=60
set target=.hole value=0 was=6
$ anyshape check
error code=budget.over msg="total is 14.12 USD, 9.12 over the budget" value=14.12 limit=5 unit=USD kind=estimate hint="dearest: design:wedge 14.12; swap one or raise the budget"
summary errors=1 warns=0 infos=7 hidden="7 (--all)" checks=16 ms=892 slowest=budget:30ms
```

The part is priced at a print service's rates by default. Printed at home it fits:

```
$ anyshape project settings.fab.rate_set=hobby
project changed=settings.fab.rate_set
$ anyshape check --only budget
info code=budget.extras msg="shipping and tax not included" kind=computed hint="set settings.bom.shipping_usd and settings.bom.tax_rate"
info code=budget.ok msg="total 1.31 USD, 3.69 left" value=1.31 limit=5 unit=USD kind=estimate
summary errors=0 warns=0 infos=2 checks=1 ms=767 slowest=budget:28ms
$ anyshape print
print path=/ up=+Z size=80,40,20 fits=true g=24.67 h=1.57 kind=computed
file path=/ file=out/print/wedge.3mf
file path=/ file=out/print/wedge.stl
file path=/ file=out/print/wedge.gcode
total parts=1 g=24.7 h=1.57 kind=computed
```

Then `anyshape open` shows the part in the window. `anyshape guide` is the whole working guide in
under 120 lines; [docs/guide.md](guide.md) is its long form, with every verb run on a real design. New to CAD?
Start with [the first ten minutes by hand](tutorial_hand.md).

## From prompt to parts: `examples/parking_drone`

The prompt: *"a drone which weighs 250 grams and has a camera on it because the purpose of it is
to look at parking lots to see which are available."* Budget: 350 USD. Every output below is a
real run of the design in [examples/parking_drone](../examples/parking_drone/).

**1. The gap and the budget come first.**

```
$ anyshape new parking_drone --from assembly --budget 350 --gap "a drone which weighs 250 grams and has a camera on it because the purpose of it is to look at parking lots to see which are available."
new dir=parking_drone template=assembly root=design:parking_drone budget_usd=350
```

**2. The agent writes `design.py`.** Made parts are functions with ranged parameters; bought parts
are `buy()` with the mass and pins read from listings; what the design must do is a
`@requirement`, computed with the engineering formulas of `anyshape calc`.

```python
@assembly
def quad(reach=P(85.0, 70, 110, "mm"), cam_tilt=P(45.0, 0, 80, "deg"), battery_mah=P(850.0, 450, 1300, "mAh")):
    a = Assembly()
    f = a.add("frame", frame(reach=reach))
    for i in range(1, 5):
        pad = a.add(f"pad{i}", motor_pad(), at=f[f"m{i}"])
        mot = a.add(f"motor{i}", buy("outrunner_1404", mass_g=8.7, pins=MOTOR_PINS), at=pad["top"], port="base")
        ...
    a.wire("battery.out", "plug.in", awg=16)
    ...

@requirement
def hover_endurance(design):
    "Hover for at least 10 minutes on one pack (calc hover_power, then battery_endurance)."
```

**3. Build, look, check.**

```
$ anyshape build
built path=quad/frame definition=design:frame ms=150.3
built path=quad/pad1 definition=design:motor_pad ms=8
built path=quad/motor1 definition=catalog:outrunner_1404 ms=3.3
...
build rev=f5a83e48bf11c797 nodes=27 parts=24 shapes=15 built=15 errors=0 warns=0 ms=1012.9
$ anyshape render --view iso
render file=out/renders/parking_drone-iso.png px=1400x1000
done files=1 ms=324
```

```
$ anyshape check --only requirements
warn code=requirement.unverified msg="what_the_budget_assumes: not in the bill: a 4S LiPo balance charger, a USB-C charger for the radio, an Android phone with USB OTG and UVC video (the receiver does not work with iPhones), a soldering iron, and a 3D printer with PETG and TPU 95A. Shipping and tax are not included either." kind=estimate hint="if any is missing, price it with `anyshape source add` and recheck the budget"
warn code=requirement.unverified path=quad msg="flying_rules: not verified. The 350 mW analog video transmitter is commonly said to need an amateur radio licence in the US (estimate, not read from the FCC rules); `check rules` gives the mass class, registration, Remote ID and flight over people" value=186.5 limit=250 unit=g kind=estimate hint="read the rules where it will fly before the first flight; docs/research/rules_drones.md"
info code=requirement.ok path=quad msg="mass_with_battery: 186.5 g with battery and 12 g of hardware (estimate)" value=186.517 limit=250 unit=g kind=estimate
info code=requirement.ok path=quad msg="thrust_to_weight: 257 g per motor from 57 W of shaft power (bench says 255 g); hover needs 18 % of full thrust, about 43 % throttle (estimate)" value=5.51 limit=2 kind=estimate
info code=requirement.ok path=quad msg="what_the_guards_cost: no guards on this variant; the four props are bare (`anyshape config load guarded` mounts four)" kind=computed
info code=requirement.ok path=quad msg="hover_endurance: 18.0 min at 33.6 W with the drive derated below the bench's range, 23.1 min at 26.1 W on the bench's efficiency; 80 % of 850 mAh" value=17.969 limit=10 unit=min kind=estimate
info code=requirement.ok path=quad msg="props_clear: 18.6 mm between neighbouring 4 in discs" value=18.608 limit=10 unit=mm kind=computed
info code=requirement.ok path=quad msg="arm_stiff_enough: 1.59 mm and 3.0 MPa at 2.52 N on a 85 mm arm" value=1.592 limit=2 unit=mm kind=computed
info code=requirement.ok path=quad msg="stands_when_landed: tips at 15 deg of ground slope" value=8.72 limit=0 unit=mm kind=estimate
info code=requirement.ok path=quad msg="arm_resonance_clear_of_hover: arm f1 72 Hz; rotor 217 Hz and blade pass 433 Hz at hover (estimate); the motors pass through f1 while spinning up, which the flight controller's filters must handle" value=0.666 limit=0.2 kind=estimate
info code=requirement.ok path=quad msg="can_tell_a_stall_is_taken: a stall is 11 by 16 px at the picture's centre, seen from 57 m (40 m up, camera 45 deg down); farther stalls get fewer" value=11.031 limit=8 unit=px kind=estimate
summary errors=0 warns=2 infos=9 checks=1 ms=1035 slowest=requirements:110ms
```

Every number says what it is: `computed`, `datasheet`, `measured` or `estimate`.

**4. Change it at any level.** A leaf parameter (thinner arms) breaks a requirement, and the check
says so; `undo` takes it back. A root parameter (a bigger pack) morphs the whole design.

```
$ anyshape set quad/frame.arm_t=4
set target=quad/frame.arm_t value=4 was=6
$ anyshape check --only requirements
error code=requirement.fail path=quad msg="arm_stiff_enough: 5.37 mm and 6.7 MPa at 2.52 N on a 85 mm arm" value=5.373 limit=2 unit=mm kind=computed hint="change the quad until arm_stiff_enough holds"
...
$ anyshape undo
undo step=1 did="set quad/frame.arm_t=4" by=cli at=2026-12-12T07:22:36 changed=set
$ anyshape set battery_mah=1300
set target=.battery_mah value=1300 was=850
$ anyshape check --only requirements | grep -E 'mass_with|hover_endurance'
info code=requirement.ok path=quad msg="mass_with_battery: 225.2 g with battery and 12 g of hardware (estimate)" value=225.164 limit=250 unit=g kind=estimate
info code=requirement.ok path=quad msg="hover_endurance: 21.3 min at 43.4 W with the drive derated below the bench's range, 27.6 min at 33.4 W on the bench's efficiency; 80 % of 1300 mAh" value=21.281 limit=10 unit=min kind=estimate
$ anyshape undo
undo step=1 did="set battery_mah=1300" by=cli at=2026-12-12T07:22:39 changed=set
```

**5. What to buy.** An offer is read from a real listing and recorded with its date; `bom` totals
it against the budget. An offer added with `--kind listing` is kept as kind `datasheet`, the
seller's own figure.

```
$ anyshape source add lipo --supplier Pyrodrone --price 23.99 --pn "GNB 850mAh 4S 15.2V 60C/120C XT30" --url https://pyrodrone.com/products/gaoneng-gnb-850mah-4s-15-2v-60c-120c-xt30 --date 2026-12-12 --kind listing
offer key=lipo supplier=Pyrodrone standing=specialist price=23.99 pack=1 pn="GNB 850mAh 4S 15.2V 60C/120C XT30" date=2026-12-12 kind=datasheet url=https://pyrodrone.com/products/gaoneng-gnb-850mah-4s-15-2v-60c-120c-xt30
$ anyshape bom
made key=design:camera_cradle name="TPU cradle for a 14 mm nano camera" qty=1 unit=0.22 ext=0.22 kind=estimate process=fdm
made key=design:frame name="X frame printed solid" qty=1 unit=2.06 ext=2.06 kind=estimate process=fdm
made key=design:motor_pad name="Soft TPU pad under a motor" qty=4 unit=0.06 ext=0.24 kind=estimate process=fdm
bought key=betafpv_literadio_4_neo qty=1 unit=32.99 ext=32.99 supplier=BetaFPV standing=maker pn="LiteRadio 4 Neo, Mode 2, SKU 01080017_1" date=2026-12-12 kind=datasheet
...
total made=2.52 bought=336.66 total=339.18 budget=350 left=10.82
```

**6. What to make.** Print files with orientation, filament and time; drawings for a shop; models
for any CAD; the wiring.

```
$ anyshape print
print path=quad/frame up=+Z size=142.2,142.2,6 fits=true g=39.08 h=3.02 kind=computed overhang_mm2=17.1 support_cm3=0.1
file path=quad/frame file=out/print/parking_drone-quad-frame.3mf
...
total parts=6 g=44.1 h=3.77 kind=computed
$ anyshape draw --all
drawing path=/ sheet=A3 scale=1:5 items=14 files=out/drawings/parking_drone.pdf,out/drawings/parking_drone.svg,out/drawings/parking_drone.dxf
drawing path=quad/frame sheet=A3 scale=1:1 holes=24 files=out/drawings/parking_drone-quad-frame.pdf,out/drawings/parking_drone-quad-frame.svg,out/drawings/parking_drone-quad-frame.dxf
drawing path=quad/pad1 sheet=A3 scale=5:1 holes=5 files=out/drawings/parking_drone-quad-pad1.pdf,out/drawings/parking_drone-quad-pad1.svg,out/drawings/parking_drone-quad-pad1.dxf
drawing path=quad/cam_cradle sheet=A3 scale=2:1 holes=1 details=A(5:1) files=out/drawings/parking_drone-quad-cam_cradle.pdf,out/drawings/parking_drone-quad-cam_cradle.svg,out/drawings/parking_drone-quad-cam_cradle.dxf
$ anyshape export --all
skip path=/ format=dxf why="every made part is printed"
files format=step dir=out/step n=15 bytes=1454111 assembly=out/step/parking_drone.step
...
export files=51 bytes=5016254 ms=674
$ anyshape wire diagram
file path=out/wiring.svg nets=12
```

**7. The materials sheet.** One document: the gap, the design, the bill of materials, how each
part is made, every check with its number and limit, and what was not verified.

```
$ anyshape report
file path=out/report.html bytes=1214510
file path=out/report.md bytes=39273
file path=out/report.pdf bytes=612370
report path=out/report.html gaps=0 errors=0
```

Then `anyshape open --sheet` shows the model with the sheet beside it.

## Three ways to work

**By prompt.** An agent, or a person at the terminal, starts from the request in its own words.
`new --prompt` picks the template and writes the gap, the budget and a failing requirement for
each number in the request, then prints the next five commands; the agent writes `design.py` (or
builds with `shape`) until `check` passes. [docs/tutorial_agent.md](tutorial_agent.md) walks
through it.

```
$ anyshape new tray --prompt "a tray for 12 AA cells, under 20 dollars"
new dir=tray template=scene root=scene budget_usd=20 budget_from=prompt
stub name=cost_20_usd value=20 unit=USD sense="<=" text="20 dollars"
next step=1 cmd="anyshape -C tray check" why="1 stub in design.py fails until its body is written"
...
```

**By hand, then refined by an agent.** A person roughs the part out in the window or with
`shape`; `shape refine` proposes a clean part (sharp edges filleted, holes snapped to metric
sizes, round sizes, thin walls thickened), each change with its reason, and `--apply` keeps them as undo steps. `shape code`
turns the result into a parametric `@part` the agent can carry on with. The section "By hand, in
the window" below runs this.

**By hand.** `anyshape open` and the tools of the window: sketch, extrude, holes, mates, the
inspector. Every action is an `anyshape` verb, so nothing is lost when an agent joins later.
[docs/tutorial_hand.md](tutorial_hand.md) is the first ten minutes.

## What a finished design hands over

| Command | Hands over |
|---|---|
| `bom` | the bill: every bought part with supplier, part number, price, link and the date read |
| `spec --all` | a spec sheet per part, `out/spec/`: pictures, size, mass, material, holes, tolerances, price, checks |
| `draw --all` | drawings with an isometric view and the shop views, dimensioned, as PDF, SVG and DXF |
| `assemble` | the assembly steps in build order, each with its picture, parts, tool and torque |
| `make --package` | the order package, `out/orders/`: a folder per way of making, ready for a shop or service |
| `report` | the report: the gap, the design, the bill, how each part is made, every check, what was not verified |

## By hand, in the window

`anyshape open` opens the window on the project: the native app when `dist/AnyShape.app` is
built, else a browser tab on `127.0.0.1`. The top bar holds the budget meter, the tools,
section, explode, undo and redo. The tree zooms into any level and shows each node's mass and cost;
the inspector edits the selected node's parameters, joint and making; the bottom tabs hold the
findings, bill of materials, console, notes, the sheet and the files. Drag a primitive or a library
part from the palette into the view, move and size it by its handles, sketch a profile and pull it up.

| Mouse | Does | Mouse | Does |
|---|---|---|---|
| click, Shift click | select, add or take away | drag a part | move it; Alt, a copy |
| drag empty space | orbit; with Shift, select by box | drag a handle | size (Shift: evenly), lift, turn; click its number to type |
| middle drag | pan | scroll | zoom toward the pointer |

| Key | Does | Key | Does |
|---|---|---|---|
| arrows, Shift arrows | move one snap step, ten | Ctrl Up, Down | the same in height |
| D | drop to the plane | L | align |
| Cmd C, V, D | copy, paste, duplicate (again: repeats the move) | Cmd A, Delete | select all, remove |
| H, S, T | hole, solid, see-through | Cmd G, Shift Cmd G | group, ungroup |
| Ctrl H, Shift Ctrl H | hide, show all | Shift I, Cmd L | isolate, lock |
| I, N, J | measure, note, mate | X, Shift E | section, explode |
| 0 1 7 3, F | iso, front, top, right; fit | S, C, Y | in a sketch: rectangle, circle, polygon |
| / , Shift L | find a part, search the library | ?, Cmd Z | every action and key by name, undo (Shift redoes) |

Every hand action is an `anyshape` verb, shown in the console. The agent reads what the person
picked with `anyshape selection` and what they asked with `anyshape note list`, and the same build
works from the terminal:

```
$ anyshape new bracket --budget 10
new dir=bracket template=scene root=scene budget_usd=10
$ cd bracket
$ anyshape shape new plate --material PETG --process fdm
ok name=plate
$ anyshape shape add plate box size=40,20,5
ok id=a1
shape name=plate ops=1 volume_mm3=4000 size=40,20,5
$ anyshape shape add plate hole size=M3 kind=counterbore pos=12,0,5
ok id=a2
shape name=plate ops=2 volume_mm3=3872.7 size=40,20,5
$ anyshape add '' plate shape:plate pos=0,0,10
added path=plate use=shape:plate
$ anyshape shape refine plate
change what=fillet id=a3 do="op=fillet r=1 edges={\"near\":[[-20,-10,2.5],[-20,10,2.5],[20,-10,2.5],[20,10,2.5]]}" reason="4 sharp outside vertical edges: a 1 mm fillet takes the sharp corner off and the stress out of it"
change what=chamfer id=a4 do="op=chamfer d=0.5 edges=bottom" reason="a printed part: a 0.5 mm chamfer on the edges on the bed keeps the first layer's spread (elephant foot) inside the outline"
refine name=plate changes=2 kept=0 applied=false hint="anyshape shape refine plate --apply writes them, one undo step each"
$ anyshape shape code plate
from anyshape import P, part


@part(material='PETG', process='fdm')
def plate(width=P(40, 10, 160, 'mm'), depth=P(20, 5, 80, 'mm'), height=P(5, 1.25, 20, 'mm')):
    "Promoted from the hand-built shape plate."
    from build123d import (Align, Box, Cylinder, Pos)
    BASE = (Align.CENTER, Align.CENTER, Align.MIN)  # centred in X and Y, sitting on Z = 0
    TOP = (Align.CENTER, Align.CENTER, Align.MAX)
    # a1 box
    body = Box(width, depth, height, align=BASE)
    # a2 hole M3 counterbore, through
    body = body - Pos(12, 0, height) * (Cylinder(1.7, 118) + Pos(0, 0, 1) * Cylinder(3.25, 4.4, align=TOP))
    return body
```

`shape refine` proposes the changes with their reasons; `shape code` prints the equivalent `@part`,
so a rough build by hand becomes a parametric part.

## Examples

|   |   |   |
|---|---|---|
| <a href="../examples/arm_chain"><img src="img/arm_chain.png" width="260" alt="arm_chain"><br>arm_chain</a> | <a href="../examples/butter_robot"><img src="img/butter_robot.png" width="260" alt="butter_robot"><br>butter_robot</a> | <a href="../examples/cart_tug"><img src="img/cart_tug.png" width="260" alt="cart_tug"><br>cart_tug</a> |
| <a href="../examples/doorstop"><img src="img/doorstop.png" width="260" alt="doorstop"><br>doorstop</a> | <a href="../examples/glider"><img src="img/glider.png" width="260" alt="glider"><br>glider</a> | <a href="../examples/laundry_arm"><img src="img/laundry_arm.png" width="260" alt="laundry_arm"><br>laundry_arm</a> |
| <a href="../examples/pan_tilt_camera"><img src="img/pan_tilt_camera.png" width="260" alt="pan_tilt_camera"><br>pan_tilt_camera</a> | <a href="../examples/paper_towel_holder"><img src="img/paper_towel_holder.png" width="260" alt="paper_towel_holder"><br>paper_towel_holder</a> | <a href="../examples/parking_drone"><img src="img/parking_drone.png" width="260" alt="parking_drone"><br>parking_drone</a> |
| <a href="../examples/rc_car"><img src="img/rc_car.png" width="260" alt="rc_car"><br>rc_car</a> | <a href="../examples/sensor_board"><img src="img/sensor_board.png" width="260" alt="sensor_board"><br>sensor_board</a> |  |

## The map of the code

| Path | What |
|---|---|
| `anyshape/api.py` | how a design is written: `@part`, `@assembly`, `@reference`, `buy`, `ref`, `P`, joints, `@requirement` |
| `anyshape/model.py`, `project.py`, `context.py` | the evaluated tree, the project folder, what a command receives |
| `anyshape/cli.py`, `commands/` | the `anyshape` command; one file per verb |
| `anyshape/app/` | the application process (one per project, kernel warm) and the window (`ui/`) |
| `anyshape/core/` | evaluation, caches, frames, meshes |
| `anyshape/direct/` | modeling by hand: ops, sketch constraints, mates, edits, refining, promotion to code |
| `anyshape/lib/` | bought parts, real-world references, materials, processes |
| `anyshape/check/` | clash, clearance, joints, parameters, requirements, safety, flying rules, strength, tolerance stacks |
| `anyshape/sim/` | formulas (`calc`), statics, finite elements, kinematics, closed loops, dynamics, controllers, robot models |
| `anyshape/elec/` | nets, power budget, wiring diagram, pin map, harness, firmware, routed boards (KiCad, Gerber) |
| `anyshape/bom/`, `fab/` | bill of materials, offers, sourcing, adhesives; how each part is made, cost, finishes, printing, the order package |
| `anyshape/export/`, `render/`, `draw/`, `report/` | model files and sheet nesting, pictures, drawings, the report, spec sheets, assembly steps |
| `macos/` | the native window |
| `docs/` | the contract, the guide's long form, research notes with their sources, tools and licences |
| `examples/` | complete designs, driven only through the commands; also the acceptance tests |
| `tests/` | one file per module |

The system contract every module is built against is [design.md](design.md). [skill/SKILL.md](../skill/SKILL.md) tells a coding agent
in any terminal that the command exists.

## Limits

- Prices are only as fresh as the date beside them. `source find` makes search links and reads
  nothing from the web; a person or agent reads the listing and records it with `source add`.
- Many numbers are estimates and say so: print cost and time without the slicer, masses of parts
  the catalog lacks, propeller efficiency. The flight numbers come from momentum theory, not from
  a flight. A design is shown to work only by the checks that ran on it, and the report lists the
  rest as not verified.
- Simulation goes as far as the function needs: formulas, statics, linear finite elements, joint
  kinematics and rigid-body dynamics. There is no fluid flow (rotor thrust comes from momentum
  theory) and no thermal field (one lumped heat formula); nothing simulates a flight.
- Tested on macOS only. The window needs a WebGL browser or the native app.

Known and open:

- A grip is not modelled: nothing says an object held in a gripper stops its joint, the controller
  simulator cannot test a grip, and `new --prompt` picks the arm template for a gripper.
- Pinch warnings on a closed loop are also read at poses the loop never reaches, so a four-bar
  shows more of them than it has.
- A drawing can leave a feature without callouts (a boss on a plate); check the shop views
  before sending them.
- Firmware does not know that two RP2040 pins of one PWM slice share a frequency.
- Some window details are open: prices in the tree, a joint that moves only on release, overhang
  faces not marked.
- An error repeats a very long argument in full.
