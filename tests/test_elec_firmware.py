"""out/firmware/main.py from the sensor_board net list."""
from __future__ import annotations

from pathlib import Path

from anyshape.context import HeadlessHost
from anyshape.elec import firmware
from anyshape.project import Project

EX = Path(__file__).resolve().parent.parent / "examples" / "sensor_board"


def test_sensor_board_firmware_compiles_and_names_nets(tmp_path):
    d = HeadlessHost().design(Project.load(EX))
    p = firmware.write(d, tmp_path)
    t = p.read_text()
    compile(t, str(p), "exec")
    assert p == tmp_path / "firmware" / "main.py"
    assert "from machine import" in t and "def loop():" in t
    assert "i2c = I2C(0, sda=Pin(I2C_DATA), scl=Pin(I2C_CLOCK)" in t
    m = firmware.pins_map(d)
    for net in m["firmware"][firmware.controller(m)]:
        assert f"{firmware._ident(net)} = " in t


BUTTER = EX.parent / "butter_robot"


def test_butter_robot_drives_its_bridge_with_capped_pwm(tmp_path, run):
    """`wire firmware` on butter_robot: the camera board drives the L298N's four inputs with PWM, as
    integers MicroPython takes, at zero duty, under the cap the wired v_max=6 puts on the outputs."""
    import shutil
    proj = tmp_path / "butter_robot"
    shutil.copytree(BUTTER, proj, ignore=shutil.ignore_patterns("out", ".anyshape"))
    code, out, err = run(proj, "wire", "firmware")
    assert code == 0, err
    row = [l for l in out if l.startswith("file ")][0]
    assert "controller=cam" in row and "pwm=4" in row and "capped=4" in row
    t = (proj / "out" / "firmware" / "main.py").read_text()
    compile(t, "main.py", "exec")
    for i, gp in zip((1, 2, 3, 4), (12, 13, 14, 15)):
        assert f"DRIVER_IN{i} = {gp}  # cam.gpio{gp}" in t
        assert f"driver_in{i} = PWM(Pin(DRIVER_IN{i}), freq={firmware.BRIDGE_HZ}, duty_u16=0)" in t
    # the bridge drops 1.8 V (L298 datasheet) from the 2S pack's 8.4 V: 6.6 V at full duty, held to 6 V
    d = HeadlessHost().design(Project.load(proj))
    a = firmware.analyse(d)
    hw = a["by_name"]["driver.out1"]["v_hw"]
    top = round(firmware.FULL * 6.0 / hw)
    assert f"TOP_DRIVER = {top}" in t and 0 < top < firmware.FULL
    assert "i2c = I2C(0, sda=Pin(EDGE_SDA), scl=Pin(EDGE_SCL)" in t  # by the sensor's pin names
    assert "def drive(pin, share):" in t and "DRIVER_IN1: (driver_in1, 0, TOP_DRIVER)" in t
    ns = {}  # drive() on a stand-in PWM: never past the cap, never below zero
    exec(t.split("from machine")[0] + t[t.index("TOP_DRIVER ="):t.index("driver_in1 = ")], ns)
    exec(t[t.index("def drive"):t.index("def loop")], ns)
    seen = []
    ns["OUT"] = {12: (type("P", (), {"duty_u16": lambda self, v: seen.append(v)})(), 0, ns["TOP_DRIVER"])}
    ns["drive"](12, 2.0), ns["drive"](12, -1), ns["drive"](12, 0.5)
    assert seen == [top, 0, int(0.5 * top)]


def test_no_controller_writes_nothing(make_project, run):
    proj = make_project({"design.py": '''
        from anyshape import Assembly, assembly, buy
        @assembly
        def lamp():
            a = Assembly()
            a.add("bat", buy("cell", size=(20, 20, 20), pins={"out": {"type": "power_out", "v": [3, 4.2]},
                                                              "gnd": {"type": "gnd"}}))
            a.add("led", buy("led", size=(5, 5, 5), pins={"a": {"type": "power_in", "v": [2.8, 4.5]},
                                                           "k": {"type": "gnd"}}))
            a.wire("bat.out", "led.a")
            a.wire("bat.gnd", "led.k")
            return a
    '''}, name="lamp", root="design:lamp")
    code, out, _ = run(proj, "wire", "firmware")
    assert code == 0 and out[0].startswith("none ") and not (proj.out / "firmware").exists()


def test_esc_signal_runs_at_the_servo_rate():
    """A flight controller pin numbered GPIO5 drives an ESC: 50 Hz, full-scale top, by the ESC's name."""
    from test_elec import BATTERY, BEC, ESC, FC, GOOD, make
    fc = {**FC, "pins": {**FC["pins"], "m1": {**FC["pins"]["m1"], "num": "GPIO5"}}}
    d = make(GOOD, {"battery": BATTERY, "bec": BEC, "fc": fc, "esc": ESC})
    assert firmware.pwm(d) == {"MOTOR1": {"hz": firmware.SERVO_HZ, "top": firmware.FULL, "driver": None, "why": None}}
    t = firmware.main_py(d)
    compile(t, "main.py", "exec")
    assert "MOTOR1 = 5  # fc.m1" in t and "motor1 = PWM(Pin(MOTOR1), freq=50, duty_u16=0)" in t
    assert "OUT = {MOTOR1: (motor1, PULSE_LO, PULSE_HI)}" in t and "TOP_" not in t


def test_esc_share_is_pulse_width_not_duty():
    """An ESC reads a 1 to 2 ms pulse in a 20 ms frame: drive(pin, 0) is the stop pulse and
    drive(pin, 1) full throttle. Before the fix share 0.1 gave a 2 ms pulse, full throttle."""
    from test_elec import BATTERY, BEC, ESC, FC, GOOD, make
    fc = {"pins": {**FC["pins"], "m1": {**FC["pins"]["m1"], "num": "gpio5"}}}
    t = firmware.main_py(make(GOOD, {"battery": BATTERY, "bec": BEC, "fc": fc, "esc": ESC}))
    compile(t, "main.py", "exec")
    assert "motor1 = PWM(Pin(MOTOR1), freq=50, duty_u16=0)" in t  # no pulse at power-up: the ESC stays unarmed
    lo, hi = firmware._duty(1000), firmware._duty(2000)
    assert (lo, hi) == (3277, 6554)
    ns, seen = {}, []
    exec(t[t.index("PULSE_LO, PULSE_HI ="):t.index("motor1 = ")], ns)
    exec(t[t.index("def drive"):t.index("def loop")], ns)
    ns["OUT"] = {5: (type("P", (), {"duty_u16": lambda self, v: seen.append(v)})(), ns["PULSE_LO"], ns["PULSE_HI"])}
    for share in (0, 0.1, 0.5, 1, 2):
        ns["drive"](5, share)
    assert seen == [lo, int(lo + 0.1 * (hi - lo)), int(lo + 0.5 * (hi - lo)), hi, hi]
    S = firmware.SERVO_HZ  # a cap narrows the pulse range from the stop pulse, never below it
    assert [firmware._span({"hz": S, "top": t}) for t in (firmware.FULL, 0)] == [(lo, hi), (lo, lo)]


def test_rp2040_i2c_takes_the_block_its_pins_belong_to():
    """A Pico's GP2 and GP3 are I2C1's SDA and SCL: I2C(0, ...) on them raises 'bad SDA pin' on the
    board. Before the fix the bus was always 0. A pair no block has (GP4, GP7) is bit-banged. The
    controller is the Pico, not the sensor that ties it on two signals and sorts first."""
    from test_elec import make

    def fw(sda, scl, key="pico"):
        mcu = {"pins": {"sda": {"type": "signal", "v": [0, 3.3], "num": f"GP{sda}"},
                        "scl": {"type": "signal", "v": [0, 3.3], "num": f"GP{scl}"}}}
        imu = {"pins": {"sda": {"type": "signal", "v": [0, 3.6]}, "scl": {"type": "signal", "v": [0, 3.6]}}}
        d = make([{"a": "mcu.sda", "b": "imu.sda", "signal": "SDA"}, {"a": "mcu.scl", "b": "imu.scl", "signal": "SCL"}],
                 {"mcu": mcu, "imu": imu})
        d.node("mcu").key = key
        t = firmware.main_py(d)
        compile(t, "main.py", "exec")
        assert "controller mcu." in t
        return next(line for line in t.splitlines() if line.startswith("i2c = "))
    assert fw(2, 3).startswith("i2c = I2C(1, sda=Pin(SDA), scl=Pin(SCL)")
    assert fw(4, 5).startswith("i2c = I2C(0,") and fw(26, 27).startswith("i2c = I2C(1,")
    assert fw(4, 7).startswith("i2c = SoftI2C(sda=Pin(SDA), scl=Pin(SCL)")
    assert fw(2, 3, key="esp32_devkitc").startswith("i2c = I2C(0,")  # any pins route to block 0 on an ESP32


def test_nets_one_name_apart_keep_their_own_constants():
    """'led-a' and 'led_a' both read LED_A: before the fix the second constant overwrote the first,
    so the first net's pin was lost."""
    from test_elec import make
    mcu = {"pins": {"a": {"type": "signal", "v": [0, 3.3], "num": "GP2"},
                    "b": {"type": "signal", "v": [0, 3.3], "num": "GP3"}}}
    led = {"pins": {"x": {"type": "signal", "v": [0, 3.6]}, "y": {"type": "signal", "v": [0, 3.6]}}}
    d = make([{"a": "mcu.a", "b": "led.x", "signal": "led-a"}, {"a": "mcu.b", "b": "led.y", "signal": "led_a"}],
             {"mcu": mcu, "led": led})
    ns: dict = {}
    t = firmware.main_py(d)
    exec(t[t.index("LED_A"):t.index("def loop")].split("\n\n")[0], ns)
    assert {ns["LED_A"], ns["LED_A_2"]} == {2, 3}


def test_a_bare_data_and_clock_are_not_i2c():
    """A LED strip's DATA and a display's SPI CLK: before the fix the firmware opened I2C on them."""
    from test_elec import make
    mcu = {"pins": {"gp5": {"type": "signal", "v": [0, 3.3]}, "gp6": {"type": "signal", "v": [0, 3.3]}}}
    strip, disp = ({"pins": {p: {"type": "signal", "v": [0, 5]}}} for p in ("din", "sck"))
    d = make([{"a": "mcu.gp5", "b": "strip.din", "signal": "DATA"}, {"a": "mcu.gp6", "b": "disp.sck", "signal": "CLK"}],
             {"mcu": mcu, "strip": strip, "disp": disp})
    t = firmware.main_py(d)
    assert "DATA = 5" in t and "CLK = 6" in t and "I2C(" not in t.split("import time")[1]


def test_a_gpio_name_beats_a_pad_number():
    """num is also the KiCad pad number: a pin named gpio12 on pad 3 is GPIO 12. Before the fix the
    firmware wrote RED = 3 under the comment mcu.gpio12. A bare num with a plain name stays as it is."""
    from test_elec import make
    mcu = {"pins": {"gpio12": {"type": "signal", "v": [0, 3.3], "num": "3"},
                    "led2": {"type": "signal", "v": [0, 3.3], "num": "7"}}}
    led = {"pins": {"x": {"type": "signal", "v": [0, 3.6]}, "y": {"type": "signal", "v": [0, 3.6]}}}
    d = make([{"a": "mcu.gpio12", "b": "led.x", "signal": "RED"}, {"a": "mcu.led2", "b": "led.y", "signal": "GREEN"}],
             {"mcu": mcu, "led": led})
    t = firmware.main_py(d)
    assert "RED = 12  # mcu.gpio12" in t and "GREEN = 7  # mcu.led2" in t
    assert firmware._pin("GPIO5", "m1") == 5 and firmware._pin("A0", "a0") == "A0"


def test_rp2040_servo_and_bridge_on_one_pwm_slice_are_reported():
    """GP12 and GP13 are the two channels of PWM slice 6 (RP2040 datasheet 4.5.2): a 50 Hz servo and a
    bridge there cannot both have their rate. main.py says so and names a free slice; GP12 with GP14
    (slices 6 and 7) is clean, and an ESP32 has no such slices."""
    from test_elec import make

    def fw(a, b, key="pico"):
        mcu = {"pins": {"s": {"type": "signal", "v": [0, 3.3], "num": f"GP{a}"},
                        "m": {"type": "signal", "v": [0, 3.3], "num": f"GP{b}"}}}
        dev = {"pins": {"sig": {"type": "signal", "v": [0, 5]}, "in1": {"type": "signal", "v": [0, 5]}}}
        d = make([{"a": "mcu.s", "b": "dev.sig", "signal": "SERVO1"}, {"a": "mcu.m", "b": "dev.in1", "signal": "MOTOR_PWM"}],
                 {"mcu": mcu, "dev": dev})
        d.node("mcu").key = key
        t = firmware.main_py(d)
        compile(t, "main.py", "exec")
        return [line for line in t.splitlines() if "SLICE CONFLICT" in line]
    bad = fw(12, 13)
    assert len(bad) == 1 and "SERVO1 (GP12, 50 Hz)" in bad[0] and "MOTOR_PWM (GP13, 1000 Hz)" in bad[0]
    assert "slice 6" in bad[0] and "slice 0: GP0 or GP1" in bad[0]
    assert fw(12, 14) == [] and fw(12, 13, key="esp32_devkitc") == []
    rates = {"a": {"hz": 50}, "b": {"hz": 1000}}
    assert firmware.slices("pico", "mcu", {"a": 28, "b": 13}, rates) == [(6, ["a", "b"])]  # GP28 wraps to slice 6
    assert firmware.slices("pico", "mcu", {"a": 16, "b": 13}, rates) == []  # GP16 is slice 0
