# glider

![glider, iso view](../../docs/img/glider.png)

"A small fixed-wing plane, 800 mm span, foam-board wing on a printed fuselage, one motor, rudder and
elevator on servos, under 250 g. Budget $120."

A flat foam-board wing in two halves with 5 deg dihedral (it has no ailerons: the dihedral rolls
it), a printed PLA pod, a carbon boom and a foam tail. The checks that hold it together:

| claim | check |
|---|---|
| under 250 g | `under_250_g` |
| centre of mass at 20 to 30 % chord, against the quarter chord | `balanced_at_quarter_chord` |
| wing loading and stall speed, slow enough to hand launch | `stalls_slow_enough_to_hand_launch` (`calc wing_loading`, `calc stall_speed`) |
| static thrust over 0.6 of the weight | `thrust_climbs` (`calc static_thrust`) |
| elevator and rudder clear over their throw | `surfaces_sweep_clear`, `sim sweep elevator rudder` |
| wiring | `wire check` |
| within $120 | `within_budget`, `check --only budget` |

Foam parts are flat sheets: `anyshape export wing_r --dxf` (and stab, fin, elevator, rudder) gives
the cutting patterns. Configs: `base`, `carbon_gear_servos` (a servo swap), `span_900` (a root
parameter).
