"""butter_robot: a small table robot that carries a butter dish and has a camera.

Frame: the table top is Z=0, +X is forward, +Y is left. Two TT gearmotors drive 65 mm wheels at the
rear; a ball caster on a printed post holds the front. The deck sits above the wheels and carries
the dish; the battery and the motor driver hang under it; the camera board stands at the front, and
an arm carries a downward edge sensor ahead of the caster. A fence around the dish was built by hand
(`shape fence`, `add / fence` in anyshape.json). The firmware owes the design three limits: PWM at
6 V average, cruise at 250 mm/s, braking at 2 m/s2 (see the constants and the requirements).
What it does is `drive_to_the_edge`, its controller: `anyshape sim run --edge 300` runs it on a table.
"""
from anyshape import Assembly, P, assembly, buy, continuous, part, ref, requirement
from anyshape.sim.controller import controller

WHEEL_D = 65.0          # wheel_65mm, from the library
MOTOR_T = 22.5          # TT motor body thickness across the shaft axis, read from its render
MOTOR_HALF_W = 9.4      # TT motor body half width along the shaft axis (render: 27.8 incl. shaft)
# TT motor, Adafruit 3777 (datasheet, https://www.adafruit.com/product/3777, read 2026-12-12): stall
# 0.8 kg.cm and 250 rpm at 6 V. The firmware caps the bridge's PWM at 6 V average (wired v_max=6)
# and the wheel speed at CRUISE; the joint's velocity is that cap, in degrees per second.
TT_STALL_NM = 0.8 * 0.0981              # 0.078 N.m at 6 V, datasheet
CRUISE_MM_S = 250.0                     # a butter dish at walking pace across a table, the design's choice
TT_SPEED = CRUISE_MM_S / (WHEEL_D / 2) * 57.2958   # 441 deg/s at the wheel, computed
CASTER_H = 22.9         # ball_caster height, from the library (Pololu 954 datasheet)
SENSE_S = 0.033         # VL53L0X default timing budget, ~33 ms per reading (ST datasheet), estimate
BRAKE_MM_S2 = 2000.0    # braking the firmware allows: under the dish's slide limit, 0.3 g (mu 0.3, estimate)
TABLE_READS_MM = 61.0   # the edge sensor's beam to the table: deck_z 70 less the arm (4) and the board (4.6), computed
EDGE_STEP_MM = 30.0     # a reading this far past the table is an edge: above the sensor's noise, the design's choice


@part(material="PETG", process="fdm")
def deck(length=P(220.0, 150, 300, "mm"), width=P(120.0, 90, 200, "mm"), t=P(4.0, 3, 8, "mm"),
         driver_x=55.0, arm_x=105.0, arm_y=32.0, post_x=95.0):
    "The chassis plate: the dish on top; the battery, driver and sensor arm under it."
    from build123d import Box, Pos
    from anyshape.lib.features import clearance, holes
    plate = Box(length, width, t)
    # M3 for the L298N (its hole ports, 37 mm square), the caster post and the sensor arm.
    m3 = [(driver_x + dx, dy) for dx in (-18.5, 18.5) for dy in (-18.5, 18.5)] + [(post_x, 0)]
    m3 += [(arm_x, arm_y - 7), (arm_x, arm_y + 7)]
    plate -= Pos(0, 0, t / 2) * holes(clearance("M3"), t, m3)
    return plate, {"top": Pos(0, 0, t / 2), "bottom": Pos(0, 0, -t / 2)}


@part(material="PETG", process="fdm")
def motor_plate(length=P(64.0, 40, 100, "mm"), height=P(26.0, 10, 60, "mm"), t=P(4.0, 3, 8, "mm")):
    "A web from the deck down to one motor; the motor bolts to its side with two M3 screws."
    from build123d import Box, Pos
    return Box(length, t, height), {"top": Pos(0, 0, height / 2)}


@part(material="PETG", process="fdm")
def caster_post(d=P(30.0, 20, 50, "mm"), h=P(43.1, 5, 80, "mm")):
    "A post from the deck down to the ball caster."
    from build123d import Cylinder, Pos
    from anyshape.lib.features import holes
    # An M3 tap hole (2.5 mm) at the top takes the screw down through the deck.
    post = Cylinder(d / 2, h) - Pos(0, 0, h / 2) * holes(2.5, 10, [(0, 0)])
    return post, {"top": Pos(0, 0, h / 2), "bottom": Pos(0, 0, -h / 2)}


@part(material="PETG", process="fdm")
def sensor_arm(length=P(55.0, 30, 90, "mm"), width=P(22.0, 18, 40, "mm"), t=P(4.0, 3, 8, "mm")):
    "Holds the edge sensor ahead of the caster: two M3 to the deck at its back, the sensor's M2.5 at its tip."
    from build123d import Box, Pos
    from anyshape.lib.features import clearance, holes
    arm = Box(length, width, t)
    back, tip = -length / 2 + 5, length / 2 - 10
    arm -= Pos(0, 0, t / 2) * holes(clearance("M3"), t, [(back, -7), (back, 7)])
    arm -= Pos(0, 0, t / 2) * holes(clearance("M2.5"), t, [(tip - 6.4, 0), (tip + 6.4, 0)])
    return arm, {"top": Pos(0, 0, t / 2), "bottom": Pos(0, 0, -t / 2)}


@part(material="PETG", process="fdm")
def cam_mount(w=P(30.0, 20, 60, "mm"), h=P(45.0, 20, 80, "mm"), t=P(4.0, 3, 8, "mm")):
    "An upright plate at the front edge that holds the camera board facing forward."
    from build123d import Box, Pos
    return Box(t, w, h), {"bottom": Pos(0, 0, -h / 2)}


@assembly
def butter_robot(deck_z=P(70.0, 66, 120, "mm"), wheelbase=P(140.0, 130, 200, "mm"),
                 track=P(108.8, 80, 160, "mm")):
    "Differential drive under a deck that carries a butter dish."
    from build123d import Location
    a = Assembly()
    axle_z = WHEEL_D / 2
    t = 4.0
    rear_x = -wheelbase / 2 + 25           # wheel axle X
    front_x = rear_x + wheelbase           # caster X
    nose = front_x + 15                    # the deck's front edge; everything forward follows it
    a.add("deck", deck(length=wheelbase + 80, t=t, driver_x=front_x - 40, arm_x=nose - 5, post_x=front_x),
          at=(0, 0, deck_z + t / 2))
    for side, s in (("l", 1), ("r", -1)):
        # The motor's body runs along Z with the shaft out of its side (+Y): turn it to lie along X.
        body_y = s * (track / 2 - 13 - 2 - MOTOR_HALF_W)
        a.add(f"motor_{side}", buy("tt_motor"),
              at=Location((rear_x + 11, body_y, axle_z), (0, 90, 0) if s > 0 else (0, 90, 180)))
        # The wheel presses onto the motor's D shaft (the clash check sees the shaft in the bore).
        a.add(f"wheel_{side}", buy("wheel_65mm"),
              at=Location((rear_x, s * track / 2, axle_z), (-90 * s, 0, 0)), joint=continuous(effort=TT_STALL_NM, velocity=TT_SPEED),
              fit="press", contact=True)
        plate_y = body_y - s * (MOTOR_HALF_W + t / 2)
        a.add(f"plate_{side}", motor_plate(height=deck_z - axle_z), at=(rear_x - 21, plate_y, (deck_z + axle_z) / 2))
    a.add("caster", buy("ball_caster"), at=(front_x, 0, 0))
    a.add("post", caster_post(h=deck_z - CASTER_H), at=(front_x, 0, (deck_z + CASTER_H) / 2))
    a.add("battery", buy("lipo_2s_1000"), at=(0, 0, deck_z - 16))
    a.add("driver", buy("motor_driver_l298n"), at=Location((front_x - 40, 0, deck_z), (180, 0, 0)))
    a.add("cam_mount", cam_mount(), at=(nose - 8, 0, deck_z + t + 22.5))
    a.add("cam", buy("esp32_cam"), at=Location((nose - 6, 0, deck_z + t + 25), (0, 90, 0)))
    a.add("dish", ref("butter_dish"), at=(-10, 0, deck_z + t))   # the person's own, never costed
    # Edge sensor: on an arm ahead of the caster, looking down; the table reads ~60 mm, an edge reads
    # far or out of range (30 to 1200 mm, Adafruit 3317 page). The firmware stops the motors on it.
    a.add("arm", sensor_arm(), at=(nose - 10 + 55 / 2, 32, deck_z - t / 2))
    a.add("edge", buy("vl53l0x"), at=Location((nose + 35, 32, deck_z - t), (180, 0, 0)))
    # Not on the robot: the person charges the pack with it (listed and priced, never placed).
    a.add("charger", buy("lipo_charger_b3", loose=True))
    # Power: pack to driver; the driver's 5 V regulator feeds the camera board and the edge sensor.
    # Control: four camera GPIOs drive IN1..IN4 with PWM (ENA, ENB stay on their jumpers); GPIO2 reads
    # the edge sensor on GPIO2 (SDA) and GPIO4 (SCL); GPIO4 also gates the flash LED, which glows faintly
    # with the clock (estimate). GPIO 0 and 16 stay free (boot strap, PSRAM).
    for x, y in (("battery.out", "driver.vs"), ("battery.gnd", "driver.gnd"),
                 ("driver.5v_out", "cam.5v_in"), ("driver.gnd", "cam.gnd"),
                 ("driver.5v_out", "edge.vin"), ("driver.gnd", "edge.gnd"), ("cam.gpio2", "edge.sda"), ("cam.gpio4", "edge.scl"),
                 ("cam.gpio12", "driver.in1"), ("cam.gpio13", "driver.in2"),
                 ("cam.gpio14", "driver.in3"), ("cam.gpio15", "driver.in4"),
                 ("driver.out2", "motor_l.mminus"), ("driver.out4", "motor_r.mminus")):
        a.wire(x, y)
    # The bridge passes up to 8.4 V; the firmware's duty cap holds the motors to their 6 V rating.
    a.wire("driver.out1", "motor_l.mplus", v_max=6)
    a.wire("driver.out3", "motor_r.mplus", v_max=6)
    return a


@controller(butter_robot)
def drive_to_the_edge(t, sense, memory):
    "Cruise forward; when the edge sensor stops reading the table, brake to a stop and stay there."
    # The board senses the range only (the motors have no encoders), so the speed is the commanded one.
    # Time is taken from the first call: the board's clock does not start at zero.
    r = sense["edge"]["range"]
    dt = t - memory.get("t", t)
    v = memory.get("v", 0.0)
    if r is None or r > TABLE_READS_MM + EDGE_STEP_MM:
        memory["edge"] = True
    if memory.get("edge"):
        v = max(0.0, v - BRAKE_MM_S2 * dt)
    else:
        v = min(CRUISE_MM_S, v + BRAKE_MM_S2 * dt)
    memory.update(t=t, v=v)
    w = v / (WHEEL_D / 2) * 57.2958     # deg/s at the wheel
    return {"wheel_l": w, "wheel_r": -w}  # the right wheel's axis is the left's mirrored


@requirement
def dish_rests_on_the_deck(design):
    "The dish's footprint lies within the deck, so it cannot rest on the camera or hang off an edge."
    d = design.world_shape("dish").bounding_box()
    k = design.world_shape("deck").bounding_box()
    inside = k.min.X <= d.min.X and d.max.X <= k.max.X and k.min.Y <= d.min.Y and d.max.Y <= k.max.Y
    return inside, f"dish x {d.min.X:.0f}..{d.max.X:.0f}, y {d.min.Y:.0f}..{d.max.Y:.0f} within deck"


@requirement
def stands_loaded(design):
    "Stands on a 15 degree slope with the dish on board (a table is flat; 15 covers a hard stop)."
    from anyshape.sim import statics
    t = statics.tipping(design)
    return t["critical_slope_deg"] >= 15, f"tips at {t['critical_slope_deg']:.1f} deg, {t['mass_g']:.0f} g"


@requirement
def keeps_the_dish_level(design):
    "Pulling away and cruising, the deck pitches under 3 degrees, so the dish does not slide or tip."
    from anyshape.sim import dynamics
    r = dynamics.drive(design, seconds=3.0)
    return r["max_tilt_deg"] < 3.0, f"max pitch {r['max_tilt_deg']:.1f} deg, {r['distance_mm']:.0f} mm in 3 s"


@requirement
def stops_before_the_edge(design):
    "At cruise, the robot stops before its caster reaches a table edge the sensor has just seen."
    caster_x = design.world_shape("caster").bounding_box().center().X
    edge_x = design.world_shape("edge").bounding_box().center().X
    v = CRUISE_MM_S
    stop = v * SENSE_S + v * v / (2 * BRAKE_MM_S2)
    lead = edge_x - caster_x
    return lead >= 1.5 * stop, f"sensor leads the caster by {lead:.0f} mm; stopping takes {stop:.0f} mm"


@requirement
def its_controller_stops_at_the_edge(design):
    "Run in simulation, its controller crosses 300 mm of table and stops with the caster still on it, level."
    from anyshape.sim import dynamics
    r = dynamics.rollout(design, seconds=3.0, edge_mm=300.0)
    ok = (r["stopped_s"] is not None and r["edge_left_mm"] > 0 and r["travel_mm"] > 200
          and not r["fell"] and not r["tipped"] and r["max_tilt_deg"] < 3.0)
    return ok, (f"drove {r['travel_mm']:.0f} mm at up to {r['top_speed_mm_s']:.0f} mm/s, stood from {r['stopped_s']} s "
                f"with {r['edge_left_mm']:.0f} mm of table ahead of the caster; max pitch {r['max_tilt_deg']:.1f} deg")


@requirement
def strong_enough(design):
    "Deck and sensor arm hold three times the dish (15 N) and a 5 N press with PETG's cross-layer yield at a factor of 3."
    from anyshape.sim import calc
    yield_mpa = 30.0     # PETG across layers, Prusament PETG datasheet (the library's material source)
    e_mpa = 1500.0       # PETG modulus, same source
    span = design.world_shape("post").bounding_box().center().X - design.world_shape("plate_l").bounding_box().center().X
    deck = calc.run("beam_simple_center", F=15, L=span, E=e_mpa, I=120 * 4**3 / 12, c=2)["out"]  # plates to post
    arm = calc.run("beam_cantilever_point", F=5, L=45, E=e_mpa, I=22 * 4**3 / 12, c=2)["out"]
    worst = max(deck["stress"], arm["stress"])
    ok = worst * 3 <= yield_mpa and deck["deflection"] <= 2 and arm["deflection"] <= 2
    return ok, (f"deck over {span:.0f} mm {deck['stress']:.1f} MPa, {deck['deflection']:.2f} mm; arm {arm['stress']:.1f} MPa, "
                f"{arm['deflection']:.2f} mm; yield across layers {yield_mpa:.0f} MPa")
