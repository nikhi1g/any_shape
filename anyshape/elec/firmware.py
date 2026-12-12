"""MicroPython pin map and main loop skeleton from a design's net list.

`main_py(design)` -> text of `out/firmware/main.py`: one constant per connected controller pin, named
after its net; PWM for a net that reaches a bridge or speed controller (a node with a switched output)
or is named for a motor, servo or ESC, starting at zero duty and held under the cap a wire's `v_max`
puts on that driver's output; I2C when SDA and SCL nets exist.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from . import analyse, duty, emeta
from .outputs import pins_map

BRIDGE_HZ = 1000  # PWM for a DC motor bridge: a common rate, audible but cool. Estimate.
SERVO_HZ = 50  # servo and RC speed controller frame, 20 ms: the RC convention. Estimate.
FULL = 65535  # MicroPython duty_u16 full scale. Datasheet (MicroPython machine.PWM docs).
PULSE_US = (1000, 2000)  # servo and ESC pulse, stop (or one end) to full (or the other end): the RC convention. Estimate.
I2C_HZ = 400000  # I2C fast mode, 400 kHz (NXP UM10204). Datasheet.


def _ident(net: str) -> str:
    s = re.sub(r"\W", "_", str(net)).upper()
    return s if s and not s[0].isdigit() else f"N_{s}"


def _pin(v: Any, name: Any = None) -> Any:
    """A GPIO number where the name is one (gpio12, IO4, GP15, 7); else the name as printed. With the
    pin's `name` beside its `num`, the one that says GPIO wins: `num` is also the KiCad pad number, so
    a pin named gpio12 with num 3 is GPIO 12 on pad 3."""
    for c in (v, name):
        if c is not None and re.fullmatch(r"(?:gpio|io|gp)\d+", str(c).strip(), re.I):
            v = c
            break
    m = re.fullmatch(r"(?:gpio|io|gp)?(\d+)", str(v).strip(), re.I)
    return int(m[1]) if m else v


def _duty(us: float) -> int:
    """duty_u16 for a pulse of `us` microseconds at SERVO_HZ."""
    return round(FULL * us * SERVO_HZ / 1e6)


def _span(w: dict) -> tuple[int, int]:
    """duty_u16 at share 0 and at share 1 for a `pwm()` entry: 0 to its top for a bridge; for a
    servo or ESC, the stop pulse to the stop pulse plus the capped share of the pulse range."""
    if w["hz"] != SERVO_HZ:
        return 0, w["top"]
    lo, hi = _duty(PULSE_US[0]), _duty(PULSE_US[1])
    return lo, lo + round((hi - lo) * w["top"] / FULL)


def _rp2040_i2c(key: Any, path: str, sda: Any, scl: Any) -> int | None:
    """On an RP2040 (a Pico, a XIAO RP2040) GPIO n is SDA of I2C block (n // 2) % 2 when n is even and
    SCL when odd (RP2040 datasheet, GPIO function table; MicroPython's rp2 I2C refuses other pins).
    The block for that pair, -1 when the pins are no block's pair, None when not an RP2040."""
    if not _rp2040(key, path) or not (isinstance(sda, int) and isinstance(scl, int)):
        return None
    return sda % 4 // 2 if sda % 2 == 0 and scl % 4 == sda % 4 + 1 else -1


def _rp2040(key: Any, path: str) -> bool:
    return bool(re.search(r"pico|rp2040", f"{key or ''} {path}", re.I))


def slices(key: Any, path: str, gpio: dict, pw: dict) -> list[tuple[int, list[str]]]:
    """On an RP2040, GPIO n is channel A (n even) or B (n odd) of PWM slice (n // 2) % 8, and the two
    channels of a slice share one counter, so one frequency (RP2040 datasheet, section 4.5.2). Each
    slice whose PWM nets (`gpio`: net -> GPIO number, `pw`: from `pwm()`) want different rates, with
    its nets; [] when none clash or the controller is not an RP2040."""
    if not _rp2040(key, path):
        return []
    by: dict[int, list[str]] = {}
    for n, g in gpio.items():
        if isinstance(g, int) and n in pw:
            by.setdefault(g // 2 % 8, []).append(n)
    return [(s, ns) for s, ns in sorted(by.items()) if len({pw[n]["hz"] for n in ns}) > 1]


def controller(m: dict) -> str | None:
    """The controller: the node with the most signal nets; of a tie (a board and its I2C sensor, two
    each), the one whose pins are GPIO numbers, not the first by name."""
    fw = m["firmware"]
    return max(fw, key=lambda p: (len(fw[p]), sum(isinstance(_pin(v), int) for v in fw[p].values()))) if fw else None


def pwm(design: Any, a: dict | None = None, ctrl: str | None = None) -> dict:
    """{net: {"hz", "top", "driver", "why"}} for each of the controller's signal nets that wants PWM.
    `top` is the highest duty_u16: full scale, or the share a capped switched output allows."""
    a = a or analyse(design)
    m = pins_map(design, a)
    ctrl = ctrl or controller(m)
    out = {}
    for net in (m["firmware"].get(ctrl) or {}) if ctrl else {}:
        others = [q for q in m["nets"][net]["pins"] if a["pins"][q]["path"] != ctrl]
        drivers = [a["pins"][q]["path"] for q in others
                   if any(duty(a["pins"][p]) for p in a["by_path"].get(a["pins"][q]["path"], ()))]
        named = re.search(r"motor|servo|esc|pwm", net, re.I)
        if not drivers and not named:
            continue
        drv = drivers[0] if drivers else None
        kind = " ".join(str(emeta(a["index"].get(p)).get("role") or "") + " " + p for p in [drv or ""] + others)
        hz = SERVO_HZ if re.search(r"servo|(^|[^a-z])esc", f"{net} {kind}", re.I) else BRIDGE_HZ
        top, why = FULL, None
        for p in a["by_path"].get(drv, ()) if drv else ():
            n = a["by_name"].get(a["net_of"].get(p, ""))
            if duty(a["pins"][p]) and n and n.get("v_cap") is not None and n.get("v_hw"):
                share = min(1.0, n["v_cap"] / n["v_hw"])
                if round(FULL * share) < top:
                    top = round(FULL * share)
                    why = f"{p} held to {n['v_cap']:g} V of {n['v_hw']:g} V (wired v_max; computed)"
        out[net] = {"hz": hz, "top": top, "driver": drv, "why": why}
    return out


def main_py(design: Any) -> str:
    a = analyse(design)
    m = pins_map(design, a)
    path = controller(m)
    sig = m["firmware"].get(path, {}) if path else {}
    L = [f'"""Firmware for {m["design"] or "design"}, controller {path}. Generated; edit the loop."""',
         "from machine import Pin, PWM, I2C", "import time", ""]
    names: dict = {}  # net -> its constant; nets one name apart ('led-a', 'led_a') get _2, _3 ...
    for net in sig:
        base = c = _ident(net)
        k = 1
        while c in names.values():
            k += 1
            c = f"{base}_{k}"
        names[net] = c
    own = {e["net"]: name for name, e in m["nodes"][path]["pins"].items()} if path else {}
    for net, pin in sig.items():
        L.append(f"{names[net]} = {_pin(pin, own.get(net))!r}  # {path}.{own.get(net, pin)}")
    L.append("")
    pw = pwm(design, a, path) if path else {}
    if pw:
        L.append(f"# PWM starts at zero duty: no motor turns at power-up. {BRIDGE_HZ} Hz for a bridge (estimate), "
                 f"{SERVO_HZ} Hz for a servo or ESC.")
        gpio = {n: _pin(sig[n], own.get(n)) for n in pw}
        clash = slices(m["nodes"][path].get("key"), path, gpio, pw)
        used = {g // 2 % 8 for g in gpio.values() if isinstance(g, int)}
        free = [s for s in range(8) if s not in used]
        for s, ns in clash:  # the pins are wired by the design, so this is said, not moved
            who = " and ".join(f"{names[n]} (GP{gpio[n]}, {pw[n]['hz']} Hz)" for n in ns)
            L.append(f"# PWM SLICE CONFLICT: {who} share RP2040 PWM slice {s}, so one frequency: the last set wins. "
                     "Wire one to a pin of a free slice" + (f" (slice {free[0]}: GP{2 * free[0]} or GP{2 * free[0] + 1})"
                                                           if free else "") + ".")
        span = {n: _span(w) for n, w in pw.items()}  # duty_u16 at share 0 and at share 1
        if any(w["hz"] == SERVO_HZ for w in pw.values()):
            L.append(f"PULSE_LO, PULSE_HI = {_duty(PULSE_US[0])}, {_duty(PULSE_US[1])}  # {PULSE_US[0]} and "
                     f"{PULSE_US[1]} us of the {1e6 / SERVO_HZ:g} us frame: stop and full for an ESC (RC convention)")
        tops = {}
        for n, w in pw.items():
            if w["top"] < FULL:
                c = f"TOP_{_ident(w['driver'])}"
                if c not in tops:
                    tops[c] = span[n][1]
                    L.append(f"{c} = {span[n][1]}  # {w['top'] / FULL:.0%} of full: {w['why']}")
        for n, w in pw.items():
            L.append(f"{names[n].lower()} = PWM(Pin({names[n]}), freq={w['hz']}, duty_u16=0)")
    # by net or pin name; a bare DATA or CLK is as often a LED strip or an SPI clock, so it needs I2C_
    alias = {"SDA": r"(I2C_?)?SDA\d*|I2C_?DATA", "SCL": r"(I2C_?)?SCL\d*|I2C_?(CLOCK|CLK)"}

    def bus(k: str, n: str) -> bool:
        ends = [str(sig[n]), n.rsplit(".", 1)[-1]] + [q.rsplit(".", 1)[-1] for q in m["nets"][n]["pins"]]
        return bool(re.fullmatch(alias[k], n, re.I)) or any(e.lower() == k.lower() for e in ends)
    i2c = {k: next((n for n in sig if n not in pw and bus(k, n)), None) for k in ("SDA", "SCL")}
    if all(i2c.values()):
        sda, scl = names[i2c["SDA"]], names[i2c["SCL"]]
        blk = _rp2040_i2c(m["nodes"][path].get("key"), path, _pin(sig[i2c["SDA"]], own.get(i2c["SDA"])),
                          _pin(sig[i2c["SCL"]], own.get(i2c["SCL"])))
        if blk is None or blk >= 0:
            L.append(f"i2c = I2C({blk or 0}, sda=Pin({sda}), scl=Pin({scl}), freq={I2C_HZ})")
        else:
            L += ["from machine import SoftI2C  # these pins are not one RP2040 I2C block's SDA and SCL",
                  f"i2c = SoftI2C(sda=Pin({sda}), scl=Pin({scl}), freq={I2C_HZ})"]
    if pw:  # one way to set a duty, so no caller can pass a capped output's top
        servo = {n: w["hz"] == SERVO_HZ for n, w in pw.items()}
        lo = {n: "PULSE_LO" if servo[n] else "0" for n in pw}
        top = {n: f"TOP_{_ident(w['driver'])}" if w["top"] < FULL else ("PULSE_HI" if servo[n] else str(FULL))
               for n, w in pw.items()}
        L += ["OUT = {" + ", ".join(f"{names[n]}: ({names[n].lower()}, {lo[n]}, {top[n]})" for n in pw) + "}",
              "", "", "def drive(pin, share):",
              '    "Set the PWM on pin (a constant above) to share, 0 to 1, of its range: duty for a bridge, '
              'pulse width from stop to its top for a servo or ESC."',
              "    pwm, lo, top = OUT[pin]", "    pwm.duty_u16(int(lo + max(0.0, min(1.0, share)) * (top - lo)))"]
    from ..sim.controller import note  # the design's @controller, when it has one: what the loop is to do
    L += ["", "", *note(design), "def loop():", "    pass", "", "", "while True:", "    loop()", "    time.sleep_ms(10)", ""]
    return "\n".join(L)


def write(design: Any, out: Any = None) -> Path:
    p = Path(out or "out") / "firmware" / "main.py"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(main_py(design))
    return p
