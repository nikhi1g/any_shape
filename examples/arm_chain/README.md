# arm_chain

![arm_chain, iso view](../../docs/img/arm_chain.png)

A serial arm of `dof` revolute joints, written once as a loop. Joints alternate yaw (`reach`, 150 deg
either way) and pitch (`fold`, 95 deg: `sim sweep` finds a link folds onto the one below past 100).
Each joint has an MG996R servo (library key `mg996r`: 55 g, datasheet; Waveshare SKU 15299, $4.99,
0.88 N m stall at 4.8 V, listing read 2026-12-12). Each servo is a child of what its joint turns
against: the first lies flat in a pocket under the base, each other one in a pocket at the tip end of
the link below its joint, so it moves, weighs and clashes with that link. The servo is its body's
envelope, 40.7 x 19.7 x 44.6 mm (datasheet, without the ears), with 0.5 mm of clearance and 1.2 mm
walls (estimates). The pocket sets the shortest link: 58 mm. There are two printed link shapes and
one servo shape, so any number of joints builds four shapes.

`joints_hold_the_arm_out_straight` checks the worst pitch joint, arm held out level, with `calc
servo_arm_torque` at safety 2, because 0.88 N m is the stall torque and a held load should stay under
half of it (estimate). It weighs every link and servo beyond the joint at its own centre of mass
(links from their solids at PETG density and the 0.5 print fill, estimate). At 6 joints of 58 mm, j2
holds 260 g at 120 mm and needs 0.31 N m (safety 2.87, computed). At 200 mm links it fails, as it
should (tests/test_examples_b.py).

## The base joint, arm held level

j2 is the first joint that carries the arm's weight (j1 turns about the vertical). Held level at 6
joints, it carries links j2 to j6 and servos s3 to s6 (computed, 2026-12-12):

| by | command | torque |
| --- | --- | --- |
| statics | `anyshape calc servo_arm_torque m=0.260 L=120 angle=0` | 0.306 N m |
| simulation | `anyshape pose j2=90`, then `anyshape sim motors`, j2 `hold` | 0.307 N m |

They agree within 0.3%, the rounding of the calc inputs, and both are 2.9 times under the stall.
Unposed, `sim motors` passes every joint running its whole range at 300 deg/s.

## At 400 joints

`anyshape config load joints_400` sets it up (`config load joints_6` goes back). Measured 2026-12-12
on an Apple M5 Pro (24 GB), one process per command, headless, through `tools/slot` (nice 10, 2
threads). Kind: measured; ranges are over three runs.

| step | time | result |
| --- | --- | --- |
| build (shapes cached from the 6 joint build) | 0.86 to 1.07 s (1.0 to 1.2 s with the process) | 802 nodes: base, 400 links, 400 servos; 4 shapes |
| `sim joints` | 0.97 s with the process | dof 400, j400's parent j399: a chain |
| `sim urdf` | 1.17 s with the process | 401 links: each servo is part of its link's body |
| `sim sweep j1 --steps 5` | 1.04 s with the process | 0 pairs collide |
| `check --only clash,joints` | 1.09 s with the process, clash 10 ms | no error |
| one simulation step (`sim settle --seconds 0.001`) | 0.52 s | stable |

Each command loads the design first, about 1 s of its time.

Identical links and servos share one shape each, so a cold 400 joint build adds the time of four
shapes, about 13 ms a link (`build` at 6 joints), not 800 times that.

At 400 joints the requirement fails, as it should: j2 would hold 25 kg at 11.5 m, 2850 N m against
0.88.

## Checks that warn

- `print.overhang`: each link prints on its side, pocket open up; the round of its knuckle needs
  about 0.4 cm3 of support.
- `print.overhang` is the only warning (2 lines: j1, j3, j5 and j2, j4, j6). `safety.pinch` no
  longer warns: a servo inside its link is reached only through the link's opening, and the check
  now judges that gap, not the servo's.

## Not verified

The servo torque is the seller's figure at 4.8 V, not a measurement. The links are not checked for
strength. The servo's output is not on the axis of the joint it drives (a horn and linkage, or a new
layout with the spline on the axis, is the next step), and nothing holds a servo in its pocket. The
arm has not been printed or run.
