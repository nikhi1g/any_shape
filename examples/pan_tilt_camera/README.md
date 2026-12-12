# pan_tilt_camera

![pan_tilt_camera, iso view](../../docs/img/pan_tilt_camera.png)

A camera on two hobby servos: a printed base, open underneath, with a Raspberry Pi Pico hanging
under its top (it prints top down with no support), a post with the pan
servo, a bracket carrying the tilt servo, and a head with an ESP32-CAM board. Power comes from a
5.25 V 2.5 A USB supply. Budget $60.

## Requirements (anyshape check, 2026-12-12)

| requirement | result | basis |
| --- | --- | --- |
| `within_budget` | holds: $40.20 of $60 | every line priced; printed parts at hobby rates (estimate) |
| `both_joints_sweep_clear` | holds | `sim sweep` pan -90 to 90 deg and tilt -60 to 90 deg, 36 steps each, no contact |
| `tilt_servo_holds_the_head` | holds: 0.0049 N m of 0.196 (safety 39.8) | calc servo_arm_torque; SG90 0.196 N m from the Waveshare listing (datasheet) |

It stands at every extreme pose checked (`pose`, then `check --only stability`: pan -90, 0 and 90
deg with tilt -60 and 90): it tips only past a 15.3 deg slope (estimate, part masses computed).

`wire check` has no errors: six nets (power, ground, two servo PWM, UART both ways), 0.51 A
typical and 1.91 A peak of the supply's 2.5 A (estimate).

## Prices

| item | price | source | kind |
| --- | --- | --- | --- |
| ESP32-CAM | $11.30 | Walmart, third-party seller | estimate, from a search result |
| SG90 servo x2 | $1.69 each | Waveshare SKU 15286 | listing read |
| Raspberry Pi Pico | $4.00 | Adafruit 4864 | listing read |
| USB supply 5.25 V 2.5 A | $8.25 | Adafruit 1995 | listing read |
| JST PH 2 pin cable x3 | $0.75 each | Adafruit 3814 | listing read |
| 0.1 in pin headers, 10 strips of 36 | $4.95 | Adafruit 392 | page read; the four servo leads plug into 3 pin pieces broken off a strip |
| 26 AWG wire, 4 m | $1.90 | Adafruit 1970 | listing read |

All read 2026-12-12.

## Not verified

The Pico drives the servos' signal at 3.3 V; SG90s commonly accept it, but it is not measured here.
Nothing has been printed or powered.
