"""Rigid-body dynamics with MuJoCo, headless: settle, drive, drop. Every result is numbers.

The floor is the plane z = 0. A slope tilts gravity instead of the floor: driving uphill along
the unit vector D on a slope of angle t, gravity is -g (sin t D + cos t Z), g = 9.80665 m/s^2
(standard gravity, ISO 80000-3).
Joint values in and out are in design units: degrees and millimetres; torques in N*m, forces in N.

A design's controllers (`anyshape.sim.controller`) run in `rollout`: each is called every
`sim.control_s` with what the machine senses and answers with commands for its driven joints.
"""
from __future__ import annotations

import math
import time
from typing import Any, Callable

import numpy as np

from . import controller as ctl
from . import kinematics as kin
from . import mjcf

G = 9.80665
WARNINGS: list = []  # the simulator's last warnings (bounded); without a handler it writes a log file


def _note(msg: str) -> None:
    WARNINGS.append(msg)
    del WARNINGS[:-20]


TIP_DEG = 30.0  # tilt from the start that counts as tipped over; `sim.tip_deg`
DROP_MM = 750.0  # estimate: a table's height, 720 to 760 mm for dining and work tables; what lies past an edge
TABLE_MM = 1000.0  # how far a table with an edge reaches behind and to each side of the machine
FELL_MM = 10.0  # the centre of mass ending this far below its start counts as fallen
LATENCY_S = 0.033  # estimate: one range reading, the VL53L0X's default timing budget of 33 ms
# (ST VL53L0X datasheet DS11555, "ranging profiles"); per sensor `meta.latency_s`


def _setting(design, key, default):
    return mjcf._setting(design, key, default)


def drive_plan(design) -> tuple[np.ndarray, dict]:
    """The forward direction (horizontal unit vector) and the sign each driven wheel turns.

    A continuous joint with an effort whose axis is not vertical is a driven wheel. Turning by
    +w about axis a, it rolls the machine along a x Z. Forward is the first wheel's direction; a
    wheel whose axis is mirrored gets the sign -1.
    """
    k = kin.structure(design)
    dirs = {}
    for j in k.joints.values():
        if j.kind == "continuous" and j.effort:
            d = np.cross(j.world[:3, 2], [0.0, 0.0, 1.0])
            if np.linalg.norm(d) > 0.5:
                dirs[j.path] = d / np.linalg.norm(d)
    if not dirs:
        return np.array([1.0, 0.0, 0.0]), {}
    fwd = next(iter(dirs.values()))
    return fwd, {p: (1.0 if d @ fwd > 0 else -1.0) for p, d in dirs.items()}


def uphill_dir(fwd, heading_deg: float = 0.0) -> np.ndarray:
    """Uphill: forward turned by `heading_deg` about Z (0 climbs straight up, 90 crosses the slope
    with uphill on the left)."""
    a = math.radians(heading_deg)
    c, s = math.cos(a), math.sin(a)
    f = np.asarray(fwd, float)
    return np.array([c * f[0] - s * f[1], s * f[0] + c * f[1], 0.0])


def gravity(slope_deg: float, uphill) -> tuple[float, float, float]:
    t = math.radians(slope_deg)
    u = np.asarray(uphill, float)
    g = -G * (math.sin(t) * u + math.cos(t) * np.array([0.0, 0.0, 1.0]))
    return tuple(float(x) for x in g)


class Sim:
    """A compiled model of a design, ready to step."""

    def __init__(self, design, *, base: str = "auto", lift_mm: float = 1.0, slope_deg: float = 0.0,
                 uphill=None, timestep: float = 0.001, reserve: float = 1.0, edge_mm: float | None = None,
                 drop_mm: float | None = None):
        """`edge_mm`: the floor is a table that ends this far ahead of the machine's front support
        along forward (`drive_plan`: the way its wheels roll it, +X with none), with a drop of
        `drop_mm` (or `sim.drop_mm`) past it."""
        import mujoco
        self.mj = mujoco
        if mujoco.get_mju_user_warning() is None:  # keep MUJOCO_LOG.TXT out of the project folder
            mujoco.set_mju_user_warning(_note)
        self.design = design
        self.forward = drive_plan(design)[0]
        if uphill is None:
            uphill = self.forward
        self.uphill = np.asarray(uphill, float)
        xml, files, self.info = mjcf.build(design, base=base, lift_mm=lift_mm,
                                           gravity=gravity(slope_deg, self.uphill), timestep=timestep,
                                           reserve=reserve)
        self.k = kin.structure(design)
        self.edge_mm = self.front = None
        if edge_mm is not None:
            self.edge_mm = float(edge_mm)
            self.front = _support(design, self.k, self.forward)[1]
            drop = float(_setting(design, "sim.drop_mm", DROP_MM) if drop_mm is None else drop_mm)
            xml = _table(xml, self.forward, self.front + self.edge_mm, drop)
        self.model = mujoco.MjModel.from_xml_string(xml, files)
        self.data = mujoco.MjData(self.model)
        mujoco.mj_forward(self.model, self.data)
        m = self.model
        self.base = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "base")
        self.jid = {p: mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, p) for p in self.k.joints}
        self.aid = {p: mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_ACTUATOR, p) for p in self.info["actuators"]}
        self._own = {a: (m.actuator_gainprm[a].copy(), m.actuator_biasprm[a].copy(), int(m.actuator_biastype[a]))
                     for a in self.aid.values()}  # each actuator's own loop, to put back after an effort command
        self.clamped = {p: 0 for p in self.aid}  # commands a controller gave beyond the joint's limits
        self._sensors: dict | None = None
        self._read: dict = {}

    # -- units ---------------------------------------------------------------------------
    def _si(self, path: str, v: float) -> float:
        return v / 1000 if self.k.joints[path].kind == "slider" else math.radians(v)

    def _du(self, path: str, v: float) -> float:
        return v * 1000 if self.k.joints[path].kind == "slider" else math.degrees(v)

    def q(self, path: str) -> float:
        return self._du(path, float(self.data.qpos[self.model.jnt_qposadr[self.jid[path]]]))

    def set_q(self, path: str, value: float) -> None:
        self.data.qpos[self.model.jnt_qposadr[self.jid[path]]] = self._si(path, value)
        self.mj.mj_forward(self.model, self.data)

    def control(self, values: dict) -> None:
        """Targets in design units: position (deg, mm), velocity (deg/s, mm/s) or motor (N*m, N)."""
        for p, a in self.aid.items():
            kind = self.info["actuators"][p]
            if kind == "position":
                v = self._si(p, values.get(p, self.k.joints[p].value))
            elif kind == "velocity":
                v = self._si(p, values.get(p, 0.0))
            else:
                v = float(values.get(p, 0.0))
            self.data.ctrl[a] = v

    def _loop(self, a: int, own: bool) -> None:
        """An actuator's own position or speed loop (`own`), or a plain motor: force = control."""
        m = self.model
        gain, bias, kind = self._own[a]
        if own:
            m.actuator_gainprm[a], m.actuator_biasprm[a], m.actuator_biastype[a] = gain, bias, kind
        else:
            m.actuator_gainprm[a, 0] = 1.0
            m.actuator_biastype[a] = int(self.mj.mjtBias.mjBIAS_NONE)

    def act(self, values: dict, prefix: str = "") -> None:
        """A controller's commands, by path below `prefix`: a number is a target in the actuator's
        kind (as `control`), `{"effort": x}` a torque or force. An effort is held to the joint's
        effort, a speed to its rated speed, a position to its limits; `clamped` counts each
        command cut. A joint not named keeps its last command."""
        head = prefix.strip("/") + "/" if prefix else ""
        for name, v in (values or {}).items():
            p = head + str(name)
            if p not in self.aid:
                why = "is not a joint" if p not in self.k.joints else "has no effort, so nothing drives it"
                raise ValueError(f"a controller commands {p!r}, which {why}; driven: {', '.join(sorted(self.aid)) or 'none'}")
            j, a, kind = self.k.joints[p], self.aid[p], self.info["actuators"][p]
            effort = isinstance(v, dict) and "effort" in v
            try:
                x = float(v["effort"] if effort else v["target"] if isinstance(v, dict) else v)
            except (KeyError, TypeError, ValueError):
                raise ValueError(f"a controller commands {p!r} with {v!r}: give a number, or {{'effort': x}}") from None
            if not math.isfinite(x):
                raise ValueError(f"a controller commands {p!r} with {x}: not a number")
            e = abs(float(j.effort))
            if effort or kind == "motor":
                lo, hi = -e, e
            elif kind == "velocity":
                lo, hi = -abs(float(j.velocity)), abs(float(j.velocity))
            else:
                lo, hi = (j.lo, j.hi) if j.lo is not None and j.hi is not None else (-math.inf, math.inf)
            u = min(max(x, lo), hi)
            if u != x:
                self.clamped[p] += 1
            self._loop(a, own=not effort)
            self.data.ctrl[a] = u if effort or kind == "motor" else self._si(p, u)

    def sensors(self) -> dict:
        """The sensors the machine's parts declare by a port: `beam` is a range sensor that looks
        along the port's +Z, `bump` a contact sensor on the part. path -> its facts."""
        if self._sensors is None:
            self._sensors = out = {}
            m, design = self.model, self.design
            for name, link in self.k.links.items():
                body = self.mj.mj_name2id(m, self.mj.mjtObj.mjOBJ_BODY, name)
                inv = np.linalg.inv(self.info["frames"][name])
                for p in link.leaves:
                    n = design.node(p)
                    ports, meta = n.ports or {}, n.meta or {}
                    if "beam" in ports:
                        b = inv @ kin.mat(n.world) @ kin.mat(ports["beam"])
                        span = meta.get("range_mm")
                        out[p] = {"kind": "range", "body": body, "at": b[:3, 3] / 1000, "dir": b[:3, 2].copy(),
                                  "span": tuple(float(x) for x in span) if span else None,
                                  "every": float(meta.get("latency_s", LATENCY_S))}
                    elif "bump" in ports:
                        ids = [g for g in range(m.ngeom) if (m.geom(g).name or "").split(":")[0] == p]
                        out[p] = {"kind": "contact", "geoms": set(ids), "every": 0.0}
        return self._sensors

    def _measure(self, s: dict) -> dict:
        m, d = self.model, self.data
        if s["kind"] == "range":
            r = d.xmat[s["body"]].reshape(3, 3)
            hit = np.zeros(1, np.int32)
            # the nearest thing along the beam that is not the sensor's own rigid group
            dist = self.mj.mj_ray(m, d, d.xpos[s["body"]] + r @ s["at"], r @ s["dir"], None, 1, s["body"], hit)
            mm = None if dist < 0 else float(dist) * 1000
            if mm is not None and s["span"]:
                mm = None if mm > s["span"][1] else max(mm, s["span"][0])
            return {"range": mm}
        f, tot = np.zeros(6), 0.0
        for i in range(d.ncon):
            c = d.contact[i]
            if c.geom1 in s["geoms"] or c.geom2 in s["geoms"]:
                self.mj.mj_contactForce(m, d, i, f)
                tot += abs(float(f[0]))
        return {"contact": tot > 0.0, "force": tot}

    def sense(self) -> dict:
        """What a controller is given, by path: each movable joint's `q` and `qd` in design units,
        each range sensor's `range` (mm, None when the beam meets nothing or is past its span) and
        each contact sensor's `contact` and `force` (N). A range reading is as old as its sensor
        takes to read (`meta.latency_s`)."""
        m, d = self.model, self.data
        out = {p: {"q": self._du(p, float(d.qpos[m.jnt_qposadr[j]])), "qd": self._du(p, float(d.qvel[m.jnt_dofadr[j]]))}
               for p, j in self.jid.items()}
        for p, s in self.sensors().items():
            got = self._read.get(p)
            if got is None or d.time >= got[0] + s["every"] - 1e-9:
                got = self._read[p] = (float(d.time), self._measure(s))
            out[p] = {**out.get(p, {}), **got[1]}
        return out

    def run_controllers(self, seconds: float, steps: list, period: float = ctl.PERIOD_S,
                        every: Callable | None = None) -> dict:
        """Step for `seconds`, calling each `(path, step)` every `period` with `sense()` below its
        path and applying what it answers with `act`. Returns the peak effort per joint, the step
        count, the calls made and each sensor's readings (`last`, `min`, `max`, `none`)."""
        m, d = self.model, self.data
        n = max(1, int(round(seconds / m.opt.timestep)))
        peak = {p: 0.0 for p in self.aid}
        self.control({})  # until a controller says otherwise, joints hold their pose and wheels stand
        memory = [{} for _ in steps]
        keeps = [ctl.takes_memory(fn) for _, fn in steps]
        t0, due, calls = float(d.time), float(d.time), 0
        seen = {p: {"kind": s["kind"], "last": None, "min": None, "max": None, "none": 0} for p, s in self.sensors().items()}
        key = {"range": "range", "contact": "force"}
        for i in range(n):
            if d.time >= due - 1e-9:
                s = self.sense()
                for p, row in seen.items():
                    v = s[p][key[row["kind"]]]
                    row["last"] = v
                    if v is None:
                        row["none"] += 1
                    else:
                        row["min"] = v if row["min"] is None else min(row["min"], v)
                        row["max"] = v if row["max"] is None else max(row["max"], v)
                for (path, fn), mem, keep in zip(steps, memory, keeps):
                    mine = ctl.local(path, s)
                    t = float(d.time) - t0
                    try:
                        out = fn(t, mine, mem) if keep else fn(t, mine)
                    except Exception as e:  # noqa: BLE001  design code may raise anything
                        hint = f"; it senses {', '.join(sorted(mine)) or 'nothing'}" if isinstance(e, KeyError) else ""
                        raise ValueError(f"controller {getattr(fn, '__name__', 'step')} failed at {t:.3f} s: "
                                         f"{type(e).__name__}: {e}{hint}") from e
                    if out is not None and not isinstance(out, dict):
                        raise ValueError(f"controller {getattr(fn, '__name__', 'step')} returned {type(out).__name__}: "
                                         "it returns a dict of joint path to command, or None")
                    self.act(out or {}, path)
                calls += 1
                due += period
            self.mj.mj_step(m, d)
            for p, a in self.aid.items():
                peak[p] = max(peak[p], abs(float(d.actuator_force[a])))
            if every is not None:
                every(i)
        return {"steps": n, "peak": peak, "calls": calls, "sensors": seen}

    def base_pose(self) -> tuple[np.ndarray, np.ndarray]:
        return self.data.xpos[self.base].copy() * 1000, self.data.xmat[self.base].reshape(3, 3).copy()

    def com(self) -> np.ndarray:
        """Centre of mass of the whole machine, mm."""
        return self.data.subtree_com[self.base].copy() * 1000

    def contact_force(self) -> float:
        """Sum of the normal contact forces, N."""
        f = np.zeros(6)
        tot = 0.0
        for i in range(self.data.ncon):
            self.mj.mj_contactForce(self.model, self.data, i, f)
            tot += abs(f[0])
        return tot

    def run(self, seconds: float, controls: dict | Callable | None = None, every: Callable | None = None) -> dict:
        """Step for `seconds`; returns the peak actuator effort per joint and the step count."""
        m, d = self.model, self.data
        n = max(1, int(round(seconds / m.opt.timestep)))
        peak = {p: 0.0 for p in self.aid}
        static = isinstance(controls, dict) or controls is None
        if static:
            self.control(controls or {})
        for i in range(n):
            if not static:
                self.control(controls(d.time))
            self.mj.mj_step(m, d)
            for p, a in self.aid.items():
                peak[p] = max(peak[p], abs(float(d.actuator_force[a])))
            if every is not None:
                every(i)
        return {"steps": n, "peak": peak}

    def lowest(self) -> float:
        """Lowest point of the machine's geometry now, mm above the floor."""
        m, d = self.model, self.data
        z = math.inf
        for g in range(m.ngeom):
            if m.geom_bodyid[g] == 0:
                continue
            k = m.geom_dataid[g]
            if m.geom_type[g] == self.mj.mjtGeom.mjGEOM_MESH and k >= 0:
                v = m.mesh_vert[m.mesh_vertadr[k]: m.mesh_vertadr[k] + m.mesh_vertnum[k]]
                z = min(z, float((v @ d.geom_xmat[g].reshape(3, 3).T + d.geom_xpos[g])[:, 2].min()))
        return z * 1000

    def orient(self, tilt_deg: float, axis, height_mm: float) -> None:
        """Turn a free machine by `tilt_deg` about `axis` through its centre of mass, then place
        its lowest point `height_mm` above the floor."""
        from scipy.spatial.transform import Rotation
        m, d = self.model, self.data
        j = self.mj.mj_name2id(m, self.mj.mjtObj.mjOBJ_JOINT, "base")
        a = m.jnt_qposadr[j]
        ax = np.asarray(axis, float)
        r = Rotation.from_rotvec(math.radians(tilt_deg) * ax / np.linalg.norm(ax))
        c = d.subtree_com[self.base].copy()
        d.qpos[a: a + 3] = c + r.apply(d.qpos[a: a + 3] - c)
        q = d.qpos[a + 3: a + 7]
        x, y, z, w = (r * Rotation.from_quat([q[1], q[2], q[3], q[0]])).as_quat()
        d.qpos[a + 3: a + 7] = (w, x, y, z)
        self.mj.mj_forward(m, d)
        d.qpos[a + 2] += (height_mm - self.lowest()) / 1000
        self.mj.mj_forward(m, d)

    @property
    def unstable(self) -> bool:
        """The solver met a NaN or a huge acceleration and reset: the numbers are not to be trusted."""
        W = self.mj.mjtWarning
        return any(self.data.warning[int(w)].number for w in (W.mjWARN_BADQPOS, W.mjWARN_BADQVEL, W.mjWARN_BADQACC))

    def speeds(self) -> tuple[float, float]:
        """Largest linear (mm/s) and joint (deg/s or mm/s) speed now."""
        v = self.data.qvel
        lin = float(np.linalg.norm(v[:3]) * 1000) if self.info["free"] else 0.0
        js = [abs(self._du(p, float(v[self.model.jnt_dofadr[j]]))) for p, j in self.jid.items()]
        return lin, max(js, default=0.0)


def _tilt(r0: np.ndarray, r1: np.ndarray) -> float:
    return math.degrees(math.acos(max(-1.0, min(1.0, float(r0[:, 2] @ r1[:, 2])))))


def _joint_rows(sim: Sim, peak: dict, start: dict) -> dict:
    out = {}
    for p, j in sim.k.joints.items():
        row = {"start": round(start[p], 3), "end": round(sim.q(p), 3), "unit": j.unit}
        if p in peak:
            row.update(peak=round(peak[p], 4), effort=j.effort,
                       saturated=bool(j.effort and peak[p] >= 0.99 * float(j.effort)))
        out[p] = row
    return out


def _support(design, k, fwd) -> tuple[float, float]:
    """The machine's lowest point (mm, design Z) and how far along `fwd` its front support reaches:
    the foremost point of what stands within 2 mm of that level."""
    machine = [design.node(p) for l in k.links.values() for p in l.leaves if design.node(p).kind != "reference"]
    floor = min((z for x in machine if (z := kin.lowest(design, x)) is not None), default=0.0)
    feet = []
    for x in machine:
        v = kin.hull(design, x) if x.shape_key else None
        if v is not None:
            w = kin.mat(x.world)
            p = v @ w[:3, :3].T + w[:3, 3]
            feet += list(p[p[:, 2] < floor + 2.0])
    return floor, max((float(np.asarray(f)[:2] @ np.asarray(fwd)[:2]) for f in feet), default=0.0)


def _table(xml: str, fwd, edge_at_mm: float, drop_mm: float) -> str:
    """The model with its floor made a table: a block whose top is z = 0 and whose far face stands
    `edge_at_mm` along `fwd` from the origin, and the ground `drop_mm` below."""
    import re
    f = np.asarray(fwd, float)
    half = (edge_at_mm + TABLE_MM) / 2000  # from TABLE_MM behind the origin to the edge
    c = f[:2] * (edge_at_mm / 1000 - half)
    col = 'contype="2" conaffinity="1" friction="0.0001 0.005 0.0001"'
    block = (f'<geom name="sim:floor" type="box" size="{half:.6g} {TABLE_MM / 1000:.6g} {drop_mm / 2000:.6g}" '
             f'pos="{c[0]:.6g} {c[1]:.6g} {-drop_mm / 2000:.6g}" euler="0 0 {math.atan2(f[1], f[0]):.9g}" {col}/>\n'
             f'    <geom name="sim:ground" type="plane" size="0 0 1" pos="0 0 {-drop_mm / 1000:.6g}" {col}/>')
    out, n = re.subn(r'<geom name="sim:floor"[^>]*/>', lambda _: block, xml, count=1)
    if n != 1:
        raise ValueError("the model has no floor to end at an edge")
    return out


def rollout(design, seconds: float = 2.0, controls: dict | Callable | None = None, slope_deg: float = 0.0,
            *, base: str = "auto", heading_deg: float = 0.0, controllers: bool = True,
            edge_mm: float | None = None, drop_mm: float | None = None) -> dict:
    """Run under gravity for `seconds`: the design starts 1 mm above the floor at its built pose.
    Its controllers run (`anyshape.sim.controller`), each called every `sim.control_s` (default
    0.01 s) with what the machine senses; with none, with `controllers=False` or with `controls`
    given, actuated joints hold their pose (or follow `controls`).

    `edge_mm` makes the floor a table that ends that far ahead of the machine's front support,
    with a drop of `drop_mm` (default `sim.drop_mm`, else a table's height) past it.

    Returns `settled`, `tipped`, `tilt_deg`, `moved_mm` (of the base), `sank_mm` (drop of the
    centre of mass), per joint `start`, `end`, `peak` effort and `saturated`, and `wall_s`. With
    controllers also `controllers` (path, name, calls), `control_s`, `sensors` (per sensor `last`,
    `min`, `max` and how often it read nothing), `travel_mm` (of the front support along forward),
    `top_speed_mm_s`, `speed_mm_s` at the end, `stopped_s` (since when it has stood, base and joints;
    None when it moves at the end) and per joint `clamped` (commands cut to its limits). With an edge also
    `edge_left_mm` (table left ahead of the front support; negative when it is past the edge)
    and `fell`.
    """
    t0 = time.perf_counter()
    fwd = drive_plan(design)[0]
    steps = ctl.of(design) if controllers and controls is None else []
    sim = Sim(design, base=base, slope_deg=slope_deg, uphill=uphill_dir(fwd, heading_deg), edge_mm=edge_mm, drop_mm=drop_mm)
    ahead = sim.forward  # travel and the edge are along forward, whichever way the slope runs
    p0, r0 = sim.base_pose()
    c0 = sim.com()
    start = {p: sim.q(p) for p in sim.k.joints}
    max_tilt = [0.0]
    front = sim.front if sim.front is not None else _support(design, sim.k, ahead)[1] if steps else 0.0
    spot = r0.T @ (np.array([*(ahead[:2] * front), 0.0]) - p0)  # the front support, fixed to the base
    dt = sim.model.opt.timestep
    st = {"top": 0.0, "since": None}

    def watch(i):
        if i % 10 == 0:
            max_tilt[0] = max(max_tilt[0], _tilt(r0, sim.data.xmat[sim.base].reshape(3, 3)))
            if steps:
                if sim.info["free"]:
                    st["top"] = max(st["top"], float(sim.data.qvel[:3] @ ahead) * 1000)
                lin, jv = sim.speeds()
                if lin >= 5.0 or jv >= 1.0:  # the same test as `settled`
                    st["since"] = None
                elif st["since"] is None:
                    st["since"] = (i + 1) * dt

    if steps:
        period = max(dt, float(_setting(design, "sim.control_s", ctl.PERIOD_S)))
        res = sim.run_controllers(seconds, steps, period, watch)
    else:
        res = sim.run(seconds, controls, watch)
    p1, r1 = sim.base_pose()
    lin, jv = sim.speeds()
    tilt = _tilt(r0, r1)
    tip = float(_setting(design, "sim.tip_deg", TIP_DEG))
    sank = float(c0[2] - sim.com()[2])
    out = {"seconds": seconds, "slope_deg": slope_deg, "heading_deg": heading_deg, "free": sim.info["free"],
           "settled": bool(lin < 5.0 and jv < 1.0), "tipped": bool(sim.info["free"] and max(tilt, max_tilt[0]) > tip),
           "tilt_deg": round(tilt, 2), "max_tilt_deg": round(max(max_tilt[0], tilt), 2),
           "moved_mm": round(float(np.linalg.norm(p1 - p0)), 2),
           "sank_mm": round(sank, 2),
           "joints": _joint_rows(sim, res["peak"], start), "steps": res["steps"], "unstable": sim.unstable}
    travel = float(((p1 + r1 @ spot) - (p0 + r0 @ spot)) @ ahead)
    if steps:
        names = ctl.describe(design)
        out.update(controllers=[{"path": r["path"], "name": r["name"], "calls": res["calls"]} for r in names],
                   control_s=period, travel_mm=round(travel, 1), top_speed_mm_s=round(st["top"], 1),
                   speed_mm_s=round(lin, 1), stopped_s=None if st["since"] is None else round(st["since"], 2),
                   sensors={p: {k: (round(v, 2) if isinstance(v, float) else v) for k, v in row.items()}
                            for p, row in res["sensors"].items()})
        for p, row in out["joints"].items():
            if p in sim.clamped:
                row["clamped"] = sim.clamped[p]
    if sim.edge_mm is not None:
        out.update(edge_mm=sim.edge_mm, edge_left_mm=round(sim.edge_mm - travel, 1), fell=bool(sank > FELL_MM))
    out.update(wall_s=round(time.perf_counter() - t0, 3), kind="computed")
    return out


def drive(design, seconds: float = 3.0, slope_deg: float = 0.0, settle: float = 0.5, heading_deg: float = 0.0,
          decel: float | None = None) -> dict:
    """Drive uphill: every driven wheel at its rated speed (or full effort without one).

    Returns `distance_mm` (of the centre of mass) along forward, `speed_mm_s`, `rolled_mm` (wheel turns times the axle
    height), `slip` (1 - distance / rolled), `drift_mm` sideways, `turn_deg` (how far it turned), `tipped`,
    and `stop_mm` and `stop_s`: how far and how long it rolls on once its wheels are told to stop
    (at once, simulated; with `decel` mm/s^2 or `sim.decel`, v^2 / 2a when that is longer);
    `max_tilt_deg` and `tipped` include the stop at once, the harder case.
    """
    fwd, signs = drive_plan(design)
    if not signs:
        raise ValueError("no driven wheel: a wheel is joint=continuous(effort=N*m, velocity=deg/s) on an axis that is not vertical")
    t0 = time.perf_counter()
    sim = Sim(design, base="free", slope_deg=slope_deg, uphill=uphill_dir(fwd, heading_deg))
    sim.run(settle, {})
    _, r0 = sim.base_pose()
    p0 = sim.com()  # the centre of mass: a pitch over an obstacle does not count as distance
    a0 = {p: sim.q(p) for p in signs}
    # the wheel's own reach from its axle; the axle's height when the wheel has no geometry
    radius = {p: kin.radius(design, p) or float(sim.data.xanchor[sim.jid[p]][2] * 1000) for p in signs}
    ctl = {}
    for p, s in signs.items():
        j = sim.k.joints[p]
        ctl[p] = s * (j.velocity if j.velocity else float(j.effort))
    max_tilt = [0.0]

    def watch(i):
        if i % 10 == 0:
            max_tilt[0] = max(max_tilt[0], _tilt(r0, sim.data.xmat[sim.base].reshape(3, 3)))

    res = sim.run(seconds, ctl, watch)
    _, r1 = sim.base_pose()
    p1 = sim.com()
    dist = float((p1 - p0) @ fwd)
    # then the wheels are told to stop at once (a speed-held wheel brakes with its effort, a
    # torque-driven one coasts): how far it rolls on before it stands, and its tilt meanwhile
    v0 = float(np.linalg.norm(sim.data.qvel[:3])) * 1000
    stop_t = 0.0
    while stop_t < 3.0 and float(np.linalg.norm(sim.data.qvel[:3])) * 1000 > 5.0:
        sim.run(0.01, {}, watch)
        stop_t += 0.01
    stop = float((sim.com() - p1) @ fwd)
    if decel is None:
        decel = _setting(design, "sim.decel", None)
    if decel:  # firmware ramps the stop: v^2 / 2a, unless the wheels cannot brake that hard
        # ponytail: computed, not simulated; a ramped speed command rings against the stiff speed
        # loop and soft tyre contact here. Upgrade: the motor's own torque-speed line as the loop
        stop, stop_t = max(stop, v0 * v0 / (2 * float(decel))), max(stop_t, v0 / float(decel))
    side = np.cross([0.0, 0.0, 1.0], fwd)
    rolled = float(np.mean([abs(math.radians(sim.q(p) - a0[p])) * radius[p] for p in signs]))
    heading = math.degrees(math.atan2(float(np.cross(r0[:, 0], r1[:, 0])[2]), float(r0[:, 0] @ r1[:, 0])))
    tip = float(_setting(design, "sim.tip_deg", TIP_DEG))
    return {"seconds": seconds, "slope_deg": slope_deg, "heading_deg": heading_deg,
            "forward": [round(float(x), 3) for x in fwd],
            "distance_mm": round(dist, 1), "speed_mm_s": round(dist / seconds, 1),
            "rolled_mm": round(rolled, 1), "slip": round(1 - dist / rolled, 3) if rolled > 1e-6 else None,
            "drift_mm": round(float((p1 - p0) @ side), 1), "turn_deg": round(heading, 2),
            "stop_mm": round(stop, 1), "stop_s": round(stop_t, 2),
            "tipped": bool(max_tilt[0] > tip), "max_tilt_deg": round(max_tilt[0], 2), "unstable": sim.unstable,
            "wheels": {p: {"sign": int(s), "radius_mm": round(radius[p], 1), "peak": round(res["peak"].get(p, 0.0), 4),
                           "effort": sim.k.joints[p].effort} for p, s in signs.items()},
            "wall_s": round(time.perf_counter() - t0, 3), "kind": "computed"}


def drop(design, height_mm: float = 500.0, seconds: float = 1.0, tilt_deg: float = 0.0, axis=(1.0, 0.0, 0.0)) -> dict:
    """Drop from `height_mm` (lowest point above the floor) at the built pose turned by `tilt_deg`
    about `axis` (an edge or corner drop), joints holding. `tilt_deg` and `tipped` in the result
    are measured from the built orientation.

    Returns `impact_speed_mm_s`, `peak_force_n` (sum of contact normal forces), `peak_g` (base
    deceleration in g), `bounce_mm`, `tilt_deg` at rest, `tipped`, `settled`. The impact speed and
    the resting pose are computed; the shock (`peak_force_n`, `peak_g`, `bounce_mm`) is an estimate
    (`shock_kind`): it follows the simulator's contact softness, not the materials.
    """
    # ponytail: contact softness is the default 20 ms time constant, so steel and plastic land alike;
    # upgrade: a contact time from the materials or a stated pad (solref per geom) and a finer step
    t0 = time.perf_counter()
    sim = Sim(design, base="free", lift_mm=height_mm)
    m, d = sim.model, sim.data
    _, r0 = sim.base_pose()  # upright: the tilt at rest is measured from the built orientation
    if tilt_deg:
        sim.orient(tilt_deg, axis, height_mm)
    dt = m.opt.timestep
    st = {"impact": None, "peak_f": 0.0, "peak_a": 0.0, "low": None, "bounce": 0.0}
    prev = [d.qvel[:3].copy()]

    def watch(i):
        v = d.qvel[:3]
        if st["impact"] is None and any(0 in (c.geom1, c.geom2) for c in d.contact[: d.ncon]):  # geom 0: floor
            st["impact"] = float(np.linalg.norm(prev[0]) * 1000)
        if st["impact"] is not None:
            st["peak_f"] = max(st["peak_f"], sim.contact_force())
            st["peak_a"] = max(st["peak_a"], float(np.linalg.norm(v - prev[0]) / dt / G))
            z = float(d.subtree_com[sim.base][2] * 1000)
            st["low"] = z if st["low"] is None else min(st["low"], z)
            st["bounce"] = max(st["bounce"], z - st["low"])
        prev[0] = v.copy()

    fall = math.sqrt(2 * max(height_mm, 0.0) / 1000 / G)
    sim.run(seconds + fall, {}, watch)
    _, r1 = sim.base_pose()
    lin, jv = sim.speeds()
    tilt = _tilt(r0, r1)
    mass = float(sum(v["mass_g"] for v in sim.info["masses"].values()))
    return {"height_mm": height_mm, "tilt_deg_start": tilt_deg or None, "mass_g": round(mass, 1),
            "impact_speed_mm_s": round(st["impact"] or 0.0, 1),
            "expected_speed_mm_s": round(math.sqrt(2 * G * height_mm / 1000) * 1000, 1),
            "peak_force_n": round(st["peak_f"], 1), "peak_g": round(st["peak_a"], 1),
            "bounce_mm": round(st["bounce"], 1), "shock_kind": "estimate", "tilt_deg": round(tilt, 2),
            "tipped": bool(tilt > float(_setting(design, "sim.tip_deg", TIP_DEG))),
            "settled": bool(lin < 5.0 and jv < 1.0), "unstable": sim.unstable,
            "wall_s": round(time.perf_counter() - t0, 3), "kind": "computed"}


SPEED_DEFAULT = {"deg": 90.0, "mm": 100.0}  # estimate: rated speed for a joint that states none


def _min_jerk(a: float, b: float, T: float, t: float) -> tuple[float, float, float]:
    if T <= 0 or t >= T:
        return b, 0.0, 0.0
    s = t / T
    return (a + (b - a) * (10 * s**3 - 15 * s**4 + 6 * s**5),
            (b - a) * (30 * s**2 - 60 * s**3 + 30 * s**4) / T,
            (b - a) * (60 * s - 180 * s**2 + 120 * s**3) / T**2)


def wheel_torque(design, slope_deg: float = 0.0, seconds: float = 2.0) -> dict:
    """Torque each driven wheel delivers to reach its rated speed uphill in 0.5 s and hold it, from
    a drive rollout whose motors have no force limit: `peak` (20 ms average) and `cruise` (median
    once at speed). Polygonal wheel meshes make the peak ripple above the cruise."""
    fwd, signs = drive_plan(design)
    sim = Sim(design, base="free", slope_deg=slope_deg, uphill=fwd, reserve=1000.0)
    sim.run(0.3, {})
    top = {p: s * (sim.k.joints[p].velocity or SPEED_DEFAULT["deg"]) for p, s in signs.items()}
    if any(sim.info["actuators"].get(p) == "motor" for p in signs):
        raise ValueError("a wheel with no rated velocity runs at full effort: give it a velocity to size it")
    ramp = 0.5  # s to rated speed, as a motor driver ramps; a step would ask for a spike
    t_start = sim.data.time
    ids = [sim.aid[p] for p in signs]
    trace = []
    sim.run(seconds, lambda t: {p: v * min(1.0, (t - t_start) / ramp) for p, v in top.items()},
            lambda i: trace.append(sim.data.actuator_force[ids].copy()))
    # ponytail: a 20 ms moving average drops contact chatter the motor's own inertia would filter;
    # model the motor and gearbox inertia instead when a motor is chosen
    n = max(1, int(round(0.02 / sim.model.opt.timestep)))
    f = np.abs(np.array(trace))
    avg = np.array([np.convolve(f[:, i], np.ones(n) / n, mode="valid") for i in range(len(ids))])
    cruise = f[int(ramp / sim.model.opt.timestep):]  # after the ramp: holding speed on the slope
    return {p: {"peak": float(avg[i].max()), "cruise": float(np.median(cruise[:, i]))} for i, p in enumerate(signs)}


def _hold(design, paths: list, seconds: float = 1.0) -> dict:
    """Force each joint spends holding its built pose, the base held, the loads it carries included (a towed reference's weight on a hook): the mean of the last 0.2 s."""
    sim = Sim(design, base="fixed", reserve=1000.0)  # bolted down as the sizing run is: no tipping
    ids = {p: sim.aid[p] for p in paths if p in sim.aid}
    trace = []
    sim.run(seconds, {}, lambda i: trace.append([abs(float(sim.data.actuator_force[a])) for a in ids.values()]))
    tail = np.array(trace[-max(1, int(0.2 / sim.model.opt.timestep)):])
    return {p: float(tail[:, i].mean()) for i, p in enumerate(ids)} if len(tail) and ids else {}


def size_motors(design, factor: float = 1.5, dt: float = 0.002, slope_deg: float | None = None) -> dict:
    """Torque each joint needs to move through its whole range at its rated speed, under gravity.

    Every limited joint runs built pose -> lo -> hi -> built pose on minimum-jerk profiles whose
    peak speed is the joint's velocity, all at once, base fixed. Inverse dynamics (no contacts)
    gives the joint torque at each instant; `hold` is the force to hold the built pose standing on
    the floor with the loads it carries (contacts and hitches, which inverse dynamics leaves out),
    and `needed` is the larger of the two times `factor`. Driven wheels are sized by `wheel_torque` on
    `slope_deg` (default the project's `sim.slope_deg`, else 0). `range_s` is how long the
    slowest joint takes over its range. Per joint: `peak`, `rms` (arm joints), `effort`, `needed`
    (peak times `factor`) and `ok` (effort covers needed).
    """
    t0 = time.perf_counter()
    sim = Sim(design, base="fixed")
    mj, m, d = sim.mj, sim.model, sim.data
    m.opt.disableflags |= int(mj.mjtDisableBit.mjDSBL_CONSTRAINT)
    plans = {}
    for p, j in sim.k.joints.items():
        if j.kind == "continuous" or j.lo is None or j.hi is None or j.leader:  # a follower has no motor
            continue
        v = float(j.velocity or SPEED_DEFAULT[j.unit])
        legs, at = [], j.value
        for b in (j.lo, j.hi, j.value):
            T = 1.875 * abs(b - at) / v
            legs.append((at, b, T))
            at = b
        plans[p] = legs
    if slope_deg is None:
        slope_deg = float(_setting(design, "sim.slope_deg", 0.0))
    wheels = wheel_torque(design, slope_deg) if drive_plan(design)[1] else {}
    if not plans and not wheels:
        raise ValueError("no joint with limits and no driven wheel to size")
    total = max((sum(T for _, _, T in legs) for legs in plans.values()), default=0.0)
    adr = {p: (m.jnt_qposadr[sim.jid[p]], m.jnt_dofadr[sim.jid[p]]) for p in plans}
    peak = {p: 0.0 for p in plans}
    sq = {p: 0.0 for p in plans}
    n = int(math.ceil(total / dt)) + 1 if plans else 0
    for i in range(n):
        t = i * dt
        for p, legs in plans.items():
            tt, q, qd, qdd = t, legs[-1][1], 0.0, 0.0
            for a, b, T in legs:
                if tt < T:
                    q, qd, qdd = _min_jerk(a, b, T, tt)
                    break
                tt -= T
            qa, da = adr[p]
            d.qpos[qa], d.qvel[da], d.qacc[da] = sim._si(p, q), sim._si(p, qd), sim._si(p, qdd)
        mj.mj_inverse(m, d)
        for p in plans:
            f = float(d.qfrc_inverse[adr[p][1]])
            peak[p] = max(peak[p], abs(f))
            sq[p] += f * f
    hold = _hold(design, list(plans)) if plans else {}
    rows = {}
    for p in plans:
        j = sim.k.joints[p]
        need = max(peak[p], hold.get(p, 0.0)) * factor
        rows[p] = {"peak": round(peak[p], 4), "rms": round(math.sqrt(sq[p] / n), 4), "hold": round(hold.get(p, 0.0), 4),
                   "effort": j.effort, "needed": round(need, 4), "unit": "N" if j.kind == "slider" else "N*m",
                   "ok": bool(j.effort is not None and j.effort >= need)}
    for p, w in wheels.items():
        j = sim.k.joints[p]
        pk = w["peak"]
        rows[p] = {"peak": round(pk, 4), "cruise": round(w["cruise"], 4), "effort": j.effort,
                   "needed": round(pk * factor, 4), "unit": "N*m", "slope_deg": slope_deg,
                   "ok": bool(j.effort is not None and j.effort >= pk * factor)}
    return {"range_s": round(total, 3), "factor": factor, "joints": rows,
            "wall_s": round(time.perf_counter() - t0, 3), "kind": "computed"}


def edge(design, seconds: float = 1.5) -> list:
    """A machine that drives, with a range sensor looking down (`beam` port, +Z down past
    horizontal), must see an edge farther ahead of its wheels than it needs to stop: the distance
    it rolls once told to stop (`drive`'s `stop_mm`) plus its speed times the sensor's reading
    time. One `warn` Finding `sim.edge` per sensor that sees too late, `info` when it is enough."""
    from ..model import Finding
    fwd, signs = drive_plan(design)
    if not signs:
        return []
    k = kin.structure(design)
    sensors = []
    for n in design.leaves():
        if "beam" in (n.ports or {}):
            b = kin.mat(n.world) @ kin.mat(n.ports["beam"])
            if b[2, 2] < -0.5:  # looks down, within 60 deg of straight down
                sensors.append((n, b))
    if not sensors:
        return []
    floor, front = _support(design, k, fwd)  # what stands on the floor: the support's front edge along forward
    r = drive(design, seconds=seconds)
    speed = max(r["speed_mm_s"], 0.0)
    out = []
    for n, b in sensors:
        o, d = b[:3, 3], b[:3, 2]
        hit = o + d * (floor - o[2]) / d[2]  # where the beam meets the floor
        lead = float(hit[:2] @ fwd[:2]) - front
        lat = float((n.meta or {}).get("latency_s", LATENCY_S))
        need = max(r["stop_mm"], 0.0) + speed * lat
        msg = (f"looks down {lead:.0f} mm ahead of the wheels; at {speed:.0f} mm/s it needs {need:.0f} mm "
               f"({r['stop_mm']:.0f} mm to stop, {lat * 1000:.0f} ms to read)")
        if lead < need:
            out.append(Finding("warn", "sim.edge", n.path, msg, value=round(lead, 1), limit=round(need, 1), unit="mm",
                               hint="move the sensor forward on an arm, or drive slower"))
        else:
            out.append(Finding("info", "sim.edge", n.path, msg, value=round(lead, 1), limit=round(need, 1), unit="mm"))
    return out
