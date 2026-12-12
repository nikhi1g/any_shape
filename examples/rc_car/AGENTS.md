# Working in this folder

This folder is an Any Shape design project: a prompt and a budget in, real hardware out. Drive it
with the `anyshape` command from here; a person may have the same project open in a window.

- `anyshape guide --short` lists every command; `anyshape guide` teaches them.
- `anyshape project` shows the name, the problem and the budget.

## Loop

1. Change the design: edit `design.py`, or use `anyshape set`, `add`, `place` or `shape`.
2. `anyshape build`, then `check`, `bom`, `draw`, `export`, `make` and `report`.

Every output goes to `out/`.

## Rules

- Never hand-edit `anyshape.json` while the window is open: use the commands.
- Every number from the world carries its kind (measured, computed, datasheet or estimate) and its
  source.
- Buy nothing and contact no supplier: a person buys from the list.

<!-- anyshape agents 30eebf5eaea6 -->
