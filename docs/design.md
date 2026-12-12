# Any Shape: system contract

Every module is built against this file. The interfaces that already exist as code are the
authority: `anyshape/api.py`, `anyshape/model.py`, `anyshape/project.py`, `anyshape/context.py`.
Read those four files before writing anything.

## 1. The pattern

**Definitions in code, opinions in data, one application, two drivers.**

- A design is Python: functions with defaulted parameters that return geometry (`@part`), children
  (`@assembly`) or a real-world object (`@reference`). Code can express any hardware, and loops
  scale it (a 400 joint arm is one `for`).
- Every edit made after that, by command or by hand in the window, is an opinion stored by path
  in `anyshape.json`: `set` a parameter, `swap` what a node is, `pose` a joint. Changing
  `"".height` morphs the whole design; changing `wheel_fl/cover.spokes` changes one wheel cover.
  That is the zoom: the same edit at any level of the tree.
- One long-lived process per project is the application. It keeps the geometry kernel warm, holds
  bounded caches, and serves the window. The `anyshape` command is a thin client of it, so an
  agent pays milliseconds and few tokens per step. The window's own buttons send the same verbs.

```
prompt -> agent -> anyshape VERB ... -> daemon (kernel warm) -> files in out/
                                           ^  events v
                              human <->  window (same verbs)
```

## 2. A design project on disk

```
my_design/
  anyshape.json   name, root ("design:main"), budget_usd, set, swap, pose, offers, settings
  design.py       the definitions; more .py files may sit beside it and import each other
  notes.jsonl     notes pinned to geometry, human to agent and back
  out/            generated: step/ stl/ 3mf/ dxf/ gltf/ drawings/ renders/ print/ sim/ bom.csv report.html
  .anyshape/      cache/ (shapes, meshes), daemon.json, daemon.log
```

## 3. Evaluation (owner: core)

`anyshape.core.build(project) -> Design`.

1. Execute every design source into a fresh namespace named after its file stem (`design.py` is
   module `design`). Project files import each other by stem. Nothing is left in `sys.modules`
   that would make the daemon grow build after build.
2. Find the root definition `project.root_ref` and call it with defaults to get a Spec.
3. Instantiate recursively. For the node at `path`:
   - `swap[path]`, when present, replaces the Spec's definition (a `module:function` of the
     project, or a catalog or library key). Parameters the new definition lacks are dropped.
   - params = `definition.resolve({**spec.params, **set values for this path})`. A `set` entry
     naming a missing path or parameter is a `warn` Finding `params.stale`, never an exception.
   - Bought and reference Specs without a definition resolve through
     `anyshape.lib.catalog.resolve(kind, key, params, inline) -> (Definition, params, meta)`.
   - An assembly's function runs; each child gets `path/name`. A child's frame in its parent is
     `frame(at) * joint_motion(value) * inverse(child.ports[port])`, where `frame(at)` is a
     Location, an (x, y, z) offset, or another child's placed port, and `joint_motion` turns about
     or slides along Z by `pose[path]` if set, else `joint.value`, clamped to the limits with a
     `warn` Finding `joint.limit` when clamping happened.
   - Joint kinds (`api.JOINT_KINDS`): `fixed`, `revolute`, `continuous`, `slider`, `cylindrical`,
     `planar`, `ball`. Joints with several values (`api.MULTI`) have a list for `value`, `lo` and `hi`, one entry
     per value, `null` for no limit, each clamped alone: `cylindrical` turns about and slides
     along Z `[deg, mm]` (`rot_z(a) * translate(0, 0, z)`); `planar` slides in XY and turns about
     Z `[x, y, deg]` (`translate(x, y, 0) * rot_z(a)`); `ball` turns `[rx, ry, rz]` degrees as
     `Rx * Ry * Rz`. Their `pose` is a list too; a coupling names single-value joints only.
   - `a.couple(follower, leader, ratio=1.0, offset=0.0)` makes a joint follow another (gears,
     belts, lead screws, racks): `follower = ratio * leader + offset` in degrees or millimetres,
     then clamped. Couplings are copied to the assembly's `meta["couplings"]` as written; a
     follower's `Node.joint` also has `leader` (its path), `ratio` and `offset`. Each coupling
     removes one degree of freedom; a follower needs no actuator of its own.
   - A part's function runs at most once per distinct `(definition source, params)`: the shape key
     is a hash of the function's source, the module's shared helper code, the resolved params and
     the kernel version. Shapes are cached in memory (bounded LRU) and on disk as BREP.
4. An exception in user code becomes an `error` Finding `build.error` at that path, with
   `file:line` in `msg`; the rest of the tree still builds. A leaf that failed to build keeps its
   node with `shape_key` None: every reader skips leaves without a `shape_key`.
5. `anyshape.core.measure.fill(design)` computes `Node.props`.

What the evaluator writes beyond the fields above:

- A bought node from `buy()` has `meta["inline"]`, the keywords given to `buy()` as written, and
  the catalog's meta merged flat (`offer`, `mass_g`, `mass_kind`, `mass_src`, `pins`, ...). A key
  the catalog lacks, given a price or supplier but no envelope, is a loose item (bolts, wire, a
  charger): no shape, `meta["loose"]` true, no finding. Without an offer it warns `build.unresolved`.
  `ref()` takes the same stand-in envelope (`size`, or `dia` and `length`, with `mass_g`) and never
  an offer: a reference is never costed.
- Instance keywords and definition metadata are free-form; `api.META_KEYS` names the ones modules
  read. A keyword one typo from one of those (`drivn=True`) warns `build.meta`, once per build.
  Among them: `close=(other_path, port name or (x, y, z) mm)` closes a kinematic loop (`sim.loops`;
  the simulator gets an equality connect), `tags` (`"aircraft"`) selects `check.rules`, `bond` on an
  assembly names the adhesive that joins its parts, `finish` a part's surface finish.
  `add(..., meta={...})` is the same as giving its keys one by one.
- `catalog.resolve` receives `{**spec.params, **set values at that path}`, so mass and pins
  follow edits. A node moved by `place` has `meta["place"]` (the opinion as written), and one held
  by a mate kept there has `meta["mate"]` (the mate as written, with `axis`, the way its offset moves the
  node in the parent's frame, or `broken: true` when it does not hold); a
  `shape:NAME` node has `meta["ops"]`, the ops it was built from.
- A child placed on a sibling (`at=other["port"]` or `at=other`) has `meta["on"]`, that sibling's
  path: chains written as siblings form the kinematic tree from it. A child attached by one of its
  own ports (`add(..., port="hitch")`) has `meta["port"]`, that port's name.
- An assembly with wires has `meta["wires"]`, as written. Instance keywords of `Assembly.add`
  (`driven`, `fit`, ...) land in the child's `meta` and win over the definition's.
- `Design.stats`: `nodes`, `built` (one `{path, key, definition, ms}` per shape built, not cached),
  `hits`, `ms`. `Design.rev` is a hash of the tree and the findings. `Design.definitions` maps a
  path to the `Definition` it was built from; `Design.library` maps `module:name` to every
  definition of the project.
- `design.provider` (`anyshape.core.cache.Provider`) also serves `props(key)` (`measure.shape_props`
  once per shape key, kept on disk) and `mesh_bytes(key)` (the ASM1 bytes of `/api/mesh/KEY`).
- Findings it raises: `build.error`, `build.root` (no root definition), `build.shadow` (a design
  file named like an installed module), `build.shape` (no such `shape:NAME`), `build.unresolved`
  (a catalog key with no entry and no envelope), `build.port`, `build.at`, `build.measure`,
  `build.couple` (a coupling that names no jointed child), `pose.coupled` (a pose on a follower),
  `build.meta` (a metadata keyword that looks like a typo),
  `build.cycle` (an assembly inside itself with the same values), `build.size` (past 64 levels or
  200000 nodes), `params.stale`, `params.invalid`, `swap.stale`, `pose.stale`, `pose.invalid`,
  `place.stale`, `place.invalid`, `place.mate` (a mate kept as data that cannot hold), `add.stale`, `add.invalid`, `add.duplicate`, `joint.limit`,
  `project.invalid` (a whole opinion field of the wrong type, ignored), `build.empty` (a part
  with no faces), `build.timeout` (the build ran past `settings.build.limit_s`; names the design line
  it was stopped at), `build.crashed` (the child that ran the build died). Design code runs with its `print` sent to stderr; a `KeyboardInterrupt` it
  raises is a `build.error`, a real Ctrl-C stops the build. A
  damaged entry in `anyshape.json` is a finding; the build never fails on one.

### Node.props

Leaf: `size` [dx, dy, dz] of its own bounding box; `bbox` [x0, y0, z0, x1, y1, z1] in the design
frame; `volume_mm3`; `area_mm2`; `com` [x, y, z] in the design frame; `mass_g` (None when
unknown); `mass_kind` (`computed`, `datasheet` or `estimate`); `faces`; `edges`. A shape's own
props are cached on disk as `.anyshape/cache/props/KEY.vN.json`, N being `measure.PROPS_VERSION`
(now 1); raising it makes every cached entry stale.
Assembly: `bbox`, `mass_g` and `com` rolled up over made and bought leaves (reference objects are
excluded from mass); `parts` (leaf count); `unknown_mass` (leaves without mass); `loose_g` (mass of
leaves without a place, loose items; not in `mass_g` or `com`).

Mass of a made part is `volume * density` from `anyshape.lib.materials`; for process `fdm` it is
scaled by `settings.print.fill_factor` (default 0.5, an estimate until the slicer has run).

## 4. Modules, owners, public functions

One owner per directory. Tests are `tests/test_<owner>*.py`. A module imports another module's
public functions listed here and nothing else from it. Imports of the kernel happen inside
functions, never at the top of a module that a command imports at start.

| Owner | Paths | Public functions |
|---|---|---|
| core | `anyshape/core/{__init__,evaluate,cache,limit,mates,recognize}.py`, `anyshape/prompting.py` (`new --prompt`), `anyshape/units.py`, commands `build tree show set unset swap pose` | `core.build(project) -> Design` |
| geom | `anyshape/core/{frames,mesh,measure}.py`, command `measure` | `frames.to_matrix(Location) -> list[16]`, `to_location(m)`, `mul(a, b)`, `inverse(m)`, `apply(m, xyz)`, `rot_z(deg)`, `translate(x, y, z)`, `from_place({pos, rot}) -> list[16]`, `to_euler(m) -> [rx, ry, rz]`; `mesh.Mesh`, `mesh.tessellate(shape, tolerance=0.1, angular=0.3) -> Mesh`, `Mesh.to_bytes()`, `Mesh.from_bytes(b)`, `Mesh.transformed(m)`, `mesh.merge([Mesh])`; `measure.shape_props(shape) -> dict`, `measure.fill(design)`, `measure.distance(shape_a, shape_b) -> float` |
| lib | `anyshape/lib/`, command `lib` | `materials.get(key) -> dict`, `materials.all()`; `processes.get(key)`, `processes.all()`; `catalog.resolve(kind, key, params, inline) -> (Definition, params, meta)`, `catalog.lookup(key)`, `catalog.search(query) -> list[dict]`; definitions in `parts.py`, `refs.py`, `gears.py` (`spur_gear`, `gt2_pulley`, `rack`; `centre_distance`, `mesh`, `gt2_belt`, `strength`; catalog model `gears:NAME`); plain geometry helpers in `features.py` |
| export | `anyshape/export/`, command `export` | `export.export(design, path="", formats=("step", "stl"), out=None) -> list[dict]`; `export.export_configs(design, names, path="", formats=..., out=None) -> list[dict]` (each saved config to `out/configs/NAME/`, rows carry `config`); setting `export.step_schema=ap242` adds hole sizes with ISO 2768-1 tolerances as PMI |
| render | `anyshape/render/`, command `render` | `render.render(design, path="", views=("sheet",), size=(1400, 1000), out=None, section=None, explode=0.0, highlight=(), hide=()) -> list[Path]` |
| draw | `anyshape/draw/`, command `draw` | `draw.draw(design, path="", out=None, formats=("pdf", "svg", "dxf"), sheet="A3") -> list[Path]` |
| check | `anyshape/check/`, command `check` | `check.run(design, only=None) -> list[Finding]`; own checks `clash`, `clearance`, `joints`, `params`, `mass`, `requirements`, `safety`, `rules` (by `tags`), `motion`, `strength`, `stack`; registers by dotted name, imported lazily: `anyshape.bom.checks:budget`, `anyshape.bom.checks:sourcing`, `anyshape.fab.checks:printability`, `anyshape.fab.checks:dfm`, `anyshape.sim.checks:stability` (each `fn(design) -> list[Finding]`); `check --list` names them: `build params mass requirements safety rules joints clash clearance budget sourcing printability dfm mesh stability electrical edge`, and `motion` (every joint swept through its range) and `strength` only when named in `--only` |
| fab | `anyshape/fab/` (`orders.py` for `make --package`, `finish.py` for `finish=`), commands `print make` | `fab.cost.estimate(design, node) -> dict` (`cost_usd`, `process`, `time_h`, `breakdown`, `kind`, `basis`); `fab.plan.make_plan(design) -> list[dict]`; `fab.printing.prepare(design, path="", slice=True) -> list[dict]`; `fab.checks.printability`, `fab.checks.dfm` |
| bom | `anyshape/bom/`, commands `bom source` | `bom.rollup(design) -> dict` (`lines`, `totals`); `bom.offers.offers_for(design, node) -> list[Offer]`; `bom.offers.add(project, key, Offer)`; `bom.search.links(query) -> list[dict]`; `bom.checks.budget`, `bom.checks.sourcing`; supplier standings in [sourcing](sourcing.md) |
| struct | `anyshape/sim/{calc,fea,statics,checks,struct_cli}.py`, `anyshape/check/{strength,stack}.py`, command `calc` | `calc.FORMULAS`, `calc.run(name, **kv) -> dict`; `fea.solve(design, path, fixed, loads, mesh_size=None) -> dict`; `statics.tipping(design, slope_deg=0.0, force=None, at=None) -> dict`; `sim.checks.stability` |
| dyn | `anyshape/sim/{__init__,kinematics,urdf,mjcf,dynamics,controller,loops,itersolve}.py` (controllers for `sim run`, closed loops), command `sim` | `kinematics.joints(design) -> list[dict]`, `kinematics.dof(design) -> int`, `kinematics.sweep(design, joint_path, steps=24) -> list[Finding]`, `kinematics.reach(design, tip, samples=2000) -> dict`, `kinematics.ik(design, tip, target) -> dict` (tip is `PATH` or `PATH:PORT`), `kinematics.chain_fk(design, tip, values)`; `urdf.export(design, out) -> Path`; `mjcf.export(design, out) -> Path`; `dynamics.rollout(design, seconds=2.0, controls=None, slope_deg=0.0) -> dict`, `dynamics.drive(design, seconds=3.0, slope_deg=0.0, heading_deg=0.0) -> dict`, `dynamics.drop(design, height_mm=500.0, tilt_deg=0.0, axis=(1, 0, 0)) -> dict`, `dynamics.size_motors(design, factor=1.5) -> dict` (`rollout` also takes `heading_deg`; size_motors rows add `hold`); `dynamics.edge(design) -> list[Finding]` (check `edge`); `drive(..., decel=None)` adds `stop_mm`, `stop_s`, `turn_deg`; `kinematics.radius`, `hull`, `lowest`; multi-value joints appear as `PATH:turn|slide|x|y|rx|ry|rz`; a reference's `meta` `hitch` (a port or a list) and `payload` (bool); setting `sim.decel`; a reference with `meta["towed"]` is a free body hitched by a ball joint; couplings are honoured; settings `sim.base`, `sim.friction` (0.8), `sim.damping`, `sim.tip_deg` (30), `sim.clash_mm3` (1), `sim.slope_deg` |
| app | `anyshape/cli.py`, `anyshape/app/{daemon,notes}.py`, commands `guide new project status open stop doctor view selection note batch` | `cli.main(argv=None) -> int`; `python -m anyshape.app.daemon --project DIR` |
| ui | `anyshape/app/ui/` | the window: static files, no build step, vendored libraries with their licences |

Not yet reached by a verb (called by tests or run by hand, by no command):

- `anyshape/export/read.py`: reads a STEP file back as named, placed solids; the export tests use
  it to prove a file kept its names and placements.
- `anyshape/app/ui/view/dev/serve.py`, `dev/chrome.py`: development scripts for the window, run
  directly (a fixture server; a headless browser for screenshots), never shipped as verbs.

Wave two: `examples/` (complete designs that are also the acceptance tests), `anyshape/report/`
with command `report`, the macOS wrapper `macos/`, and the agent guide text.

## 5. Commands

`anyshape [-C DIR] [--json] [--no-daemon] VERB ...`. Each verb is `anyshape/commands/<verb>.py`
with `HELP = "one line"` and `run(argv, ctx) -> int`. `cli.py` imports a verb only when it is
called, so one broken module costs one verb.

Output is for agents first: no banners, one record per line as `head key=value ...` through
`ctx.row`, numbers rounded to what matters, paths relative to the project. `--json` gives one JSON
object per line. Errors go to stderr through `ctx.fail` with a `hint`. Exit 0 done, 1 failed or the
design has errors, 2 usage (a PATH that names no node is usage). Every command that changes the project saves `anyshape.json` and then
emits `scene`.

The verbs are `cli.VERBS` (the arguments below are its text); `anyshape VERB --help` prints them.
Global flags beyond the three above: `--watch VERB` reruns a verb whenever the design changes,
`--completion zsh|bash`, `--version`. `guide`, `new`, `stop` and `open` run in the client;
`status`, `view` and `selection` use a running process and never start one.

```
guide [--short | look|change|check|make|person]   the agent's guide, under 120 lines; --short the
                                   verb list; a topic its part
new NAME [--from TEMPLATE] [--prompt TEXT] [--budget USD] [--gap TEXT] | --list   create a project folder;
                                   --prompt reads template, gap, budget and requirement stubs from the
                                   request; TEMPLATE is scene, part, assembly, drone, car, arm, board,
                                   plane or robot (`new --list`)
project [budget=USD] [gap=TEXT] [root=REF] [name=N] [settings.SECTION.KEY=VALUE] ... (- clears) | agents
build                              evaluate and build; one line per part built, findings, timing
tree [PATH] [--depth N]            the design tree: path kind definition mass cost
show PATH                          one node: doc, params with ranges, ports, joint, material, props
set PATH.PARAM=VALUE ...           an opinion at any level (.PARAM is the root); bad values exit 2
                                   with the allowed range in the hint
unset PATH.PARAM ...               remove opinions (PATH.* all of a node's)
swap PATH DEFINITION|--clear       replace what a node is
pose JOINT_PATH=VALUE ...|--reset [JOINT_PATH ...] [--preview]   move joints, clamped to limits (a,b,c
                                   for a joint with several values); no args lists them; --preview
                                   shows the pose in the window and saves nothing (a slider being dragged)
measure [A] [B] [--face N | --edge N | --section z=MM | --features]   size, volume, mass, centre of mass; with
                                   B: distance and overlap; no A: the root
check [--only NAME,...] [--all] [--list] [--explain CODE]   findings one per line; exit 1 on any error;
                                   --list: the checks, then every finding code, its severity, its module
                                   and what it means (check/meanings.py); --explain CODE: one code
render [PATH] [--view sheet|turntable|iso|front|back|top|bottom|right|left|AZ/EL] [--size WxH]
       [--section x=10|x|-x] [--explode K] [--highlight P] [--hide P] [--labels|--label P]
       [--thumbs [--children]] [--light] [--out DIR]
export [PATH ...] [--step --iges --brep --stl --3mf --gltf --dxf --all] [--face N] [--out DIR]
       [--force] [--refs] [--config NAME | --configs] [--files] [--nest WxH [--gap G]]
draw [PATH|--all] [--sheet A3] [--section] [--detail [VIEW:]X,Y,R[,SCALE]] [--pdf --svg --dxf]   engineering drawings
bom [PATH] [--csv] [--links] [--cut]   bill of materials, cost against the budget
source find QUERY [--all] [--kind K] | add KEY --supplier S --price X [--pn P --url U --date D --pack N
       --kind listing|estimate --ships DAYS --note T --params k=v,... --breaks PACKS:USD,... --stock MM]
       | list [KEY|--missing] | rm KEY ... [--supplier S --pn P]
make [PATH] [--no-files] [--links] [--hobby|--service] [--units N] [--package]   how each made part gets
                                   made; --package writes out/orders/, a folder per way of making
print [PATH] [--no-slice]          print files, orientation, time and filament
sim list|joints|edge|sweep|reach|ik|settle|drive|run|drop|motors|urdf|mjcf|tipping|fea ...
                                   the sim, shape and view lines of cli.VERBS name every flag
calc NAME k=v ... | --list         engineering formulas with their sources
lib [QUERY] [--list] [--kind parts|refs|features|materials|processes]
shape, add, remove, place, config, diff, undo, redo   section 9
wire list|check [--all]|diagram|pins|firmware|kicad|harness [--csv]|board [PATH ...] [--gerber] [--kicad]
     [--save NAME | --on BOARD]    section 10
note add TEXT [--path P --face N --at x,y,z] [--by human|agent] | list [--all] | resolve ID [--by human|agent]
open [--sheet] [--url] | status | stop   the application window and its process
doctor   the outside tools and the project's AGENTS.md: found or missing, version, what needs each, how to install it
view focus|select|hide|show|isolate|section|explode|camera|fit|shot ...   drive the window
selection                          what the human has selected in the window
report [--open] [--no-make] [--no-pdf] [--out DIR]   section 12
spec [PATH] [--all] [--no-pdf] [--no-make] [--no-checks]   one page per part, out/spec/NAME.html
                                   and .pdf: pictures, size, mass, material, holes, tolerances, price,
                                   datasheet facts, checks; --all adds the bought parts
assemble [PATH] [--no-pictures]    out/assembly.html and .md: steps in build order, each with its picture,
                                   bill items, tool and torque; then a check list from the requirements
batch [--keep-going] [--one-step] < steps.txt   many commands in one call, one per line (`anyshape` optional,
                                   `#` comments); `batch line=N code=C ms=T` after each; the first
                                   failure stops it; through the daemon it is one request
```

## 6. The application process (owner: app)

One daemon per project. `.anyshape/daemon.json` holds `pid`, `port`, `token`, `version`. It
listens on 127.0.0.1 only, on a free port. The client reads that file, pings, and posts the
command; with no daemon it starts one detached (log in `.anyshape/daemon.log`), waits for the
ping, then posts. `guide`, `new` and `stop` never start one. `--no-daemon` or
`ANYSHAPE_NO_DAEMON=1` runs the verb in the client process.

Any web page can post to localhost, and this process runs project code, so: every request other
than `GET /` and the static files carries the token (`X-Anyshape-Token` header, or `?token=` for
the event stream), and the `Host` header must be `127.0.0.1:PORT` or `localhost:PORT`.

| Request | Answer |
|---|---|
| `GET /` , `GET /ui/...` | the window; the token is in `<meta name="anyshape-token">` |
| `GET /api/ping` | `{ok, version, project, pid}` |
| `POST /api/cmd` `{argv, json}` | `{code, out, err}`: the same verbs, for the client and for the window |
| `POST /api/import/NAME` a model file's bytes | `{path}`: where the `import` verb takes it from |
| `GET /api/scene` | `{rev, project: {name, dir, budget_usd}, root: Node.to_dict(), findings: [...]}` |
| `GET /api/mesh/KEY` | ASM1 bytes for a `shape_key`; immutable, cache forever |
| `GET /api/thumb/KEY`, `/api/thumb/lib/KEY` | a 192x144 PNG of the part with that shape key, or of a library entry; kept in .anyshape/cache/thumbs, 16 MB bound |
| `GET /api/events` | server-sent events, below |
| `POST /api/ui/reply` `{id, data}` | the window answering an `ask` |
| `GET /api/file/PATH` | a file under `out/` |

Events: `scene {rev}` (refetch), `log {argv, code, ms}` (every command, so the human sees what the
agent does), `notes {}`, `view {op, ...}` with `op` one of `focus {path}`, `select {paths}`,
`hide|show|isolate {paths}`, `section {axis, offset}` (offset null clears), `explode {k}`,
`camera {view}`, `zoom {k}`, `fit {}`; `ask {id, what}` with `what` `selection` (reply
`{paths, face, edge, point}`) or `shot` (reply `{png}` as base64).

`version` is the package version plus a stamp of the code (`anyshape.app.version()`). The client
posts `/api/run` with its own version and the daemon refuses one not its own. On a mismatch the
client stops the old daemon and starts one on this code, unless the old one is in use (a window
open or a command running): then the verb runs there as it is and a `warn` row `daemon.stale`
(`app`, `here`) says so, with the hint `anyshape stop`.

Commands run one at a time per project. The daemon watches `project.stamp()` while a window is
open and rebuilds on change. It exits after `settings.app.idle_minutes` (default 30) with no
request and no window. Every cache is bounded; every event subscriber is removed when its
connection closes; every child process is reaped.

## 7. Mesh format ASM1 (owner: geom; read by ui)

Little-endian. One mesh per distinct part, in the part's own frame; instances share it.

```
0   "ASM1"
4   u32 H: header length in bytes, padded with spaces to a multiple of 4
8   header JSON {"v": nv, "t": nt, "s": ns, "faces": nf, "edges": ne, "bbox": [x0,y0,z0,x1,y1,z1]}
    positions f32[nv*3] | normals f32[nv*3] | triangles u32[nt*3] | tri_face u32[nt]
    segments f32[ns*6] (edge polylines, two points per segment) | seg_edge u32[ns]
```

`tri_face` and `seg_edge` give the B-rep face and edge behind each triangle and segment, so the
window can highlight and name exactly what was clicked.

## 8. Conventions

- Millimetres, grams, degrees, newtons, megapascals, US dollars. +Z is up. Front looks along +Y,
  top looks down -Z, right looks along -X. Drawings are third-angle (ASME Y14.3), dimensions in
  mm, general tolerances ISO 2768-1 m and general geometrical tolerances ISO 22081 unless the
  part's metadata says otherwise (ISO 2768-2 was withdrawn in 2021: https://www.iso.org/standard/72514.html).
- A number from the world carries `kind` (measured, computed, datasheet, estimate) and a source
  next to it in the data file. A price carries the date it was read.
- Finding codes are `<module>.<what>`. A check that could not run is an `info` Finding saying so,
  never silence.
- Settings are read with `project.setting("section.key", default)`; each module owns its section
  and keeps its own defaults. Settings read today: `app.idle_minutes`; `build.limit_s`; `print.fill_factor`,
  `printer.volume`; `fab.rate_set`, `fab.rates`, `fab.units`; `bom.alternates`, `bom.suppliers`,
  `bom.implied_fasteners`, `bom.needed_by`, `bom.stale_days`, `bom.shipping_usd`, `bom.tax_rate`,
  `bom.kerf_mm`, `bom.trim_mm`; `check.clearance_min_mm`, `check.clearance_search_mm`,
  `check.fit_max_mm`, `check.motion_steps`, `check.soft_mm`; `sim.*` (section 4); `struct.path`,
  `struct.push_at`, `struct.push_n`, `struct.slope_deg`; `elec.*` (section 10); `report.hero`,
  `report.background`, `report.max_drawings`, `report.max_step_pictures`, `report.print`.
- Generated files go under `out/` in the folders of section 2, named
  `<project>-<path with slashes as dashes>.<ext>`.
- Performance: a warm `tree` or `show` answers in under 50 ms; a parameter change rebuilds only
  the parts whose key changed; identical parts share one shape and one mesh.

## 9. Direct modeling: building by hand (owner: direct)

The window is also a place to build with no code: drop primitives, move and size them by their
handles, mark some as holes, sketch a profile and extrude it, round the edges. What the hand builds is data in
`anyshape.json`, so the commands edit exactly the same thing, and an agent can read a rough build
and turn it into a finished parametric part.

```json
"shapes": {"bracket": {"material": "PETG", "process": "fdm", "color": "#768390", "ports": {},
  "ops": [
    {"id": "a1", "op": "box", "size": [40, 20, 5], "pos": [0, 0, 0], "rot": [0, 0, 0]},
    {"id": "a2", "op": "cylinder", "d": 5, "h": 12, "pos": [10, 0, 0], "hole": true},
    {"id": "a3", "op": "extrude", "plane": "XY", "offset": 5, "h": 15,
     "profile": [{"shape": "rect", "w": 10, "h": 8, "x": 0, "y": 0}]},
    {"id": "a4", "op": "fillet", "r": 2, "edges": "vertical"}]}}
```

- Ops apply in order to one running body. A primitive, extrude or revolve adds material, or
  removes it when `"hole": true`.
- Primitives: `box size`, `cylinder d h`, `sphere d`, `cone d1 d2 h`, `wedge size`, `prism n d h`,
  `torus d1 d2`, `text s size h`. Each is centred on `pos` in X and Y and sits on it in Z; a sphere
  and a torus are centred on `pos`.
- `rot` is `[rx, ry, rz]` in degrees with R = Rx * Ry * Rz, the three.js Euler order "XYZ". The
  interpreter and the window both implement that matrix; a test pins it.
- Sketch ops: `extrude` and `revolve` take a `plane` (XY, XZ, YZ, or `{"origin", "x", "normal"}`
  from a picked face), an `offset`, and a `profile` of closed 2D shapes: `rect`, `circle`, `slot`,
  `polygon` (`points`), each with `x`, `y`; a profile nested inside another is a hole in it.
- Modifiers: `fillet r edges`, `chamfer d edges`, `shell t open`, `mirror plane [of=IDS]`,
  `pattern of kind count step|axis+angle [count2 step2]` (a grid; `count * count2` at most 1000),
  `shape use` (another hand shape, built whole, then joined or cut; `ops.whole` carries its ops in),
  `hole size kind depth pos dir` (standard clearance, counterbore and countersink sizes), `import
  file` (STEP or STL, relative to the project); sheet parts take `hems [{side, width, opening}]`;
  `prism n` is at most 360.
- `edges` and `open` select by meaning, never by index: `"all"`, `"vertical"`, `"horizontal"`,
  `"top"`, `"bottom"`, `{"near": [[x, y, z], ...]}` (what the hand clicked), `{"z": [lo, hi]}`.
- `anyshape.direct.ops.build(ops, base_dir, findings=None) -> shape`. With a list given, an op
  that fails appends an `error` Finding `direct.op` naming the op id and the body up to that op is
  returned (None when nothing was built); the evaluator sets the path. With None, it raises.
- `"hole": true` on a shape makes the whole of it a hole: its nodes are of kind `hole` (`hole: true` in
  the scene), placed and measured like a part and passed by as matter: no mass, bill line, file, drawing
  or clash, and only a failed op is reported. It cuts once it is grouped with a solid.
- A shape's `ports` are `{name: {"pos": [x, y, z], "rot": [rx, ry, rz]}}` in its own frame.

A shape is used in the tree as `shape:NAME`. Three more opinions make hand-built assemblies:

- `"root": "scene"` is an empty assembly: a new project starts usable with no code.
- `add[parent]` appends children by hand: `{"name", "use", "pos", "rot", "params", "qty"}` where
  `use` is `shape:NAME`, a `module:function`, or a catalog or library key.
- `place[path]` moves any node: `local = T(pos) * R(rot) * local_from_code`. With
  `"mate": {"kind": "flush" | "concentric", "on": PATH, "a": selector on that part, "b": selector on
  this one, "offset": mm, "flip": bool}` the code's place is replaced by the mate, solved by
  `core.mates` on the parts as built; `on` is a part built before the node under the same parent.
- `configs[name]` saves the current `set`, `swap`, `pose`, `place`, `shapes` and `add` as a named
  variant; loading restores the fields the config holds.

```
shape new NAME [--material M --process P] | list | show NAME | ops | rm NAME
shape add NAME OP k=v ... | edit NAME ID k=v ... | del NAME ID | mv NAME ID INDEX
shape code NAME                    print an equivalent @part function, to promote a hand build to code
shape sketch NAME ID [add WORDS | set N VALUE | del N | infer]   an extrude's hand sketch (points, lines, constraints) solved: state (under-defined, fully defined, conflict), points, numbered constraints; each edit one undo step; shape add ... --infer writes the constraints a rough drawing means
shape refine NAME [--apply]      snap holes to metric sizes, round sizes, thicken thin walls, join loose bodies, fillet outside edges, chamfer a print's bed edges; each change one undo step
add PARENT NAME USE [pos=x,y,z rot=rx,ry,rz k=v ...] | remove PATH     children added by hand
import FILE [name=NAME] [to=PARENT|none] [pos=x,y,z] [rot=..] [material=M] [frame=file]   a STEP or STL file, copied to
                                   `imports/`, as a hand shape of one `import` op and a part of it: centred on its origin
                                   and sitting on it, or with the file's own axes; without pos, beside what is there
duplicate PATH [pos=x,y,z]         a second part like one added by hand, its hand shapes copied under fresh names;
                                   without pos, one box width and 1 mm along x from the original
drop PATH ...                      each part's lowest point comes to z = 0 of its parent
mirror PATH ... x|y|z               the parts turned into their mirror image across that axis of their parent, the middle of
                                   their box staying: a part that is its own image only turns; a hand shape gets the op
                                   `mirror keep=false`, a copy of it when another part uses it too
align PATH PATH ... [x=min|mid|max] [y=..] [z=..] [to=PATH]   by their boxes in the parent's frame, to the box
                                   of `to`, which stays, or of all of them
group PATH PATH ... [name=NAME]    hand shapes in one assembly become one hand shape, each member an op `shape use=NAME
                                   pos rot hole`: solids joined, then the holes cut; `group` in the shape keeps each
                                   member's name and mate; a group of holes alone is a hole; node `meta.group`
ungroup PATH                       the members back by name, shape, place, hole or solid; a moved group's, where it is now
lock PATH ... | unlock PATH ...    kept as `locked` in the project file: place, drop, align, group, ungroup, remove,
                                   swap, set, unset and edits of its shape refuse, on it and on all under it; node `locked: true`
place PATH at=x,y,z [rot=..] | pos=x,y,z [rot=..] | --clear   at: absolute in the parent, kept as the move
place PATH flush=FACE,OTHER:FACE | concentric=HOLE,OTHER:HOLE [offset=MM] [flip=true]   a mate kept as data
config save|load|rm NAME | config list
diff A [B]                         what differs between configs or saves (`@N`, N saves ago; B is
                                   now): parts, parameters, poses, moves, mass, cost
undo | redo [--peek | --list [N]]   every saved change is one step (Project.undo, Project.redo);
                                   each step keeps a `.why` sidecar `{argv, by, at}` (the command
                                   that saved it, who ran it, epoch seconds), shown as `did` and
                                   `by`; --peek (Project.peek) names the next step without taking it
                                   (saves that move only the same joints within a second are
                                   one step: a dragged joint undoes at once; `Project.saved(n)` is
                                   the file n saves ago). `Project.save` holds a lock on
                                   `.anyshape/lock` and merges with any save made since the
                                   command read the file: what it changed wins, field by field and
                                   key by key; the rest keeps the other save's version.
```

## 10. Electronics (owner: elec)

A design may carry electronics: catalog entries declare `pins`
(`{"name": {"type": "power_in|power_out|gnd|signal", "v": [min, max], "i_typ": A, "i_max": A}}`,
optionally `pos` [x, y, z] in the part frame, `num` (the KiCad and firmware pin number), `optional`,
`r_ohm`, `dir` (`in|out|io|passive`; only `out` and `io` drive the level check), `conductors` (3 for
a brushless motor's phases), `drop_v` and `lead` (a module ending in its own plug, a servo)), and
entry keys `capacity_mah`, `v_nom`, `r_ohm`, `efficiency`, `regulator` (`"linear"` passes the
current through; `"pass"`, a switch, fuse or e-stop, passes range and nominal through), `board`
{size, holes}, `footprint`, `ref`, `role`. A `power_out` whose `v` starts at 0 is switched: current
passes at the input voltage. An assembly connects pins with `a.wire("battery.out", "fc.vbat")`,
keywords `signal`, `awg`, `length` (mm), `join="solder"`, `v_max` (a firmware duty cap). The
evaluator copies the wires to `Node.meta["wires"]` on the assembly node, as written. Settings
`elec.peak_s`, `fuses`, `connectors`, `min_awg`, `awg_stock`, `estop_above_a`, `usable_fraction`,
`min_runtime_h`. `anyshape/elec/`: the net list
(`elec.nets(design)`), `elec.analyse`, `elec.power`, `elec.wires.harness`,
`elec.outputs.pins_map|kicad|board`; checks (`anyshape.elec.checks:electrical`, codes `elec.pin`,
`pins`, `voltage`, `level`, `short`, `unpowered`, `ground`, `current`, `budget`, `battery`,
`runtime`, `gauge`, `sag`, `flex`, `wire`, `fuse`, `capped`, `estop`, `unwired`); a wiring diagram
(`out/wiring.svg`), a pin map for firmware (`out/pins.json`), a KiCad net list and a carrier board
outline for a custom board. Command
`wire list|check [--all]|diagram|pins|firmware|kicad|harness [--csv]|board [PATH ...] [--gerber] [--kicad] [--save NAME | --on BOARD]`.

## 11. The window (owners: ui-shell, ui-view)

Static ES modules under `anyshape/app/ui/`, no build step. Everything the window changes goes
through `api.cmd(argv)`: the same verbs an agent types, so every hand action is scriptable and
shows in the console.

```
index.html, main.js        ui-shell   layout, boot
core/api.js                ui-shell   cmd(argv) -> {code, out, err, rows}; scene(); mesh(key); events(fn); file(path)
core/store.js              ui-shell   get(k), set(k, v), on(k, fn) -> off
core/theme.css             ui-shell   GitHub Dark Dimmed variables
shell/*.js                 ui-shell   top bar, tree, palette, inspector, feature list, findings, BOM, console, notes, sheet, files
view/*.js                  ui-view    createViewport(el, {store, api}) -> viewport
vendor/                    ui-view    three.js and its controls, with licences
```

Store keys: `scene` (the last `/api/scene`), `selection` `{paths, face, edge, point, op}`, `hidden`
(a Set of paths), `glass` (the paths drawn see-through), `tool` (`select`, `align`, `sketch-rect`,
`sketch-circle`, `sketch-poly`, `measure`, `mate`, `note`), `workplane`, `busy`.

Viewport: `focus(path)`, `fit()`, `camera(view)`, `section(axis, offset)`, `explode(k)`,
`shot() -> dataURL`, `moveBy(x, y, z)`, `addTool(tool) -> remove` (what takes the left button before a
click does: the handles, the align dots), `drop(item, event)` for a palette drag. A gesture previews by
matrices and ends in one command. It renders only when something changed, shares one geometry among
identical parts, and frees GPU memory for anything that leaves the scene.

## 12. The report: the materials sheet (owner: report)

`anyshape report` writes `out/report.html` and `out/report.md`, authored as a short paper:

1. **Gap**: `project.gap`, the requirements the design states, the budget.
2. **Design**: pictures, the tree, key sizes and mass.
3. **Bill of materials**: every bought item with supplier, part number, price, link and date; every
   made part with material, process and estimate; totals against the budget.
4. **Materials and methods**: the materials with the properties used and their sources; how each
   part is made and with what settings; assembly order; how each check and simulation was run.
5. **Results**: each requirement and check with its number and limit; what is computed, what is
   from a datasheet, what is an estimate, what was not verified.
6. **Files**: drawings, models, print files, wiring.

The setting `report.hero` (a node path; "" for the whole design) names the machine the cover
pictures large.

`anyshape open --sheet` shows the model with the sheet beside it.

## 13. More owners

| Owner | Paths | Public functions |
|---|---|---|
| direct | `anyshape/direct/` (`ops code edit refine sketch_solve standards`), commands `shape add remove place duplicate drop align group ungroup lock unlock` | `direct.ops.build(ops, base_dir) -> shape`, `direct.ops.VOCABULARY`, `direct.edit.*`; `shape refine` in `refine.py`, sketch constraints in `sketch_solve.py`; whole parts in `arrange.py` |
| elec | `anyshape/elec/` (`wires checks firmware route kicad_pcb outputs svg`), command `wire` (firmware, routed board, KiCad and Gerber files) | `elec.nets(design)`, `elec.checks.electrical(design)`, `elec.diagram(design, out)` |
| report | `anyshape/report/`, commands `report spec assemble` | `report.build(design, out=None) -> list[Path]`; `spec.py` the spec sheets, `assemble.py` the assembly steps |
| ui-shell, ui-view | section 11 | |
| macos | `macos/` | the native shell: a window around the daemon's page, built to `dist/AnyShape.app` |
| docs | `README.md`, `skill/`, the text of `guide` (with app) | |
| examples | `examples/<name>/`, `tests/test_examples*.py` | complete designs, driven only through the commands |

`core` additionally owns `config`; `app` owns `undo` and `redo`.
