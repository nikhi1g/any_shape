---
name: anyshape
description: Design real hardware with Any Shape, a local CAD application driven from the terminal. Use when the user wants a physical thing designed, modeled, checked, costed, sourced or made (a part, an assembly, a machine), or says "control Any Shape" or "use anyshape".
---

# Any Shape

`anyshape` is a command line CAD application. A design is a folder: Python definitions in
`design.py` and every later edit in `anyshape.json`. A person sees and edits the same folder in a
window. Output is one record per line, `head key=value ...`, so each step costs few tokens.

## Start here

```
anyshape guide --short      every verb with its arguments, under 60 lines
anyshape doctor             outside tools and the project's AGENTS.md: found or missing, how to fix
```

Read the full `anyshape guide` once; later reread one part: `anyshape guide look|change|check|make|person`.
In a project folder, read its `AGENTS.md` first: every project gets one (`anyshape project agents`
writes `AGENTS.anyshape.md` beside a person's own). If `anyshape` is not found, run
`.venv/bin/anyshape` from the Any Shape repository.

## The shortest path

```
anyshape new NAME --prompt "the request, in their words" [--budget USD]
cd NAME                      template, gap, budget and a failing requirement per number are set
anyshape build               then tree, show PATH, render --view iso (read the picture)
anyshape set PATH.PARAM=VALUE    or shape, add, place to build by hand; undo steps back
anyshape check               exit 1 means an error; fix errors first, follow each hint
anyshape bom                 cost against the budget; source add records a real offer
anyshape make --package      out/orders/: a folder per way of making, ready to hand over
anyshape report              out/report.html, .md, .pdf; spec and assemble for sheets and steps
```

`new --from TEMPLATE` (`new --list`) starts from a template instead of a prompt. A person may build
by hand in the window (`anyshape open`); `shape refine NAME` proposes a clean part (snapped holes,
round sizes, thicker walls) and `--apply` keeps it.

## Rules

- A claim about the design (fits, strong enough, within budget) is true only when `check`, `calc`
  or `sim` said so. Say which numbers are computed, from a datasheet, or estimates.
- Nothing is bought. The bill is for a person: supplier, part number, price, link and the date
  the price was read.
- `anyshape VERB --help` gives a verb's arguments; `--json` gives one JSON object per line;
  `batch < steps.txt` runs many in one call.
- Errors arrive on stderr as `error code=... msg=... hint=...`. Follow the hint.
