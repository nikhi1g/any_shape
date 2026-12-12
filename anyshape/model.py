"""The evaluated design: what every module reads.

`anyshape.core.build(project)` returns a `Design`. A Design is a tree of `Node`s addressed by
path ("" is the root, "arm/forearm/servo" a leaf). Plain data plus two lazy lookups, `shape`
and `mesh`, served by a provider that owns the bounded caches.

Units: millimetres, grams, degrees, newtons, megapascals, US dollars.
Frames: 4x4 matrices as 16 floats, row-major, mapping child coordinates to parent coordinates.
"""
from __future__ import annotations

import difflib
import json
from dataclasses import asdict, dataclass, field
from typing import Any, Iterator

IDENTITY = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
SEVERITIES = ("error", "warn", "info")
FACT_KINDS = ("computed", "measured", "datasheet", "estimate")


def quote(v: Any) -> str:
    """One value for a key=value line: bare when simple, JSON-quoted when it has spaces."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        if v == 0:  # -0.0 too
            return "0"
        s = f"{v:.6g}"
        return f"{v:.0f}" if "e+" in s and abs(v) < 1e15 else s  # 1632746, not 1.63275e+06
    if isinstance(v, (list, tuple)):
        return ",".join(quote(x) for x in v)
    if isinstance(v, dict):
        return json.dumps(v, separators=(",", ":"))
    s = str(v)
    return json.dumps(s) if (not s or any(c in s for c in ' "=\n\t')) else s


def line(head: str, /, **kv: Any) -> str:
    """`head k=v k=v`: the one-line record format of every command. None values are dropped."""
    return " ".join([head] + [f"{k}={quote(v)}" for k, v in kv.items() if v is not None])


@dataclass
class Finding:
    """One result of a check: something wrong, something to know, or a requirement that passed."""

    severity: str  # error | warn | info
    code: str  # dotted, owned by the module that raises it: clash.overlap, print.overhang, budget.over
    path: str = ""  # node path; "" is the whole design
    msg: str = ""
    value: float | None = None
    limit: float | None = None
    unit: str = ""
    kind: str = "computed"  # computed | measured | datasheet | estimate
    hint: str = ""  # what to change, in one clause
    data: dict = field(default_factory=dict)  # what the window needs to show it, e.g. {"faces": [...]}

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v is not None and v != "" and v != {}}

    def line(self) -> str:
        d = self.to_dict()
        return line(d.pop("severity"), **d)


@dataclass
class Node:
    """One component in the design tree."""

    path: str
    name: str
    kind: str  # assembly | made | bought | reference | hole (a hand shape that cuts once grouped; not matter)
    definition: str = ""  # "design:base", "lib:ball_bearing", "catalog:608ZZ"
    doc: str = ""
    params: dict = field(default_factory=dict)  # resolved values, overrides applied
    param_spec: list = field(default_factory=list)  # [Param.to_dict()], for editors
    overridden: list = field(default_factory=list)  # names of params set by the project file
    local: list = field(default_factory=lambda: list(IDENTITY))  # this -> parent, at the current pose
    world: list = field(default_factory=lambda: list(IDENTITY))  # this -> design root
    ports: dict = field(default_factory=dict)  # name -> frame in this node's own coordinates
    joint: dict | None = None  # Joint.to_dict() plus "frame": the attachment frame in the parent
    material: str | None = None
    process: str | None = None
    key: str | None = None  # catalog or library key for bought and reference nodes
    shape_key: str | None = None  # geometry cache key; None for assemblies
    qty: int = 1
    meta: dict = field(default_factory=dict)  # color, finish, tolerance, pn, inline offer, ...
    props: dict = field(default_factory=dict)  # computed: see docs/design.md "Node.props"
    children: list = field(default_factory=list)
    locked: bool = False  # `anyshape lock` on it or on what holds it: hand edits refuse

    @property
    def is_leaf(self) -> bool:
        return self.kind != "assembly"

    def walk(self) -> Iterator["Node"]:
        yield self
        for c in self.children:
            yield from c.walk()

    def to_dict(self, depth: int | None = None) -> dict:
        """JSON form. `depth` limits how many levels of children are included."""
        d = {k: getattr(self, k) for k in (
            "path", "name", "kind", "definition", "doc", "params", "param_spec", "overridden", "local",
            "world", "ports", "joint", "material", "process", "key", "shape_key", "qty", "meta", "props")}
        d["children"] = ([] if depth == 0 else
                         [c.to_dict(None if depth is None else depth - 1) for c in self.children])
        d["n_children"] = len(self.children)
        if self.kind == "hole":
            d["hole"] = True
        if self.locked:
            d["locked"] = True
        return d


class StaticProvider:
    """Shapes held in a dict. For tests and small scripts; the evaluator has its own provider."""

    def __init__(self, shapes: dict | None = None):
        self.shapes = dict(shapes or {})
        self._meshes: dict = {}

    def shape(self, key: str) -> Any:
        return self.shapes[key]

    def mesh(self, key: str) -> Any:
        if key not in self._meshes:
            from .core.mesh import tessellate
            self._meshes[key] = tessellate(self.shapes[key])
        return self._meshes[key]


class Design:
    """An evaluated design: the node tree, its findings so far, and lazy geometry."""

    def __init__(self, project: Any, root: Node, provider: Any = None, findings: list | None = None,
                 requirements: list | None = None, rev: str = ""):
        self.project = project  # anyshape.project.Project, or None in tests
        self.root = root
        self.provider = provider or StaticProvider()
        self.findings: list[Finding] = list(findings or [])  # raised while evaluating
        self.requirements = list(requirements or [])  # api.Requirement objects of the design
        self.rev = rev  # changes whenever anything a reader could see changes
        self.stats: dict = {}  # how the build went: nodes, built [{path, key, definition, ms}], hits, ms
        self.definitions: dict = {}  # path -> api.Definition the node was built from (set validates with it)
        self.library: dict = {}  # "module:function" -> api.Definition: every definition of the project
        self._index = {n.path: n for n in root.walk()}

    def node(self, path: str) -> Node:
        path = path.strip("/")
        try:
            return self._index[path]
        except KeyError:
            last = path.rsplit("/", 1)[-1]  # a name or a definition (`motor_plate`) finds its paths
            named = [p for p, n in self._index.items()
                     if p and (n.name == last or str(n.definition or "").rpartition(":")[2] == last)][:4]
            near = list(dict.fromkeys(named + difflib.get_close_matches(path, list(self._index), n=3)))[:4]
            raise KeyError(f"no node at {path!r}" + (f"; did you mean {', '.join(near)}?" if near else "")) from None

    def walk(self, start: str = "") -> Iterator[Node]:
        """Depth first, parents before children."""
        return self.node(start).walk()

    def leaves(self, kinds: tuple | None = None, start: str = "") -> list[Node]:
        """Every node that has geometry, optionally only some kinds ("made", "bought", "reference").
        A hole is listed only when `kinds` names it."""
        return [n for n in self.walk(start) if n.is_leaf and (n.kind != "hole" if kinds is None else n.kind in kinds)]

    def shape(self, node: Node | str) -> Any:
        """The build123d shape of a leaf, in the node's own frame."""
        n = self.node(node) if isinstance(node, str) else node
        if n.shape_key is None:
            raise ValueError(f"{n.path or '(root)'} is an assembly and has no shape of its own")
        return self.provider.shape(n.shape_key)

    def world_shape(self, node: Node | str) -> Any:
        """The shape of a leaf, placed where it sits in the design."""
        from .core.frames import to_location
        n = self.node(node) if isinstance(node, str) else node
        return self.shape(n).moved(to_location(n.world))

    def mesh(self, node: Node | str) -> Any:
        """The tessellation (`anyshape.core.mesh.Mesh`) of a leaf, in the node's own frame."""
        n = self.node(node) if isinstance(node, str) else node
        if n.shape_key is None:
            raise ValueError(f"{n.path or '(root)'} is an assembly and has no mesh of its own")
        return self.provider.mesh(n.shape_key)

    @classmethod
    def of(cls, parts: dict, name: str = "design", project: Any = None) -> "Design":
        """A flat design from `{name: shape}` or `{name: (shape, {node fields})}`. For tests.

        Mass properties are filled by `anyshape.core.measure.fill(design)` when it is available.
        """
        root = Node("", name, "assembly")
        shapes = {}
        for pname, value in parts.items():
            shape, extra = value if isinstance(value, tuple) else (value, {})
            fields = {"kind": "made", "shape_key": pname, **extra}
            root.children.append(Node(pname, pname, **fields))
            shapes[fields["shape_key"]] = shape
        design = cls(project, root, StaticProvider(shapes), rev="static")
        try:
            from .core.measure import fill
            fill(design)
        except ImportError:
            pass
        return design


@dataclass
class Offer:
    """One way to buy an item, as read from a supplier."""

    supplier: str
    price: float  # USD for `pack` units
    pack: int = 1
    pn: str = ""
    url: str = ""
    date: str = ""  # ISO date the price was read
    kind: str = "estimate"  # datasheet (read from the listing at `url` on `date`) | estimate
    ships_days: int | None = None
    note: str = ""

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in (None, "")}
