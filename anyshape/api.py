"""Authoring API: how a design is written.

Pure Python. Importing this never loads the geometry kernel, so the command client and the
data-only modules stay fast. Geometry appears only inside part functions.

    from anyshape import Assembly, P, assembly, buy, part, ref, revolute

    @part(material="PETG", process="fdm")
    def base(diameter=P(160, 100, 300, "mm"), thickness=12.0):
        "Weighted disc with a socket."
        from build123d import Cylinder, Pos
        return Cylinder(diameter / 2, thickness), {"socket": Pos(0, 0, thickness / 2)}

    @assembly
    def holder(height=320.0):
        a = Assembly()
        b = a.add("base", base())
        a.add("post", post(height=height), at=b["socket"], port="foot")
        a.add("roll", ref("paper_towel_roll"), at=b["socket"])
        return a

Calling a definition (`base(diameter=180)`) builds nothing: it returns a Spec. The evaluator
(`anyshape.core`) turns the root Spec into a tree of nodes, applies the overrides stored in the
project file at every path, and builds each distinct part once.
"""
from __future__ import annotations

import inspect
import math
import re
from dataclasses import dataclass, field
from typing import Any, Callable

KINDS = ("assembly", "made", "bought", "reference")
JOINT_KINDS = ("fixed", "revolute", "continuous", "slider", "cylindrical", "planar", "ball")
# Joints with several values, and the unit of each in order: their value, lo and hi are tuples.
MULTI = {"cylindrical": ("deg", "mm"), "planar": ("mm", "mm", "deg"), "ball": ("deg", "deg", "deg")}
# Metadata keywords some module reads (`Assembly.add(..., fit="press")`, `@part(color=...)`). Any
# other keyword is kept as free-form metadata; one within a typo of a name here is a warning.
META_KEYS = frozenset((
    "actuator", "board", "bond", "capacity_mah", "close", "color", "contact", "driven", "drives", "finish",
    "fit", "footprint", "friction", "holes", "mass_g", "mass_kind", "mass_src", "material", "note", "pins",
    "pn", "price_kind", "process", "ref", "regulator", "role", "roughness", "section", "shells", "tags",
    "tolerance", "towed", "k_factor", "keepout", "soft",
))
_NAME = re.compile(r"^[A-Za-z0-9_\-]+$")

__all__ = [
    "Assembly", "Definition", "Instance", "Joint", "P", "Param", "ParamError", "PortRef",
    "Requirement", "Spec", "assembly", "ball", "buy", "continuous", "controller", "cylindrical", "fixed",
    "part", "planar", "ref", "reference", "requirement", "revolute", "slider",
]


class ParamError(ValueError):
    """A parameter name, type or range is wrong. `param` names the offender."""

    def __init__(self, param: str, msg: str):
        super().__init__(f"{param}: {msg}")
        self.param = param


@dataclass(frozen=True)
class P:
    """A parameter default with its allowed range: `width=P(40, 20, 80, "mm")`."""

    default: Any
    lo: float | None = None
    hi: float | None = None
    unit: str = ""
    doc: str = ""
    choices: tuple | None = None


@dataclass(frozen=True)
class Param:
    """One parameter of a definition, as read from its function signature."""

    name: str
    type: str  # float | int | bool | str
    default: Any
    lo: float | None = None
    hi: float | None = None
    unit: str = ""
    doc: str = ""
    choices: tuple | None = None

    def to_dict(self) -> dict:
        d = {"name": self.name, "type": self.type, "default": self.default}
        for k in ("lo", "hi", "unit", "doc", "choices"):
            v = getattr(self, k)
            if v not in (None, ""):
                d[k] = list(v) if k == "choices" else v
        return d

    def coerce(self, value: Any) -> Any:
        """Return `value` as this parameter's type, or raise ParamError."""
        try:
            if self.type == "bool":
                if isinstance(value, str):
                    if value.lower() in ("1", "true", "yes", "on"):
                        value = True
                    elif value.lower() in ("0", "false", "no", "off"):
                        value = False
                    else:
                        raise ValueError(value)
                value = bool(value)
            elif self.type == "int":
                f = float(value)
                if f != int(f):
                    raise ValueError(value)
                value = int(f)
            elif self.type == "float":
                value = float(value)
            else:
                value = str(value)
        except (TypeError, ValueError, OverflowError):
            raise ParamError(self.name, f"expected {self.type}, got {value!r}") from None
        if self.type == "float" and not math.isfinite(value):  # NaN passes every range test
            raise ParamError(self.name, f"{value} is not a finite number")
        if self.type in ("int", "float"):
            u = f" {self.unit}" if self.unit else ""
            if self.lo is not None and value < self.lo:
                raise ParamError(self.name, f"{value:g}{u} is below the minimum, {self.lo:g}{u}")
            if self.hi is not None and value > self.hi:
                raise ParamError(self.name, f"{value:g}{u} is above the maximum, {self.hi:g}{u}")
        if self.choices and value not in self.choices:
            raise ParamError(self.name, f"{value!r} is not one of {list(self.choices)}")
        return value


def _type_of(v: Any) -> str:
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int):
        return "int"
    if isinstance(v, float):
        return "float"
    return "str"


def _params(fn: Callable) -> tuple[Param, ...]:
    out = []
    for name, p in inspect.signature(fn).parameters.items():
        if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
            raise TypeError(f"{fn.__name__}: *args and **kwargs cannot be design parameters")
        d = p.default
        if d is p.empty:
            raise TypeError(f"{fn.__name__}: parameter {name!r} needs a default value")
        if isinstance(d, P):
            out.append(Param(name, _type_of(d.default), d.default, d.lo, d.hi, d.unit, d.doc, d.choices))
        else:
            out.append(Param(name, _type_of(d), d))
    return tuple(out)


class Definition:
    """A part, assembly or reference object defined by a function with defaulted parameters."""

    def __init__(self, fn: Callable, kind: str, *, material: str | None = None,
                 process: str | None = None, **meta: Any):
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        self.fn = fn
        self.kind = kind
        self.name = fn.__name__
        self.module = fn.__module__
        self.doc = inspect.getdoc(fn) or ""
        self.material = material
        self.process = process
        self.meta = meta  # free-form: color, finish, tolerance, pn, mass_g, ...
        self.params = _params(fn)

    @property
    def ref(self) -> str:
        """`module:function`, the name used by `swap` and shown in the tree."""
        return f"{self.module}:{self.name}"

    def param(self, name: str) -> Param:
        for p in self.params:
            if p.name == name:
                return p
        raise ParamError(name, f"{self.ref} has no such parameter; it has {[p.name for p in self.params]}")

    def resolve(self, given: dict) -> dict:
        """Defaults merged with `given`, every value coerced and range-checked."""
        for k in given:
            self.param(k)
        return {p.name: p.coerce(given.get(p.name, p.default)) for p in self.params}

    def __call__(self, *args: Any, **kwargs: Any) -> "Spec":
        bound = inspect.signature(self.fn).bind_partial(*args, **kwargs)
        return Spec(self.kind, self, dict(bound.arguments))

    def __repr__(self) -> str:
        return f"<{self.kind} {self.ref}>"


@dataclass
class Spec:
    """A definition bound to parameter values. Nothing is built until the evaluator asks."""

    kind: str
    definition: Definition | None = None
    params: dict = field(default_factory=dict)
    key: str | None = None  # catalog or library key, when there is no project definition
    inline: dict = field(default_factory=dict)  # buy(): stand-in envelope and offer given in code


def _decorator(kind: str):
    def deco(fn: Callable | None = None, *, material: str | None = None,
             process: str | None = None, **meta: Any):
        def wrap(f: Callable) -> Definition:
            return Definition(f, kind, material=material, process=process, **meta)
        return wrap(fn) if fn is not None else wrap
    return deco


_made = _decorator("made")


def part(fn: Callable | None = None, *, material: str | None = None, process: str | None = None,
         bought: bool = False, **meta: Any):
    """A part with its own geometry. The function returns `shape` or `(shape, ports)`.

    `shape` is a build123d shape (a BuildPart builder is accepted too). `ports` maps a name to a
    build123d Location in the part's own frame: the places other things attach.
    `material` and `process` are keys of the library (`anyshape lib materials|processes`).
    `bought=True` marks a purchased item that the design models itself.
    Extra keywords are kept as metadata: color, finish, tolerance, pn, mass_g, and solid=False for a
    hollow or assembled item whose mass_g is less than its solid would weigh.
    """
    deco = _decorator("bought" if bought else "made")
    return deco(fn, material=material, process=process, **meta)


assembly = _decorator("assembly")
assembly.__doc__ = "A group of children. The function returns an `Assembly`."
reference = _decorator("reference")
reference.__doc__ = ("A real-world object the design works with (a cart, a hand, a kerb). It is "
                     "checked for fit and takes part in simulation, and is never made, bought or costed.")


def buy(key: str, *, size: tuple | None = None, dia: float | None = None, length: float | None = None,
        mass_g: float | None = None, price: float | None = None, supplier: str | None = None,
        pn: str | None = None, url: str | None = None, date: str | None = None, loose: bool = False,
        **params: Any) -> Spec:
    """A purchased item. `key` names a catalog entry (`anyshape lib QUERY`) or any new item.

    For an item the catalog lacks, give a stand-in envelope: `size=(x, y, z)` for a box or
    `dia` and `length` for a cylinder, with `mass_g`. `price`, `supplier`, `pn`, `url` and `date`
    record an offer in code; `anyshape source add` records offers in the project file instead.
    `loose=True` is an item with no place in the model (bolts, wire, a charger): listed, never placed.
    """
    inline = {k: v for k, v in dict(size=size, dia=dia, length=length, mass_g=mass_g, price=price,
                                    supplier=supplier, pn=pn, url=url, date=date).items() if v is not None}
    if loose:
        inline["loose"] = True
    return Spec("bought", None, dict(params), key, inline)


def ref(key: str, *, size: tuple | None = None, dia: float | None = None, length: float | None = None,
        mass_g: float | None = None, **params: Any) -> Spec:
    """A real-world object from the library, such as `ref("paper_towel_roll")`.

    For an object the library lacks, give the same stand-in envelope as `buy()`: `size=(x, y, z)`
    for a box or `dia` and `length` for a cylinder, with `mass_g`. A reference is never costed.
    """
    inline = {k: v for k, v in dict(size=size, dia=dia, length=length, mass_g=mass_g).items() if v is not None}
    return Spec("reference", None, dict(params), key, inline)


@dataclass(frozen=True)
class Joint:
    """How a child moves relative to where it is attached.

    Motion is about (revolute, continuous) or along (slider) the Z axis of the attachment frame.
    `value` is the pose: degrees or millimetres. `effort` (N*m or N) and `velocity` (deg/s or
    mm/s) describe the actuator; None means the joint is passive.

    The kinds in `MULTI` have several values, so `value`, `lo` and `hi` are tuples (None: no
    limit): cylindrical turns about and slides along Z (deg, mm); planar slides in XY and turns
    about Z (mm, mm, deg); ball turns (rx, ry, rz) degrees as R = Rx * Ry * Rz.
    """

    kind: str = "fixed"
    lo: Any = None
    hi: Any = None
    value: Any = 0.0
    effort: float | None = None
    velocity: float | None = None

    def to_dict(self) -> dict:
        return {k: list(v) if isinstance(v, tuple) else v for k, v in self.__dict__.items() if v is not None}


def fixed() -> Joint:
    return Joint("fixed")


def revolute(lo: float = -180.0, hi: float = 180.0, value: float = 0.0, *,
             effort: float | None = None, velocity: float | None = None) -> Joint:
    return Joint("revolute", lo, hi, value, effort, velocity)


def continuous(value: float = 0.0, *, effort: float | None = None, velocity: float | None = None) -> Joint:
    return Joint("continuous", None, None, value, effort, velocity)


def slider(lo: float, hi: float, value: float = 0.0, *, effort: float | None = None,
           velocity: float | None = None) -> Joint:
    return Joint("slider", lo, hi, value, effort, velocity)


def _multi(kind: str, lo: Any, hi: Any, value: Any, effort: float | None, velocity: float | None) -> Joint:
    units = MULTI[kind]

    def seq(v: Any, what: str) -> tuple:
        t = tuple(v) if isinstance(v, (list, tuple)) else (v,) * len(units)  # one number: every value
        if len(t) != len(units):
            raise ValueError(f"{kind} {what} needs {len(units)} numbers ({', '.join(units)}), got {v!r}")
        return tuple(None if x is None else float(x) for x in t)
    return Joint(kind, seq(lo, "lo"), seq(hi, "hi"), seq(value, "value"), effort, velocity)


def cylindrical(lo: Any = None, hi: Any = None, value: Any = 0.0, *, effort: float | None = None,
                velocity: float | None = None) -> Joint:
    """Turns about and slides along Z: values (degrees, mm); `lo=(None, 0), hi=(None, 40)`."""
    return _multi("cylindrical", lo, hi, value, effort, velocity)


def planar(lo: Any = None, hi: Any = None, value: Any = 0.0, *, effort: float | None = None,
           velocity: float | None = None) -> Joint:
    """Slides in the XY plane and turns about Z: values (x mm, y mm, degrees)."""
    return _multi("planar", lo, hi, value, effort, velocity)


def ball(lo: Any = None, hi: Any = None, value: Any = 0.0, *, effort: float | None = None,
         velocity: float | None = None) -> Joint:
    """Turns about all three axes: values (rx, ry, rz) degrees, as R = Rx * Ry * Rz; `ball(-30, 30)`."""
    return _multi("ball", lo, hi, value, effort, velocity)


@dataclass
class PortRef:
    """A frame named by an instance and one of its ports. `ref * Pos(...)` offsets it."""

    instance: "Instance | None"  # None: the assembly's own frame
    port: str | None  # None: the instance's origin
    offset: Any = None  # a build123d Location applied after the port frame

    def __mul__(self, loc: Any) -> "PortRef":
        return PortRef(self.instance, self.port, loc if self.offset is None else self.offset * loc)


@dataclass
class Instance:
    """One child of an assembly."""

    name: str
    spec: Spec
    at: Any = None  # None, a build123d Location, an (x, y, z) tuple, or a PortRef
    port: str | None = None  # the child's own port that lands on `at`; None is its origin
    joint: Joint = field(default_factory=Joint)
    qty: int = 1
    meta: dict = field(default_factory=dict)

    def __getitem__(self, port: str) -> PortRef:
        return PortRef(self, port)

    @property
    def origin(self) -> PortRef:
        return PortRef(self, None)


class Assembly:
    """What an `@assembly` function returns: named children, where each attaches, how each moves."""

    def __init__(self) -> None:
        self.children: list[Instance] = []
        self.ports: dict[str, Any] = {}
        self.wires: list[dict] = []
        self.couplings: list[dict] = []

    def wire(self, a: str, b: str, *, signal: str = "", awg: int | None = None, **meta: Any) -> None:
        """Connect two electrical pins, each written `child.pin`: `a.wire("battery.out", "fc.vbat")`.

        Pins are declared by catalog entries (`anyshape lib NAME`). `anyshape.elec` checks the
        voltages and the power budget and draws the wiring diagram.
        """
        self.wires.append({"a": a, "b": b, "signal": signal, **({"awg": awg} if awg else {}), **meta})

    def couple(self, follower: str, leader: str, ratio: float = 1.0, offset: float = 0.0, **meta: Any) -> None:
        """Make one joint follow another, as gears, belts, lead screws and racks do:
        `follower = ratio * leader + offset`, in degrees or millimetres.

        Both name jointed children of this assembly: `a.couple("gear_b", "gear_a", ratio=-0.5)`.
        `anyshape pose` moves the leader; the follower moves with it.
        """
        self.couplings.append({"follower": follower, "leader": leader, "ratio": float(ratio),
                               "offset": float(offset), **meta})

    def add(self, name: str, spec: Spec | Definition, at: Any = None, *, port: str | None = None,
            joint: Joint | None = None, qty: int = 1, **meta: Any) -> Instance:
        """Add a child. `at` is a frame in this assembly; the child's `port` is placed on it.

        `at` is a Location, an (x, y, z) tuple, or another child's port (`other["top"]`).
        `joint` makes the child movable about or along the Z axis of `at`.
        `qty` counts identical loose items (20 cable ties) without modeling each.
        Other keywords are the child's metadata (`META_KEYS` lists the ones modules read);
        `meta={...}` is the same as giving its keys one by one.
        """
        if isinstance(meta.get("meta"), dict):
            meta = {**meta.pop("meta"), **meta}
        if isinstance(spec, Definition):
            spec = spec()
        if not isinstance(spec, Spec):
            raise TypeError(f"add({name!r}): expected a part, assembly, buy() or ref(), got {type(spec).__name__}")
        if not _NAME.match(name):
            raise ValueError(f"add({name!r}): names use letters, digits, _ and - only")
        if any(c.name == name for c in self.children):
            raise ValueError(f"add({name!r}): this assembly already has a child with that name")
        if joint is not None and joint.kind not in JOINT_KINDS:
            raise ValueError(f"add({name!r}): joint kind must be one of {JOINT_KINDS}")
        inst = Instance(name, spec, at, port, joint or Joint(), int(qty), meta)
        self.children.append(inst)
        return inst

    def port(self, name: str, frame: Any) -> None:
        """Expose a frame of this assembly under a name, so a parent can attach to it."""
        self.ports[name] = frame


@dataclass
class Requirement:
    """A functional requirement the design states about itself, checked by `anyshape check`."""

    fn: Callable
    name: str
    doc: str


def controller(target):
    """Attach a step function to an assembly: `@controller(asm) def step(t, sense)`; `sim run` drives it."""
    from .sim.controller import controller as attach  # the simulator loads only for a design that asks
    return attach(target)


def requirement(fn: Callable | None = None, *, name: str | None = None):
    """Mark `fn(design)` as a requirement of this design.

    It returns True or None to pass, False or a message string to fail, a `(ok, message)` pair,
    or one or more `anyshape.model.Finding`. Use the helpers in `anyshape.sim` for the physics.
    """
    def wrap(f: Callable) -> Requirement:
        return Requirement(f, name or f.__name__, inspect.getdoc(f) or "")
    return wrap(fn) if fn is not None else wrap
