# paper_towel_holder

The gap, in the user's words: *A kitchen paper towel holder that stands on the counter and does not tip over when a sheet is torn off one-handed.*

The long guide, [docs/guide.md](../../docs/guide.md), runs most of its examples on this design.

The design is [design.py](design.py) with the edits in `anyshape.json`; an agent opened here reads
[AGENTS.md](AGENTS.md) first.

## Numbers (2026-12-12, from `tools/examples_table`)

| | |
|---|---|
| parts | 6 |
| mass | 2484 g (the roll-up of `anyshape tree`, which gives each part's mass and its kind) |
| cost | $28.55 of a $30.00 budget (`anyshape bom`; each line says listing or estimate) |
| check | 0 errors, 0 warnings (`anyshape check`) |

## Run it

```
anyshape -C examples/paper_towel_holder build
anyshape -C examples/paper_towel_holder check
anyshape -C examples/paper_towel_holder bom
anyshape -C examples/paper_towel_holder report
```
