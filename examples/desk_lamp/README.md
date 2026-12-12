# desk_lamp

The gap, in the user's words: *a desk lamp with a weighted base and a 300 mm arm that tilts, LED strip powered from USB*

The design is [design.py](design.py) with the edits in `anyshape.json`; an agent opened here reads
[AGENTS.md](AGENTS.md) first.

## Numbers (2026-12-12, from `tools/examples_table`)

| | |
|---|---|
| parts | 8 |
| mass | 1371 g (the roll-up of `anyshape tree`, which gives each part's mass and its kind) |
| cost | $31.25 of a $35.00 budget (`anyshape bom`; each line says listing or estimate) |
| check | 0 errors, 0 warnings (`anyshape check`) |

## Run it

```
anyshape -C examples/desk_lamp build
anyshape -C examples/desk_lamp check
anyshape -C examples/desk_lamp bom
anyshape -C examples/desk_lamp report
```
