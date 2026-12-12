# rc_car

![rc_car, iso view](../../docs/img/rc_car.png)

Prompt: "A small radio-controlled car, about 1:18 scale, rear-wheel drive with front steering, that
carries a camera. Budget $150."

- Radio is Wi-Fi: the ESP32-CAM streams video and drives the servo and an L298N. Two TT gearmotors
  drive the rear wheels, one each (no differential). An MG90S steers through a centre-arm
  parallelogram: `steering/arm` is the one actuated joint, the knuckles and tie rod are couplings.
- Checked (`anyshape check`, `tests/test_examples_c.py`): steering clear lock to lock (+-20 deg),
  wiring clean (`wire check`), chassis slices in one piece (28 g, 2.9 h), drives over a 15 mm lip
  and stops at a 100 mm kerb (`sim drive`), $92.76 of $150, report without gaps.
- Motor sizing: `calc wheel_drive m=0.4 slope=10 r=32.5 crr=0.03 a=0.5 v=0.8 n_driven=2
  driven_load=0.55 mu=0.8` gives 0.016 N*m per wheel; a TT motor runs that at about a quarter of stall.
- A 40 mm step, above the 32.5 mm wheel radius, stops it: `sim drive --seconds 3` after
  `set .kerb_mm=40` gives 178 mm in 3 s, slip 0.93, tilt up to 15.4 deg, not tipped (computed,
  rerun 2026-12-12 with concave parts colliding as convex slabs).
- Not verified: the steering is parallel, not Ackermann; the motor duty cap at 90 % lives in
  firmware not written here.
