# cart_tug

![cart_tug, iso view](../../docs/img/cart_tug.png)

The trash cart tug of `oh_my_trash/cad/model.py`, ported: a 2x4 frame on two gear motor wheels
and a swivel caster that hangs 20 mm clear while a cart is hitched, with an actuator whose hook lifts the cart's handle and tilts the loaded cart
back onto its own wheels, so the tug pushes and pulls it down the drive. The 96 gal cart is a
reference (`ref("trash_cart_96gal")`), hitched at its handle. The lines are those of
`oh_my_trash/docs/bom.md`, bought from better suppliers where one lists the part (read 2026-12-12); the lumber is five 2x4x8 boards, and `bom --cut`
lists which part comes from which board (one board is cut to within its kerfs; another has 1.4 m spare).

## Requirements (anyshape check, 2026-12-12)

| requirement | result | basis |
| --- | --- | --- |
| `stays_upright_on_8_percent` | holds: hitched, the line of gravity is 189 mm inside the axles (worst facing downhill); alone, margin 188 mm | tug and cart as one body on the drive wheels and the cart's wheels, by moments (computed); alone, statics.tipping on the drive wheels and caster; base 67.8 kg computed from estimated masses, cart 45.4 kg (100 lb) estimate |
| `motors_climb_8_percent` | holds: 9.1 N m a wheel of 25 N m; no slip | calc wheel_drive (Gillespie ch. 2, 4), rolling resistance 0.02, wet concrete mu 0.45; 0.606 of the weight on the drive wheels by moments about the cart's wheels (computed); the motor's 25 N m is an estimate |
| `drive_climbs_8_percent` | holds: 467 mm in 2 s, slip -0.03 | sim drive on 4.57 deg towing the cart, held at its handle and axle; the cart rolls on its own wheels, hinged at the axle, against rolling resistance 0.02 (estimate) |
| `crosses_the_lip_up_8_percent` | holds at 0.25 m/s: the cart's axle ends 638 mm past the 13 mm lip, 2138 mm in 9 s, slip 0, max tilt 1.24 deg. It crosses by its speed: from a crawl the drive wheels need 29.9 N m each of 25 | sim drive on 4.57 deg towing the cart, the lip 1.5 m ahead of the cart's axle, friction 0.8 (estimate, dry concrete); the crawl torque by statics about the edge (computed) |
| `fuse_protects_the_wiring` | holds: 25 A fuse over 18 A up 8%, under 41 A for 12 AWG | elec harness; 9 A a motor is docs/design.md's estimate, 41 A is chassis ampacity (powerstream.com). Both motors at their 200 W rating draw 33.4 A and blow it, which drops the relays and so shorts the motors: it fails stopped |
| `hook_holds_a_stalled_actuator` | fails: simulated, safety 1.03 across printed layers (2.06 in-plane) at 1500 N, 2.1 mm; judged on the weaker, since check stands the hook +Y to print, not ring axis up | sim fea, linear static, PETG; held at its pin, pulled at the ring. The hook is thicker than in cad/model.py, where the same load gave 0.92 (found by the scout). It must print lying with its ring's axis up (`print` lays it so), so the pull runs along the layers |
| `within_budget` | fails: $552.06 of $400 | bought $452.39 from the best standing supplier found for each line ([sourcing](../../docs/sourcing.md)), $62.96 more than docs/bom.md's $389.43, which bought more from an auction site; printed parts $99.67 at hobby rates (estimate). The bought parts alone are over |

The budget failure is real, and filament on hand no longer cures it. The used gear motors, the drive
wheels and the actuator still come from an auction site: no better shop was found with a listing that
could be read. The largest printed costs are the tongue nose ($14.67, 275 cm3 of support) and the
electronics box ($12.96).

## The driveway lip

oh_my_trash docs/requirements.md asks it to climb a 1/2 in (13 mm) step, the driveway lip at the
street (`set .lip_mm=13` puts it 1.5 m ahead of the cart's axle). A free wheel of radius r is
rolled up a square step h by a push at its axle of its load times sqrt(h (2r - h)) / (r - h), which
grows without bound as h nears r (statics, computed): 0.49 of its load for the 10 in caster,
0.42 for the 13 in drive wheels, 0.38 for a 16 in caster.

With the caster on the ground, as in cad/model.py, the tug stalled 282 mm in on level ground and
286 mm in up 8%. The push was not the problem; the stance was. Tug and hitched cart are one stiff
body on three axles, the drive wheels in the middle, so lifting the caster onto the lip pivots the
frame on the cart's wheels and lifts the drive wheels off. In the simulation the caster pressed
244 N on the edge (112 N on the flat), while one drive wheel at a time touched with about 205 N and
slid (it had 270 N each on the flat). A larger caster pushes less but lifts the drive wheels the
same way, and a sprung caster needs a part with over 13 mm of travel at a low rate, not priced and
not modelled here. Leading with the driven wheels needs no part: the caster mounts 20 mm higher
(`CAS_UP`, risers 140 to 160 mm, from the boards already bought: $0, the five boards still suffice).
Hitched, tug and cart stand on the drive wheels and the cart's wheels, the caster clears the lip by
7 mm, and the driven wheels meet it first. Up 8% the cart's wheels then press 751 N on the edge at
the peak while the drive wheels push 214 N (17.7 N m a wheel); the rest comes from the tug's speed,
which drops as it climbs (sim, computed).

The caster still carries the tug alone and catches a pitch forward: unhitched, the base rests on it
pitched 2.2 deg forward (20 mm over 512 mm), which lifts the nose's groove about 23 mm above the
cart's axle (computed). Alone (`set .cart=false`) it still crosses the lip: 1490 mm in 6 s on level
ground, slip 0.004 (sim).

## Wiring

The power path is wired (`wire list`, `wire harness`): battery, key switch (the stop a person can
reach), speed control, relay pack, both motors, and the actuator through its rocker. All 12 AWG as
docs/bom.md buys it; the worst drop is 1.2% (computed). The harness wire and fuse are priced at 0
because docs/bom.md buys them inside its wiring and fuse holder lines; plugs are off
(`settings.elec.connectors=false`), the source uses ring terminals. The five relay reversing bridge
is one pass-through pack, so the check sees currents and gauges, not the switching.

## Not verified

- In the simulation the cart's two wheels roll on hinges at its axle, 1.2 kg each (estimate,
  `lib/refs.py`), against rolling resistance 0.02 (estimate); its body and load are one rigid body.
  Downhill (`sim drive --slope -4.57`) it runs 508 mm in 2 s, not tipped.
- The actuator stroke is 250 mm as in the source model; the part is 10 in (254 mm).
- `sim sweep actuator/rod_end` hits the cart: the cart's pose follows the `tilt` parameter, not the
  rod, so sweeping the rod alone is not a real motion. Clash is clear at tilt 0, 4, 8, 12 and 15.8 deg (tests).
- The 67.8 kg base leaves out ten loose lines (hardware, wiring, switches, cable, the swivel hook):
  they have no mass or place in the model, so the report says "10 parts unknown".
- Hitching from the pitched stance: whether the hook's pull brings the nose's groove, 23 mm high,
  down onto the cart's axle. If it does not, a groove taller by 25 mm, or a caster on a stop that
  sets it 20 mm up only once the cart is hitched, would fix it.
- The lip up 8% is crossed by speed, not torque. From a crawl the drive wheels roll onto the edge
  only with 29.9 N m each, the load on them times the axle's 64 mm reach past the edge plus the
  grade and rolling drag times its 152 mm height (computed); the motors give 25 N m (estimate).
  In the simulation (`sim drive --seconds 30 --slope 4.57`, the wheel speed changed): dry it
  crosses at 0.25 and 0.125 m/s and stalls with the drive wheels at the lip at 0.06 m/s (on level
  ground it crosses at 0.06); wet (`project settings.sim.friction=0.45`) it crosses at 0.25 m/s,
  the axle 574 mm past, and stalls at 0.125. So: meet the lip with the knob at a quarter or more.
  Measuring the used motors' stall torque is the first test; 30 N m a wheel or more would cross
  from a crawl.
- Nothing has been built, weighed or driven.

## Commands

    tools/py -m anyshape -C examples/cart_tug check
    tools/py -m anyshape -C examples/cart_tug bom
    tools/py -m anyshape -C examples/cart_tug sim drive --slope 4.57
    tools/py -m anyshape -C examples/cart_tug sim tipping --slope 4.57
