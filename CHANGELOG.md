# Changelog

Versions are `MAJOR.MINOR.PATCH`: MAJOR when a project file or a verb stops working as it did, MINOR for a
new capability, PATCH for fixes. Below 1.0.0 the project format and the verbs may still change in a MINOR.
Versions up to 0.7.0 name stages of the history and were never released.

## Unreleased

## 0.8.2 - 2026-12-12

- 0.8.1 with its publish script reworded. 0.8.1 was built and not published: the privacy gate refused that script, which quoted an address-like string as an example.

## 0.8.1 - 2026-12-12

- The safety check reads parts of many faces on their meshes: a machine with two spline gears checks in 11 seconds, where it took 11 minutes.

## 0.8.0 - 2026-12-12

- An app that carries everything it runs: no Python, no checkout. The stress mesher stays outside it.
- Bought parts go to the supplier with the best standing; the examples use major, specialist and maker's stores.
- In the view, a left drag on empty space orbits, Shift drag selects by box, and every scroll zooms.
- A check that crashes is reported as an error and the other checks still run.
- The version is in `anyshape --version`, `anyshape status`, the report and About Any Shape.
- By hand: drag an edge or corner to size those sides alone, Shift to size all; mirror with M; a group cuts its holes.
- Trackpad and mouse each have their own camera and pointer, sensed or chosen in the View menu.
- A list of every action, searched as you type: the Help button or `?`.
- `anyshape import FILE` brings in STEP and STL; so do the toolbar, File > Import and a file dropped on the window.
- The Mac app has every action in its menus, a start window, New from an example, Save a Copy and a light appearance.
- A part cut from stock gets its cut step; a stated mass that disagrees with the solid is a warning.
- After a strength analysis, a helper that died no longer ends the process.

## 0.7.0 - 2026-12-12

- Parts are handled on the parts: drag, size, lift, turn, or type the number; a view cube in the corner.
- New verbs: `duplicate`, `drop`, `align`, `group`, `ungroup`, `lock`, `unlock`, `shape scale`; `batch --one-step`.
- A whole hand shape can be a hole that a group cuts out.

## 0.6.0 - 2026-12-12

- `new --prompt` starts a project from a request in its own words, with one failing requirement per number in it.
- `check --list` and `check --explain` say what each finding means.

## 0.5.0 - 2026-12-12

- Closed loops, controllers that run in the simulation, `shape refine`, and `make --package`, the order package.

## 0.4.0 - 2026-12-12

- `doctor`, `spec` and `assemble`; boards written as Gerber files.

## 0.3.0 - 2026-12-12

- `diff`, motion checks, flight formulas, and the glider, car, laundry arm and sensor board examples.

## 0.2.0 - 2026-12-12

- `batch`, `measure`, `project`, the first seven examples, and prices read from live listings.

## 0.1.0 - 2026-12-12

- The `anyshape` command and the window on one project folder: build, check, bill of materials, drawings,
  exports, printing, wiring, simulation and the report.
