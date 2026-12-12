# Docs generator
`tools/py tools/docs/gen.py tour_src.md out/tour.md` from the repository root reruns every `run` block of the source and writes the doc with real output; diff it, then copy it over `docs/tour.md`.
Sources: `tour_src.md` (default output `docs/tour.md`) and `guide_src.md` (default output `docs/guide.md`); edit these, never the outputs.
Each command runs through `tools/slot` with this checkout's `anyshape`, in fresh copies of `examples/` under `.scratch/g/` (ignored by git).
