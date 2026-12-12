"""Controllers: what a machine does, as one plain function the simulation and the board both run
(docs/research/programmable.md).

    from anyshape.sim.controller import controller

    @controller(robot)                  # robot is an @assembly of the design
    def follow(t, sense, memory):       # or follow(t, sense)
        "Turn toward the target."
        return {"wheel_l": 300.0, "wheel_r": -300.0}

`t` is seconds since the start. `sense` maps a path below the assembly to what is read there: a
movable joint gives `{"q", "qd"}` (deg and deg/s, or mm and mm/s), a part with a `beam` port
`{"range"}` (mm along the beam, None when it meets nothing) and a part with a `bump` port
`{"contact", "force"}` (N). `act` maps a driven joint's path to its command: a number is a target
in the joint's own kind (deg/s for a wheel with a rated speed, deg or mm for a joint with limits,
N*m or N for a wheel with no rated speed) and `{"effort": x}` is a torque or force. Every command
is held to the joint's effort, its rated speed and its limits. `memory` is a dict that starts
empty with each run and is the function's own between calls.

`anyshape.sim.dynamics.rollout` runs a design's controllers; `anyshape sim run` shows the result.
No import here is heavy: a design module imports this file every time it is built.
"""
from __future__ import annotations

import inspect
from typing import Any, Callable

Step = Callable[..., dict]
PERIOD_S = 0.01  # s between calls: the firmware skeleton's loop (anyshape/elec/firmware.py,
# time.sleep_ms(10)); an estimate of the board's loop, per project `sim.control_s`


def controller(target: Any):
    """Attach a step function to an assembly: `@controller(asm) def step(t, sense): ...`."""
    if inspect.isfunction(target) or target is None:
        raise TypeError("@controller needs the assembly it runs: @controller(my_assembly) above the function")

    def wrap(fn: Step) -> Step:
        if not callable(fn):
            raise TypeError("@controller(assembly) goes above a function step(t, sense)")
        setattr(target, "controller", fn)
        return fn
    return wrap


def takes_memory(fn: Step) -> bool:
    """Whether `fn` is step(t, sense, memory) rather than step(t, sense)."""
    try:
        ps = [p for p in inspect.signature(fn).parameters.values()
              if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.VAR_POSITIONAL)]
    except (TypeError, ValueError):
        return False
    return len(ps) >= 3 or any(p.kind == p.VAR_POSITIONAL for p in ps)


def of(design: Any) -> list[tuple[str, Step]]:
    """(assembly path, step function) for every controller of a design, by path. A design made
    without definitions (a test) may carry one as `design.controller`: it runs the root."""
    found = {p: getattr(d, "controller", None) for p, d in (getattr(design, "definitions", None) or {}).items()}
    own = getattr(design, "controller", None)
    if callable(own):
        found[""] = own
    return sorted((p, fn) for p, fn in found.items() if callable(fn))


def describe(design: Any) -> list[dict]:
    """Each controller of a design: the assembly it runs, its name, the first line of its text
    and the file that holds it."""
    out = []
    for path, fn in of(design):
        doc = (inspect.getdoc(fn) or "").strip().splitlines()
        out.append({"path": path, "name": getattr(fn, "__name__", "step"), "doc": doc[0] if doc else "",
                    "module": getattr(fn, "__module__", "") or "", "memory": takes_memory(fn)})
    return out


def note(design: Any) -> list[str]:
    """Comment lines for generated firmware: which controller its loop stands for. [] when the
    design has none."""
    rows = describe(design)
    if not rows:
        return []
    out = []
    for r in rows:
        where = f"{r['module']}.py" if r["module"] else "the design"
        on = f"assembly {r['path']}" if r["path"] else "the whole machine"
        args = "t, sense, memory" if r["memory"] else "t, sense"
        out.append(f"# loop() stands for {r['name']}({args}), the design's @controller in {where}, which runs {on}"
                   + (f": {r['doc']}" if r["doc"] else "."))
    out += ["# It is plain Python: read the sensors into sense, call it, write what it returns to the outputs.",
            "# `anyshape sim run` runs the same function in simulation; the board's floats are narrower,",
            "# so a pass there is not a pass here."]
    return out


def local(prefix: str, values: dict) -> dict:
    """The entries of `values` below the assembly at `prefix`, keyed by their path within it."""
    if not prefix:
        return values
    head = prefix.strip("/") + "/"
    return {k[len(head):]: v for k, v in values.items() if k.startswith(head)}


# -- a raw simulator model, no design ---------------------------------------------------------

def sense(model, data) -> dict:
    """{joint name: {"q", "qd"}} in the model's own units (radians, metres): a number each for a
    hinge or a slide, the whole position (7 for a free joint, 4 for a ball) and velocity (6, 3) as
    lists otherwise. A joint with no name is left out."""
    import mujoco
    width = {int(mujoco.mjtJoint.mjJNT_FREE): (7, 6), int(mujoco.mjtJoint.mjJNT_BALL): (4, 3)}
    out = {}
    for j in range(model.njnt):
        name = mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_JOINT, j)
        if name is None:
            continue
        a, d = int(model.jnt_qposadr[j]), int(model.jnt_dofadr[j])
        nq, nv = width.get(int(model.jnt_type[j]), (1, 1))
        if nq == 1:
            out[name] = {"q": float(data.qpos[a]), "qd": float(data.qvel[d])}
        else:
            out[name] = {"q": [float(v) for v in data.qpos[a:a + nq]], "qd": [float(v) for v in data.qvel[d:d + nv]]}
    return out


def run(model, data, step: Step, seconds: float) -> list[tuple[float, dict]]:
    """Step a raw model, calling step(t, sense) before each physics step; act maps actuator name to
    its control value. Returns the trace [(t, sense)], each entry the time and the state the
    controller saw at that time. A control for an actuator the model does not have, or one that is
    not a finite number, raises ValueError."""
    import math

    import mujoco
    ids = {mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_ACTUATOR, a): a for a in range(model.nu)}
    trace = []
    while data.time < seconds:
        t, s = float(data.time), sense(model, data)
        for name, u in (step(t, s) or {}).items():
            if name not in ids:
                have = ", ".join(sorted(str(k) for k in ids)) or "none"
                raise ValueError(f"controller: no actuator named {name!r}; actuators: {have}")
            u = float(u)
            if not math.isfinite(u):
                raise ValueError(f"controller: control for {name!r} at t={t:g} s is {u}, not a finite number")
            data.ctrl[ids[name]] = u
        mujoco.mj_step(model, data)
        trace.append((t, s))
    return trace
