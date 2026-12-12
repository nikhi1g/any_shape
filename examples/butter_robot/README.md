# butter_robot

The gap, in the user's words: *A small robot that passes the butter: it drives across a table, carries a butter dish, and has a camera.*

Built by an agent from the guide alone.

The design is [design.py](design.py) with the edits in `anyshape.json`; an agent opened here reads
[AGENTS.md](AGENTS.md) first.

## Numbers (2026-12-12, from `tools/examples_table`)

| | |
|---|---|
| parts | 18 |
| mass | 468 g (the roll-up of `anyshape tree`, which gives each part's mass and its kind) |
| cost | $96.16 of a $120.00 budget (`anyshape bom`; each line says listing or estimate) |
| check | 0 errors, 1 warnings (`anyshape check`) |

## Run it

```
anyshape -C examples/butter_robot build
anyshape -C examples/butter_robot check
anyshape -C examples/butter_robot bom
anyshape -C examples/butter_robot report
```
