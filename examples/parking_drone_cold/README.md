# parking_drone_cold

The gap, in the user's words: *a drone which weighs 250 grams and has a camera on it because the purpose of it is to look at parking lots to see which are available*

The same prompt as `parking_drone`, built by an agent that had never seen Any Shape.

The design is [design.py](design.py) with the edits in `anyshape.json`; an agent opened here reads
[AGENTS.md](AGENTS.md) first.

## Numbers (2026-12-12, from `tools/examples_table`)

| | |
|---|---|
| parts | 13 |
| mass | 142 g (the roll-up of `anyshape tree`, which gives each part's mass and its kind) |
| cost | $172.19 of a $350.00 budget (`anyshape bom`; each line says listing or estimate) |
| check | 0 errors, 8 warnings (`anyshape check`) |

## Run it

```
anyshape -C examples/parking_drone_cold build
anyshape -C examples/parking_drone_cold check
anyshape -C examples/parking_drone_cold bom
anyshape -C examples/parking_drone_cold report
```
