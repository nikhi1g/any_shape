# parking_drone

The gap, in the user's words: *a drone which weighs 250 grams and has a camera on it because the purpose of it is to look at parking lots to see which are available.*

The top [README](../../README.md) walks through this design from the prompt to the parts, with real output.

The design is [design.py](design.py) with the edits in `anyshape.json`; an agent opened here reads
[AGENTS.md](AGENTS.md) first.

## Numbers (2026-12-12, from `tools/examples_table`)

| | |
|---|---|
| parts | 25 |
| take-off mass | 187 g, estimate, 12 g of unmodeled hardware in (`anyshape check`: rules.mass and mass_with_battery read the same roll-up); with the ground station 427 g (`anyshape tree`) |
| cost | $339.18 of a $350.00 budget (`anyshape bom`; each line says listing or estimate) |
| check | 0 errors, 11 warnings (`anyshape check`) |

## Run it

```
anyshape -C examples/parking_drone build
anyshape -C examples/parking_drone check
anyshape -C examples/parking_drone bom
anyshape -C examples/parking_drone report
```
