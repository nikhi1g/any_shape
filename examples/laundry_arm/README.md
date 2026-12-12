# laundry_arm

![laundry_arm, iso view](../../docs/img/laundry_arm.png)

"A robot arm on a table that picks a sock off the floor and drops it in a basket; the sock, floor,
table and basket are modeled. Budget $300."

Five joints: yaw, shoulder and elbow on 18 kg.cm (DS3218 at the 5 V supply, estimate) and 11 kg.cm
servos, a wrist on a metal-gear micro servo, and a finger that slides on a micro servo. The arm
stands on a 1.2 kg steel plate on a 400 mm table at its edge; the sock lies on the floor beside the
table and the basket next to it. The links are 20 mm deep bars: at 28 mm the shoulder held the level
arm at safety 1.4 (1.24 of 1.765 N m), at 20 mm at 1.6 (1.10, computed).

| claim | check |
|---|---|
| the jaws reach the sock and a drop point over the basket | `reaches_sock_and_basket`, `sim ik`, `sim reach` |
| each pitch servo holds the arm out level with the sock, safety 1.5 | `servos_hold_the_arm_out_level` (`calc servo_arm_torque`, the chosen servo's torque) |
| each servo keeps up moving at its speed (45 to 60 deg/s: slow, near people) | `sim motors` |
| the arm does not tip, held out level | `stands_with_the_arm_out` |
| nothing clashes at the pick and drop poses | `check --only clash` in configs `pick` and `drop` |
| wiring | `wire check` |
| within $300 | `within_budget` |

Configs: `base` (held out level, the worst case), `pick`, `drop` (the `sim ik` solutions),
`elbow_ds3218` (a servo swap), `sock_further` (a root parameter: the sock 60 mm further out).

The limit: the shoulder clears the table only above -32 deg (`sim sweep`), so on a 450 mm table the
jaws miss the floor by 39 mm, and a 300 mm upper arm still misses by 10 mm while the shoulder servo
drops to safety 1.5. A taller table needs a longer arm and a stronger shoulder.
