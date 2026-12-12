# The first ten minutes by hand

For a person who has never used CAD. You will make a small printed bracket: a plate with a hole,
a raised block sketched on top, rounded corners. You will see what it costs and whether it passes
the checks, ask an agent to clean it up, and export a file for a 3D printer.

Every picture below is the real window on a real project, worked with mouse and keyboard events
(see [How these pictures were made](#how-these-pictures-were-made)). Anything
that did not work is under [Rough edges](#rough-edges).

## 1. Open the window

```
$ anyshape new bracket --budget 15
new dir=bracket template=scene root=scene budget_usd=15
$ cd bracket
$ anyshape open
```

![The empty window](img/tutorial_hand_1.png)

- **Top bar:** the project name and the budget meter ($0.00 of $15), then the tools and Export,
  Draw, Report.
- **Left:** the tree of parts (empty for now) and, at the bottom, the shape palette and the
  library search.
- **Middle:** the 3D view. The cube in its corner turns it; under the cube are fit and zoom.
- **Right:** the inspector, which shows whatever is selected.
- **Bottom:** Findings, Bill of materials, Console, Notes, Sheet, Files.

Sizes are millimetres; prices are US dollars.

## 2. Drop shapes

Click **box** in the palette, then **cylinder**. Each click makes a new part, 20 mm across, set
beside what is already there. The tree lists `box1` and `cylinder1` with a price each, and the
meter moves.

![A box and a cylinder](img/tutorial_hand_2.png)

## 3. Make a hole

Click `box1` in the tree. Its inspector shows **Features**, the list of steps that make the part.

1. Click the **box** feature to open its fields, type `40,30,8` into `size` and press Enter. The
   cube becomes a plate 40 by 30, 8 thick.
2. Hold **Shift** and click **cylinder** in the palette. With Shift, the shape goes into the
   selected part as a second feature instead of making a new part.
3. Open the new **cylinder** feature and set `d` to `6` and `h` to `8`.
4. Press **H**, or click the ring icon on its row (**Make it a hole**). The row says **hole** and the plate now has
   a 6 mm hole through it.

![A plate with a hole](img/tutorial_hand_3.png)

## 4. Move, size and turn a part

Drag `cylinder1` along the red line. It slides over the plane in steps of 1 mm (**Snap**, bottom
right) and numbers show how far. Let go and it stays. The inspector's **move** now reads `16, 0, 0`,
and a **Back to where the design puts it** button appears.

Its handles show while it is selected: the squares size it (Shift: evenly), the one on top its height; the cone
lifts it, the curved arrows turn it. Point at a handle to see its numbers; click one to type it. A
line at the top names the keys that help during a drag.

![A part with its handles](img/tutorial_hand_4.png)

The arrow keys nudge it one snap step, with Shift ten; presses close together undo as one step.

Drag empty space to turn the view, with Shift to select by box. A middle drag slides the view, any
scroll zooms. **Help**, or **?**, finds every action and its key by name.

## 5. Sketch and extrude

Click `box1`, then the **Sketch rectangle** tool (the rectangle on the toolbar).

1. Press on the top face of the plate and drag to the opposite corner of the rectangle you want.
2. Let go, then move the pointer up: the rectangle rises, and a label shows its size and height.
3. Click to finish.

![Pulling the sketch up](img/tutorial_hand_5.png)

The block is a new **extrude** feature of `box1` (rect 10 x 14, h 9.5, on a face). Go back to the
**Select** tool (the arrow) when you are done.

![The extruded block](img/tutorial_hand_6.png)

## 6. Round the edges

With `box1` selected, choose **fillet** in **Add a modifier**. It arrives as `r 1, all edges`.
Open it, set `edges` to `vertical` and `r` to `3`: the four corners of the plate and of the block
are rounded.

![Fillets on the vertical edges](img/tutorial_hand_7.png)

## 7. See the price

Under **Made**, choose a **material** (PETG) and a **process** (fdm, a filament printer). Until you
do, the part is priced as if made by sls and its mass is unknown.

The tree row now shows `6.7 g` and `$9.66`, the meter `$14 of $15`, and the **Bill of materials**
tab lists each part with its unit price, process and kind. Every price here says `estimate`: it is
not a quote from a shop. Shipping and tax are not in the total until you set them (`anyshape check
--all` says so: `shipping and tax not included`).

![The bill of materials](img/tutorial_hand_8.png)

## 8. Run the checks

Open **Findings** and click **Run checks**. Here it said **Every check passed.** A check that ran
is the only thing that makes a claim true: fits, strong enough, printable, within budget. The tab
shows errors and warnings; `anyshape check --all` also lists the information rows, here 11 of them,
such as `budget.ok total 14.45 USD, 0.55 left` and `clash.ok no overlap among 2 solids`.

![Every check passed](img/tutorial_hand_9.png)

## 9. Ask an agent to refine it

Pick the **Note** tool (the speech bubble) and click the plate. The **Notes** tab opens with
the spot filled in (`on box1 face 1 at -12, 0, 8`). Type what you want and press Enter:

> make this a clean part I can print: standard hole sizes, round the edges

A pin `n1` marks the spot in the view.

![A note pinned to the plate](img/tutorial_hand_10.png)

An agent in a terminal reads the note and works on the same project; the window follows along.
These are the commands it ran:

```
$ anyshape note list
note id=n1 by=human path=box1 face=1 at=-12,0,8 text="make this a clean part I can print: standard hole sizes, round the edges"
$ anyshape shape refine box1 --apply
change what=chamfer id=a5 do="op=chamfer d=0.5 edges=bottom" reason="a printed part: a 0.5 mm chamfer on the edges on the bed keeps the first layer's spread (elephant foot) inside the outline"
kept id=a2 reason="cylinder cut d=6: as likely for a shaft, rod or pin as for an M6 screw; kept as drawn (shape edit with size=M6 for a screw's clearance)"
refine name=box1 changes=1 kept=1 applied=true hint="anyshape undo steps back one change"
shape name=box1 ops=5 volume_mm3=10549.4 size=40,30,17.5
$ anyshape shape del box1 a2
$ anyshape shape add box1 hole size=M6 kind=clearance pos=0,0,8 depth=8
$ anyshape note resolve n1
```

The **Console** tab shows every command, yours and the agent's, with its time. Your clicks were
commands too: `shape edit box1 a1 size=40,30,8`, `place cylinder1 pos=16,0,0 rot=0,0,0`.

![The agent's commands in the console](img/tutorial_hand_11.png)

The features now end with a 0.5 mm **chamfer** on the bottom edges and an **M6 clearance hole**
in place of the 6 mm cut. The meter turned red: **$38 of $15**. A standard screw hole brings its
screw, nut and washer onto the bill, and they are priced by the pack (50 or 100 pieces, $24 for the
three packs, estimates):

![The bill with the implied fasteners](img/tutorial_hand_12.png)

**Run checks** again and the budget check fails, with what to do about it:

![The budget check fails](img/tutorial_hand_13.png)

## 10. Undo what you do not want

The agent proposes; you decide. Point at **Undo** (the curved arrow on the top bar): its tip names the
step it will undo, here `Undo: shape add box1 hole size=M6 kind=clearance pos=0,0,8 depth=8`.
Click it, then click it again. Each click says what it undid, and who did it: `Undid: shape del box1
a2 (cli)`, a command from the terminal. The 6 mm hole is back, the agent's chamfer stays, the
fasteners leave the bill and the meter is back to **$14 of $15**.

![After two undos](img/tutorial_hand_14.png)

## 11. Export for a printer

With `box1` selected, click **Export** on the top bar. Choose the selection or everything, tick the
formats (STEP for other CAD programs, STL or 3MF for a slicer) and click **Export**. The files land
in the **Files** tab, each with **Save**.

**Command K** does the same typed: `export box1 --3mf`, then Enter. It runs any command.

![The command palette](img/tutorial_hand_15.png)

![The exported files](img/tutorial_hand_16.png)

The files are also on disk in the project's `out/` folder: `out/stl/bracket-box1.stl`,
`out/3mf/bracket-box1.3mf`, `out/step/bracket-box1.step`. Open the STL or 3MF in your printer's
slicer. Nothing was printed for this tutorial.

## 12. Sketch with dimensions

The **Sketch polygon** tool (the pentagon on the toolbar) draws a profile you can dimension.

1. Click each corner; a rough hand is enough. While you draw, each line shows what it will mean:
   `H` level, `V` upright, `⊥` square to the line before, `◦` where the loop closes or a
   point lands on an existing one.
2. Click the first corner again to close the loop, move the pointer up, and click to set the height.
3. The sketch stays open over the part. Blue lines can still move: the sketch is **under-defined**,
   and the bar at the top says how many freedoms are left.
4. Click a line, type its length, press Enter. Do the same for the next side. When nothing can move
   the lines turn to the window's ink colour and the bar says **Fully defined**.
5. Click two lines to type the angle between them, or to make them **Equal** or **Parallel**.
6. Click a glyph or a dimension to select it: type a new value and press Enter, or press Delete to
   remove it. Constraints that cannot all hold turn red, and the bar names them.
7. **Done** or Escape closes the sketch. Double-click the part, or the extrude in **Features**, to
   open it again. Each edit is one step of Undo.

![A fully defined sketch](img/tutorial_hand_sketch.png)

This one picture is from the window's own test (`tests/test_ui_shell.py`): the browser's pointer and
key events were sent by script, and the application answered in the test's process, not a daemon.

The application solves the sketch on every edit and rebuilds the part; `anyshape shape sketch NAME ID`
reads and edits the same sketch from a terminal.

## How these pictures were made

One application process (`anyshape.app.daemon`, the process `anyshape open` starts) served a new
project under `out/`, and a headless browser at 1200 by 800 pixels drove the window with real mouse
and key events: clicks on tiles, rows, buttons and fields, typing, Shift-click, the sketch
drag, Undo, Command K. Three things were not real clicks: the **material**, **process** and
**Add a modifier** lists were set through their change event, because a browser without a screen
does not draw a native drop-down; and **Fit**, **Iso** and focusing a part were sent as the commands
those buttons send. The agent's commands ran through the same application, as an agent's would.
The process was stopped afterwards.

The picture in step 4 is newer: the same window and project, answered in a test's process, the part
dragged by scripted pointer events. The others predate the view cube, the handles and the present
toolbar.

## Rough edges

- `shape refine` says to use `shape edit with size=M6` for a screw's clearance, but on the cylinder
  cut that command is refused: `error code=bad_value msg="a2 size: expected one of the keys d, h,
  pos, rot, hole"`. What worked: delete the cut and add a `hole` op.
- Adding the M6 `hole` while the old cut was still there failed: `pos: expected a point on the body's
  surface where the hole starts, got [0, 0, 8]` (the point was inside the old cut). The command
  printed `ok id=a6` and exited 1; the op was kept, and the build reported it as an error until the
  old cut was deleted. Delete first, then add.
- The budget finding names the screw pack, the part and the nut pack all as `box1`: `dearest: box1
  10.00, box1 9.66, box1 8.00`. The tree row for `box1` reads `$34` while the bill lists the part at
  `$9.66`; the difference is the implied fasteners. Fixed since: the hint now reads `dearest:
  m6_shcs for box1 10.00, box1 9.66, m6_nut for box1 8.00`.
- **Every check passed** while `cylinder1` had no material or process (the inspector says `not set,
  costed as sls`). Only `anyshape check --all` says so, as an information row (`dfm.no_process
  path=cylinder1`); the window's Findings tab showed none of the 11 information rows.
- Not tried: dragging a tile into the view (tiles were clicked), choosing from the drop-down lists
  with a pointer, the native app window, Draw, Report and
  the Sheet tab.
