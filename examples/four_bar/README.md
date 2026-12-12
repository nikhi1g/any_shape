# four_bar

A crank-rocker linkage on a printed bench plate: a TT gearmotor under the plate turns a 30 mm crank,
a 90 mm coupler drives a 70 mm rocker, and the rocker swings to and fro. Pivots 100 mm apart. The
bars are flat PETG prints in two layers, pinned with M3 screws on washers. Budget $100.

The design tree is a tree (base, crank, coupler; base, rocker). The loop is closed where it is
added: `a.add("coupler", ..., close=("rocker", "tip_under"))` pins the coupler's far end to the
rocker, and the simulator holds that pin with an equality connect (`anyshape/sim/loops.py`).

## Requirements (anyshape check, 2026-12-12)

| requirement | result | basis |
| --- | --- | --- |
| `rocker_swings_50_deg` | holds: 51.8 deg | law of cosines at the two dead points, on the link lengths read from the built design (computed) |
| `loop_closes_as_built` | holds: 0.000 mm | the coupler's far pin against the rocker's tip at the built pose (computed) |

`check` exits 0 with two warnings, both pinch points read at poses the linkage takes: the crank is
swept a full turn and the coupler and rocker are solved at each pose to keep the pin shut. The
coupler closes to 2.5 mm over the motor's shaft and the rocker to 11.4 mm from the motor, both at
crank 210 deg (estimate: least distance between the parts, ISO 13854 finger gap 25 mm). A guard or a
finger rule is needed in use. The pin between the coupler and the rocker is a scissor too, but the
two bars stay 0.5 mm apart there at every pose, which the check does not read as a pinch (the
`ponytail:` in `anyshape/check/safety.py`).

## The loop in the simulator

`tests/test_dyn_loops.py` runs the crank at 360 deg/s for 1.5 s (more than one turn) with the
base bolted to the bench (`sim.base` fixed). Measured in the simulator at 1 ms steps: the held pin
opens at most 0.31 mm, and the rocker swings 51.76 deg, against 51.77 deg from the law of cosines.
With the closure removed the rocker does not move at all: the loop is what drives it.

## Numbers and their sources

| number | value | kind | source |
| --- | --- | --- | --- |
| TT motor stall torque | 0.078 N m at 6 V | datasheet | Adafruit 3777 product page (catalog `tt_motor`) |
| TT motor no-load speed | 250 rpm at 6 V | datasheet | same |
| crank joint effort, speed | 0.039 N m, 750 deg/s | computed | half stall on the straight torque-speed line |
| washer thickness | 0.5 mm | estimate | DIN 125 M3 |
| pin hold stiffness | time constant 2 ms | measured | 0.02 s (the simulator's default) lets the pin open 5.7 mm; 2 ms, 0.25 to 0.31 mm |
