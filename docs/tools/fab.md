# Tools used by fab

Nothing installed. One tool already on this machine is used when present:

| Tool | Version | Licence | Where | Used by |
|---|---|---|---|---|
| PrusaSlicer | 2.9.8 | AGPL-3.0 | `/Applications/PrusaSlicer.app/Contents/MacOS/PrusaSlicer` (setting `printer.slicer`) | `fab.printing.slice_stl`: G-code, filament grams and print time for `anyshape print` |

Without it, `print` reports filament and time from the estimate in `fab.printing.estimate`, fitted to
this slicer's times (see `anyshape/fab/rates.json`, `fdm.flow_mm3_per_s`).
