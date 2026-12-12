# doorstop

The gap, in the user's words: *A door blows shut; I need a doorstop wedge that holds it open on a hard floor.*

The smallest example: one printed part. The top [README](../../README.md) builds the same wedge from `new --from part` in its first run.

The design is [design.py](design.py) with the edits in `anyshape.json`; an agent opened here reads
[AGENTS.md](AGENTS.md) first.

## Numbers (2026-12-12, from `tools/examples_table`)

| | |
|---|---|
| parts | 1 |
| mass | 38 g (the roll-up of `anyshape tree`, which gives each part's mass and its kind) |
| cost | $1.83 of a $5.00 budget (`anyshape bom`; each line says listing or estimate) |
| check | 0 errors, 0 warnings (`anyshape check`) |

## Run it

```
anyshape -C examples/doorstop build
anyshape -C examples/doorstop check
anyshape -C examples/doorstop bom
anyshape -C examples/doorstop report
```
