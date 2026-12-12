# A tour of Any Shape

One design from a prompt to parts, then the ways to work, with real output. Installing: [README](../README.md).

## First run

Outputs are real; `...` marks lines left out.

```run . grep=^(new|built|build|set|error|summary)
anyshape new wedge --from part --budget 5 --gap 'a door blows shut; hold it open'
cd wedge
anyshape build
anyshape set width=80 hole=0
anyshape check
```

The part is priced at a print service's rates by default. Printed at home it fits:

```run wedge
anyshape project settings.fab.rate_set=hobby
anyshape check --only budget
anyshape print
```

Then `anyshape open` shows the part in the window. `anyshape guide` is the whole working guide in
under 120 lines; [docs/guide.md](guide.md) is its long form, with every verb run on a real design. New to CAD?
Start with [the first ten minutes by hand](tutorial_hand.md).

## From prompt to parts: `examples/parking_drone`

The prompt: *"a drone which weighs 250 grams and has a camera on it because the purpose of it is
to look at parking lots to see which are available."* Budget: 350 USD. Every output below is a
real run of the design in [examples/parking_drone](../examples/parking_drone/).

**1. The gap and the budget come first.**

```run new
anyshape new parking_drone --from assembly --budget 350 --gap "a drone which weighs 250 grams and has a camera on it because the purpose of it is to look at parking lots to see which are available."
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

```run parking_drone head=3 tail=1
anyshape build
anyshape render --view iso
```

```run parking_drone
anyshape check --only requirements
```

Every number says what it is: `computed`, `datasheet`, `measured` or `estimate`.

**4. Change it at any level.** A leaf parameter (thinner arms) breaks a requirement, and the check
says so; `undo` takes it back. A root parameter (a bigger pack) morphs the whole design.

```run parking_drone head=1
anyshape set quad/frame.arm_t=4
anyshape check --only requirements
anyshape undo
anyshape set battery_mah=1300
anyshape check --only requirements | grep -E 'mass_with|hover_endurance'
anyshape undo
```

**5. What to buy.** An offer is read from a real listing and recorded with its date; `bom` totals
it against the budget. An offer added with `--kind listing` is kept as kind `datasheet`, the
seller's own figure.

```run parking_drone head=4 tail=1
anyshape source add lipo --supplier Pyrodrone --price 23.99 --pn "GNB 850mAh 4S 15.2V 60C/120C XT30" --url https://pyrodrone.com/products/gaoneng-gnb-850mah-4s-15-2v-60c-120c-xt30 --date 2026-12-12 --kind listing
anyshape bom
```

**6. What to make.** Print files with orientation, filament and time; drawings for a shop; models
for any CAD; the wiring.

```run parking_drone head=2 tail=1
anyshape print
anyshape draw --all
anyshape export --all
anyshape wire diagram
```

**7. The materials sheet.** One document: the gap, the design, the bill of materials, how each
part is made, every check with its number and limit, and what was not verified.

```run parking_drone
anyshape report
```

Then `anyshape open --sheet` shows the model with the sheet beside it.

## Three ways to work

**By prompt.** An agent, or a person at the terminal, starts from the request in its own words.
`new --prompt` picks the template and writes the gap, the budget and a failing requirement for
each number in the request, then prints the next five commands; the agent writes `design.py` (or
builds with `shape`) until `check` passes. [docs/tutorial_agent.md](tutorial_agent.md) walks
through it.

```run . head=3
anyshape new tray --prompt "a tray for 12 AA cells, under 20 dollars"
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

```run .
anyshape new bracket --budget 10
cd bracket
anyshape shape new plate --material PETG --process fdm
anyshape shape add plate box size=40,20,5
anyshape shape add plate hole size=M3 kind=counterbore pos=12,0,5
anyshape add '' plate shape:plate pos=0,0,10
anyshape shape refine plate
anyshape shape code plate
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
