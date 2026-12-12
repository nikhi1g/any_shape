"""`build(project) -> Design`: run the design's code, apply the project's opinions, build each
distinct part once. docs/design.md section 3 is the specification.
"""
from __future__ import annotations

import ast
import contextlib
import difflib
import gc
import hashlib
import importlib
import importlib.abc
import importlib.machinery
import importlib.util
import json
import math
import os
import re
import signal
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any

from ..api import META_KEYS, MULTI, Assembly, Definition, Instance, Joint, ParamError, PortRef, Requirement, Spec
from ..model import Design, Finding, Node
from ..project import split_target
from . import frames as F


# -- loading the design's code ------------------------------------------------------------
class _Loader(importlib.abc.Loader):
    """Executes a project file from the text read once by `Sources`, never from a stale .pyc."""

    def __init__(self, sources: "Sources"):
        self.sources = sources

    def create_module(self, spec):  # default module creation
        return None

    def exec_module(self, module) -> None:
        path, text = self.sources.files[module.__name__]
        exec(compile(text, str(path), "exec", dont_inherit=True), module.__dict__)


class _Finder(importlib.abc.MetaPathFinder):
    def __init__(self, sources: "Sources"):
        self.sources = sources
        self.loader = _Loader(sources)

    def find_spec(self, name, path=None, target=None):
        hit = self.sources.files.get(name)
        if hit is None:
            return None
        pkg = hit[0].name == "__init__.py"
        spec = importlib.machinery.ModuleSpec(name, self.loader, origin=str(hit[0]), is_package=pkg)
        spec.has_location = True
        if pkg:
            spec.submodule_search_locations = [str(hit[0].parent)]
        return spec


_SHADOW: dict[str, bool] = {}  # top-level module name -> installed outside any project
# sys.modules and sys.meta_path are one per process, and every project names its modules the same
# way (`design`), so two builds may not hold them at once: one would import the other's code, and
# the later exit would put the first one's modules back for good. Re-entrant: a design may build.
# ponytail: builds of different projects take turns in the daemon. Trigger: a design that hangs
# without build.limit_s holds every other build. Upgrade: evaluate each build in its own process.
_IMPORTS = threading.RLock()


class Interrupts:
    """Tells a real Ctrl-C from design code that raises KeyboardInterrupt itself. Only a real one
    stops the build; the other is a `build.error` like any exception, so a daemon outlives it."""

    real = False

    def __init__(self) -> None:
        self._old: Any = None

    def __enter__(self) -> "Interrupts":
        Interrupts.real = False
        if threading.current_thread() is threading.main_thread():  # handlers live in the main thread
            try:
                self._old = signal.signal(signal.SIGINT, self._on)
            except (ValueError, OSError):
                self._old = None
        return self

    def _on(self, signum: int, frame: Any) -> None:
        Interrupts.real = True
        if callable(self._old) and self._old is not signal.default_int_handler:
            self._old(signum, frame)
        raise KeyboardInterrupt

    def __exit__(self, *exc: Any) -> None:
        if self._old is not None:
            signal.signal(signal.SIGINT, self._old)
            self._old = None


# What design code may raise and still be a finding. Any other BaseException (the daemon's own stop,
# GeneratorExit) passes through the build.
USER = (Exception, KeyboardInterrupt, SystemExit)


def stop_now(e: BaseException) -> bool:
    """Whether `e` must end the build rather than become a finding."""
    return isinstance(e, KeyboardInterrupt) and Interrupts.real


class Sources:
    """The project's Python files as modules named by stem (`design.py` is `design`).

    Inside `with sources:` the files import each other by stem; on exit every one of them is gone
    from `sys.modules` again (and any module they shadowed is back), so builds do not accumulate.
    """

    def __init__(self, project: Any):
        self.dir = Path(project.dir)
        self.files: dict[str, tuple[Path, str]] = {}
        self.modules: dict[str, Any] = {}
        self.errors: list[Finding] = []
        for p in project.sources():
            parts = p.relative_to(self.dir).with_suffix("").parts
            if parts[-1] == "__init__":
                parts = parts[:-1]
            name = ".".join(parts)
            if parts and all(s.isidentifier() for s in parts):
                try:
                    self.files[name] = (p, p.read_text(encoding="utf-8"))
                except (OSError, UnicodeDecodeError) as e:
                    self.errors.append(Finding("error", "build.error", "", f"{p.relative_to(self.dir)}: "
                                               f"cannot read it: {type(e).__name__}", hint="save it as UTF-8"))
        for top in sorted({n.split(".")[0] for n in self.files}):
            if self._shadows(top):
                self.errors.append(Finding(
                    "error", "build.shadow", "", f"{top}.py has the name of the Python module {top}",
                    hint=f"rename {top}.py; the design cannot import it under that name"))
                self.files = {n: v for n, v in self.files.items() if n.split(".")[0] != top}
        self._saved: dict = {}
        self._finder = _Finder(self)
        self._dwb = False

    def __enter__(self) -> "Sources":
        _IMPORTS.acquire()
        try:
            self._saved = {n: sys.modules.pop(n) for n in list(sys.modules) if self._ours(n)}
            sys.meta_path.insert(0, self._finder)
            self._dwb, sys.dont_write_bytecode = sys.dont_write_bytecode, True
            for name in sorted(self.files, key=lambda n: (n.count("."), n)):
                if name in self.modules:
                    continue
                try:
                    self.modules[name] = importlib.import_module(name)
                except USER as e:  # design code may raise anything, even SystemExit
                    if stop_now(e):
                        raise
                    self.errors.append(Finding("error", "build.error", "", where(e, self.dir)))
            for name in self.files:  # modules imported by others during the loop above
                if name not in self.modules and name in sys.modules:
                    self.modules[name] = sys.modules[name]
        except BaseException:
            self.__exit__()  # a real Ctrl-C while importing: leave sys.modules and the lock as found
            raise
        return self

    def __exit__(self, *exc) -> None:
        try:
            try:
                sys.meta_path.remove(self._finder)
            except ValueError:
                pass
            sys.dont_write_bytecode = self._dwb
            for n in [n for n in sys.modules if self._ours(n)]:
                del sys.modules[n]
            sys.modules.update(self._saved)
            self._saved = {}
        finally:
            _IMPORTS.release()

    def _shadows(self, top: str) -> bool:
        """Whether a project module named `top` would hide an installed or standard module."""
        if top in sys.builtin_module_names or top in sys.stdlib_module_names:
            return True
        hit = _SHADOW.get(top)
        if hit is None:  # search the installed paths only: the working directory may be a project
            here = {"", ".", os.getcwd()}
            try:
                spec = importlib.machinery.PathFinder.find_spec(top, [p for p in sys.path if p not in here])
            except (ImportError, ValueError):
                spec = None
            hit = _SHADOW[top] = bool(spec)
        return hit

    def _ours(self, name: str) -> bool:
        return name in self.files or name.split(".")[0] in self.files

    def lookup(self, ref: str) -> Any:
        """`module:attr` of the project or of the library (`anyshape.lib.parts:box`), or None."""
        mod, _, attr = ref.partition(":")
        m = self.modules.get(mod)
        if m is None and mod.startswith("anyshape."):
            try:
                m = importlib.import_module(mod)
            except ImportError:
                m = None
        return getattr(m, attr, None) if m is not None and attr else None

    def library(self) -> dict:
        """`module:name` -> Definition, for every definition a project module defines."""
        out = {}
        for mname in sorted(self.modules):
            for k, v in vars(self.modules[mname]).items():
                if isinstance(v, Definition) and v.module == mname:
                    out[f"{mname}:{k}"] = v
        return out

    def requirements(self) -> list[Requirement]:
        seen, out = set(), []
        for name in sorted(self.modules):
            for v in vars(self.modules[name]).values():
                if isinstance(v, Requirement) and id(v) not in seen:
                    seen.add(id(v))
                    out.append(v)
        return out


def where(e: BaseException, root: Path) -> str:
    """`file:line: Type: message`, at the innermost frame inside the project when there is one."""
    file, line = "", 0
    if isinstance(e, SyntaxError) and e.filename:
        file, line = e.filename, e.lineno or 0
    else:
        frames = traceback.extract_tb(e.__traceback__)
        mine = [f for f in frames if _inside(f.filename, root)]
        f = (mine or frames or [None])[-1]
        if f is not None:
            file, line = f.filename, f.lineno or 0
    if file and _inside(file, root):
        file = str(Path(file).resolve().relative_to(root))
    msg = str(e).splitlines()[0] if str(e) else ""
    head = f"{file}:{line}: " if file else ""
    return f"{head}{type(e).__name__}" + (f": {msg}" if msg else "")


def _inside(file: str, root: Path) -> bool:
    try:
        Path(file).resolve().relative_to(root)
        return True
    except (ValueError, OSError):
        return False


# -- shape keys ---------------------------------------------------------------------------
_KERNEL: str | None = None


def kernel_version() -> str:
    global _KERNEL
    if _KERNEL is None:
        from importlib.metadata import PackageNotFoundError, version
        out = []
        for dist in ("build123d", "cadquery-ocp-novtk", "cadquery-ocp"):
            try:
                out.append(f"{dist}={version(dist)}")
            except PackageNotFoundError:
                pass
        _KERNEL = ";".join(out)
    return _KERNEL


# Bumped when the evaluator changes what it makes of a part's result (an empty one is a failed leaf
# since 2), so shapes cached by an older evaluator are made again once.
KEY_VERSION = "2"

_ADDRESS = re.compile(r" at 0x[0-9a-fA-F]+")


def stable_repr(v: Any) -> str:
    """repr without memory addresses, which change every build (a captured helper function)."""
    return _ADDRESS.sub("", repr(v))


class Keys:
    """Shape keys from the AST: a definition's own code, the shared helper code of its module and of
    the project modules that module imports, the resolved params, the kernel version.

    Comments and formatting do not change a key; editing one part's function changes only its key.
    """

    def __init__(self, sources: Sources):
        self.sources = sources
        self._mods: dict[str, tuple[dict, str, set]] = {}  # name -> (defs, shared digest, imports)
        self._files: dict[str, str] = {}  # file path -> digest, for code outside the project
        self._code: dict[int, bytes] = {}  # id(definition) -> code digest, for this build

    def part(self, d: Definition, params: dict, extra: Any = None) -> str:
        h = hashlib.blake2b(self.code(d), digest_size=12)
        h.update(json.dumps(params, sort_keys=True, default=repr).encode())
        if extra is not None:
            h.update(json.dumps(extra, sort_keys=True, default=repr).encode())
        h.update((kernel_version() + KEY_VERSION).encode())
        return h.hexdigest()

    def direct(self, ops: list, files: list) -> str:
        """Key of a shape built by hand: its ops, the files they import, the interpreter's code."""
        h = hashlib.blake2b(b"direct", digest_size=12)
        h.update(json.dumps([ops, files], sort_keys=True, default=repr).encode())
        h.update(self._package_digest("direct").encode())
        h.update(kernel_version().encode())
        return h.hexdigest()

    def _package_digest(self, sub: str) -> str:
        d = self._files.get(sub)
        if d is None:
            h = hashlib.blake2b(digest_size=16)
            for f in sorted((Path(__file__).resolve().parent.parent / sub).glob("*.py")):
                h.update(f.read_bytes())
            d = self._files[sub] = h.hexdigest()
        return d

    def code(self, d: Definition) -> bytes:
        c = self._code.get(id(d))
        if c is None:
            c = self._code[id(d)] = self._code_of(d)
        return c

    def _code_of(self, d: Definition) -> bytes:
        h = hashlib.blake2b(digest_size=16)
        fn = d.fn
        h.update(f"{d.kind}|{d.module}|{fn.__qualname__}".encode())
        info = self._module(d.module) if d.module in self.sources.files else None
        own = info[0].get(fn.__name__) if info and "<locals>" not in fn.__qualname__ else None
        if own is not None:
            h.update(own.encode())
            for m in sorted(self._closure(d.module)):
                h.update(self._module(m)[1].encode())
        elif info is not None:  # defined in a loop or under another name: the whole module counts
            h.update(self.sources.files[d.module][1].encode())
            for m in sorted(self._closure(d.module)):
                h.update(self._module(m)[1].encode())
        else:
            h.update(self._file_digest(fn).encode())
        for cell in fn.__closure__ or ():
            try:
                h.update(stable_repr(cell.cell_contents).encode())
            except ValueError:  # an empty cell
                pass
        h.update(stable_repr(sorted(d.meta.items(), key=lambda kv: kv[0])).encode())
        return h.digest()

    def _module(self, name: str) -> tuple[dict, str, set]:
        got = self._mods.get(name)
        if got is not None:
            return got
        path, text = self.sources.files[name]
        defs: dict[str, str] = {}
        shared = hashlib.blake2b(digest_size=16)
        imports: set[str] = set()
        mod = self.sources.modules.get(name)
        ns = vars(mod) if mod is not None else {}
        try:
            tree = ast.parse(text, str(path))
        except SyntaxError:
            tree = ast.Module(body=[], type_ignores=[])
            shared.update(text.encode())
        for stmt in tree.body:
            dumped = ast.dump(stmt, include_attributes=False)
            if (isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and isinstance(ns.get(stmt.name), (Definition, Requirement))):
                defs[stmt.name] = dumped
                continue
            shared.update(dumped.encode())
            for node in ast.walk(stmt) if isinstance(stmt, (ast.Import, ast.ImportFrom)) else ():
                if isinstance(node, ast.Import):
                    imports.update(a.name for a in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                    imports.add(node.module)
        # imports inside function bodies count too: a part may import a helper module lazily
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                imports.add(node.module)
        got = self._mods[name] = (defs, shared.hexdigest(), {m for m in imports if m in self.sources.files})
        return got

    def _closure(self, name: str) -> set[str]:
        """`name` and every project module it imports, directly or not."""
        seen, todo = set(), [name]
        while todo:
            m = todo.pop()
            if m in seen or m not in self.sources.files:
                continue
            seen.add(m)
            todo.extend(self._module(m)[2])
        return seen

    def _file_digest(self, fn: Any) -> str:
        f = getattr(sys.modules.get(fn.__module__), "__file__", None)
        if not f:
            import inspect
            try:
                return hashlib.blake2b(inspect.getsource(fn).encode(), digest_size=16).hexdigest()
            except (OSError, TypeError):
                return fn.__module__
        d = self._files.get(f)
        if d is None:
            try:
                d = hashlib.blake2b(Path(f).read_bytes(), digest_size=16).hexdigest()
            except OSError:
                d = f
            self._files[f] = d
        return d


# -- frames -------------------------------------------------------------------------------------
def frame(v: Any) -> list:
    """A Location, Plane, Vector, (x, y, z) or 16 floats as a row-major 4x4 frame."""
    if v is None:
        return F.identity()
    if isinstance(v, (list, tuple)):
        return F.translate(*v) if len(v) == 3 else F.to_matrix(v)
    from build123d import Location
    return F.to_matrix(v if isinstance(v, Location) else Location(v))


def xyz(v: Any, what: str) -> tuple:
    """Three numbers, or ValueError naming `what`. None is (0, 0, 0)."""
    if v is None:
        return (0.0, 0.0, 0.0)
    if isinstance(v, str) or len(v) != 3:
        raise ValueError(f"{what} needs three numbers, got {v!r}")
    out = tuple(float(a) for a in v)
    if not all(math.isfinite(a) for a in out):
        raise ValueError(f"{what} needs finite numbers, got {v!r}")
    return out


def euler_xyz(rot: Any) -> list:
    """R = Rx * Ry * Rz, degrees: the three.js Euler order "XYZ" of docs/design.md section 9."""
    rx, ry, rz = xyz(rot, "rot")
    return F.mul(F.rot_x(rx), F.rot_y(ry), F.rot_z(rz))


def placement(pos: Any, rot: Any) -> list:
    """T(pos) * R(rot)."""
    return F.mul(F.translate(*xyz(pos, "pos")), euler_xyz(rot))


def _tint(node: Node) -> None:
    """The colour of what a node is made of, for the window when the design gives it none."""
    if node.material and not node.meta.get("color"):
        from ..lib import materials
        try:
            node.meta["tint"] = materials.get(node.material).get("color")
        except KeyError:  # a material of the design's own
            pass


# -- the evaluator ------------------------------------------------------------------------------
MAX_DEPTH = 64  # levels of assemblies
MAX_NODES = 200_000  # nodes in one design
class Evaluator:
    def __init__(self, project: Any, provider: Any, sources: Sources):
        self.project = project
        self.provider = provider
        self.sources = sources
        self.keys = Keys(sources)
        self.findings: list[Finding] = list(sources.errors)
        data = project.data
        self.sets: dict[str, dict] = {}
        for target, value in self._field(data, "set").items():
            path, param = split_target(str(target))
            self.sets.setdefault(path, {})[param] = value
        self.swaps: dict = self._field(data, "swap")
        self.poses: dict = self._field(data, "pose")
        self.adds: dict = self._field(data, "add")
        self.places: dict = self._field(data, "place")
        self.shapes: dict = self._field(data, "shapes")
        self.locked = tuple(p for p in data.get("locked") or () if isinstance(p, str))
        self.seen: set[str] = set()
        self.done: dict[str, Node] = {}  # path -> node, once it is placed in its parent: what a data mate can hold to
        self.definitions: dict[str, Definition] = {}
        self.stack: list[tuple] = []  # (definition, params) of the assemblies being built, root first
        self.coupled: dict[str, tuple] = {}  # follower path -> (value, leader path, ratio, offset)
        self.count = 0
        self.joints: set[str] = set()
        self.add_used: set[str] = set()
        self.used_sets: set[tuple[str, str]] = set()
        self.built: list[dict] = []  # one entry per shape built now (not from a cache)
        self.hits = 0
        self.keywords_seen: set[str] = set()

    def _field(self, data: dict, name: str) -> dict:
        """One opinion field of the project file; a field of the wrong type is a finding, ignored."""
        v = data.get(name)
        if v is None or isinstance(v, dict):
            return dict(v or {})
        self.finding("warn", "project.invalid", "", f"{name} in anyshape.json is a {type(v).__name__}, "
                     "not an object; ignored", hint=f"anyshape undo, or fix {name} in anyshape.json")
        return {}

    def finding(self, severity: str, code: str, path: str, msg: str, **kw: Any) -> None:
        self.findings.append(Finding(severity, code, path, msg, **kw))

    def error(self, path: str, e: BaseException) -> None:
        if stop_now(e):
            raise e
        self.finding("error", "build.error", path, where(e, self.sources.dir))

    # -- the root ---------------------------------------------------------------------------
    def root(self) -> Node:
        ref = self.project.root_ref or "scene"
        name = self.project.name
        if not isinstance(ref, str):
            self.finding("error", "build.root", "", f"root {ref!r} is not a module:function",
                         hint="anyshape project root=design:main, or root=scene")
            return Node("", name, "assembly", definition=str(ref))
        if ref == "scene":
            node = Node("", name, "assembly", definition="scene")
            self.seen.add("")
            self._hand_children(node, Assembly())
            return node
        d = self.sources.lookup(ref)
        if not isinstance(d, Definition):
            have = sorted(f"{m}:{k}" for m, mod in self.sources.modules.items()
                          for k, v in vars(mod).items() if isinstance(v, Definition))
            self.finding("error", "build.root", "", f"root {ref} is not a definition of this project",
                         hint=f"set root to one of {', '.join(have[:8])}" if have else "write design.py")
            return Node("", name, "assembly", definition=ref)
        return self.node(d(), "", name, None)

    # -- one node ---------------------------------------------------------------------------
    def node(self, spec: Spec, path: str, name: str, inst: Instance | None) -> Node:
        self.seen.add(path)
        self.count += 1
        if path.count("/") >= MAX_DEPTH or self.count > MAX_NODES:
            if not any(f.code == "build.size" for f in self.findings):
                self.finding("error", "build.size", path, f"the tree passed {MAX_DEPTH} levels or "
                             f"{MAX_NODES} nodes here; the rest is not built",
                             hint="a recursive assembly needs a parameter that ends it")
            return Node(path, name, "assembly", definition="")
        spec = self._swapped(spec, path)
        meta = dict(inst.meta) if inst is not None else {}
        d = spec.definition
        self._keywords(path, meta, d.meta if d is not None else {})
        if d is None and str(spec.key or "").startswith("shape:"):
            return self._direct(spec, path, name, inst, meta)
        if d is None:
            return self._keyed(spec, path, name, inst, meta)
        node = Node(path, name, d.kind, definition=d.ref, doc=d.doc, material=d.material,
                    process=d.process, key=spec.key, qty=inst.qty if inst else 1,
                    meta={**d.meta, **meta})
        if "mass_g" in node.meta and "mass_kind" not in node.meta:  # typed in code: an estimate unless it says
            node.meta.update(mass_kind="estimate", mass_src=node.meta.get("mass_src") or "given in the design")
        self.definitions[path] = d
        _tint(node)
        params = self._params(d, spec.params, path, node)
        if d.kind == "assembly":
            self._assembly(node, d, params)
        else:
            self._leaf(node, d, params)
        return node

    def _keywords(self, path: str, *metas: dict) -> None:
        """A metadata keyword one typo from a name some module reads (`drivn=True`) is a warning,
        once per keyword per build. Other unknown keywords are free-form metadata, kept quietly."""
        for k in (k for m in metas for k in m):
            if k in META_KEYS or k in self.keywords_seen:
                continue
            self.keywords_seen.add(k)
            near = difflib.get_close_matches(k, META_KEYS, n=1, cutoff=0.8)
            if near:
                self.finding("warn", "build.meta", path, f"no module reads {k}; did you mean {near[0]}?",
                             hint=f"write {near[0]}= instead of {k}=")

    def _assembly(self, node: Node, d: Definition, params: dict) -> None:
        sig = (id(d), json.dumps(params, sort_keys=True, default=repr))
        if sig in self.stack:  # the same definition with the same values inside itself: endless
            self.finding("error", "build.cycle", node.path, f"{d.ref} contains itself with the same parameters",
                         hint="give the inner one a parameter that ends the recursion")
            return
        self.stack.append(sig)
        try:
            self._run_assembly(node, d, params)
        finally:
            self.stack.pop()

    def _keyed(self, spec: Spec, path: str, name: str, inst: Instance | None, meta: dict) -> Node:
        """A bought or reference item named by a key, resolved by the library's catalog (which
        also makes the stand-in box or cylinder from the envelope given to `buy()`)."""
        kind = spec.kind if spec.kind in ("bought", "reference") else "bought"
        node = Node(path, name, kind, definition=f"catalog:{spec.key}", key=spec.key,
                    qty=inst.qty if inst else 1, meta=dict(meta))
        if spec.inline:
            node.meta["inline"] = dict(spec.inline)
        loose = bool(spec.inline.get("loose"))  # listed and priced, never placed: no shape
        try:
            from ..lib import catalog
            given = {**spec.params, **self.sets.get(path, {})}  # so mass and pins follow edits
            inline = {k: v for k, v in spec.inline.items() if k != "loose"}
            d, params, extra = catalog.resolve(kind, spec.key, given, inline)
        except KeyError as e:
            if loose or spec.inline.get("price") is not None or spec.inline.get("supplier"):
                node.meta["loose"] = True  # keeps what it was given: pins, role, regulator, ...
                node.meta.update({k: v for k, v in spec.params.items() if k in getattr(catalog, "META_KEYS", ())})  # priced, with no shape: bolts, wire, a charger
                return node
            hint = ("give ref() a size=(x, y, z) or dia and length, or write a @reference" if kind == "reference"
                    else "give buy() a size=(x, y, z) or dia and length, or loose=True for an item with no shape")
            self.finding("warn", "build.unresolved", path, e.args[0] if e.args else str(e), hint=hint)
            return node
        except USER as e:  # a library definition failed: report, go on
            self.error(path, e)
            return node
        node.meta = {**d.meta, **(extra or {}), **node.meta}
        self.definitions[path] = d
        node.doc = d.doc
        node.material = d.material or node.meta.get("material")
        node.process = d.process or node.meta.get("process")
        _tint(node)
        params = self._params(d, params, path, node)
        if loose:
            node.meta["loose"] = True
        elif d.kind == "assembly":
            node.kind = "assembly"
            self._assembly(node, d, params)
        else:
            self._leaf(node, d, params)
        return node

    def _direct(self, spec: Spec, path: str, name: str, inst: Instance | None, meta: dict) -> Node:
        """`shape:NAME`: a part built by hand, from the ops stored in the project file."""
        sname = str(spec.key)[len("shape:"):]
        sd = self.shapes.get(sname)
        node = Node(path, name, "made", definition=f"shape:{sname}", qty=inst.qty if inst else 1, meta=meta)
        if not isinstance(sd, dict):
            self.finding("error", "build.shape", path, f"no shape named {sname!r}",
                         hint=f"anyshape shape new {sname}, or one of {sorted(self.shapes)[:8]}")
            return node
        if sd.get("hole") is True:  # not matter until it is grouped: every reader of made parts passes it by
            node.kind = "hole"
        node.material, node.process = sd.get("material"), sd.get("process")
        if sd.get("color"):
            node.meta.setdefault("color", sd["color"])
        _tint(node)
        ops = list(sd.get("ops") or [])
        node.meta["ops"] = ops  # the window draws holes translucent and puts its gizmo on an op
        if sd.get("group"):
            node.meta["group"] = True
        from ..direct import ops as direct_ops
        ops = direct_ops.whole(self.shapes, ops, (sname,))  # with the shapes it is grouped from
        files = []
        for f in direct_ops.imported(ops):  # imported files are part of what the shape is
            try:
                st = (self.sources.dir / f).stat()
                files.append([f, st.st_mtime_ns, st.st_size])
            except OSError:
                files.append([f, 0, 0])
        ports = {str(k): placement(v.get("pos"), v.get("rot")) if isinstance(v, dict) else frame(v)
                 for k, v in (sd.get("ports") or {}).items()}

        def make():
            notes: list[Finding] = []
            return direct_ops.build(ops, self.sources.dir, findings=notes), ports, notes

        self._make(node, self.keys.direct(ops, files), make)
        return node

    def _swapped(self, spec: Spec, path: str) -> Spec:
        target = self.swaps.get(path)
        if not target:
            return spec
        target = str(target)
        if target.startswith("shape:"):
            return Spec("made", None, {}, target)
        d = self.sources.lookup(target) if ":" in target else None
        if isinstance(d, Definition):
            names = {p.name for p in d.params}
            return Spec(d.kind, d, {k: v for k, v in spec.params.items() if k in names})
        if ":" in target and target.split(":")[0] in self.sources.modules:
            self.finding("warn", "swap.stale", path, f"swap to {target}: no such definition",
                         hint=f"anyshape swap {path or '/'} --clear")
            return spec
        kind = spec.kind if spec.kind in ("bought", "reference") else "bought"
        return Spec(kind, None, {}, target, dict(spec.inline))

    def _params(self, d: Definition, given: dict, path: str, node: Node) -> dict:
        sets = self.sets.get(path, {})
        out: dict = {}
        for p in d.params:
            value = p.default
            if p.name in given:
                try:
                    value = p.coerce(given[p.name])
                except ParamError as e:
                    self.finding("error", "params.invalid", path, str(e), hint="fix the value in the code")
            if p.name in sets:
                self.used_sets.add((path, p.name))
                try:
                    value = p.coerce(sets[p.name])
                    node.overridden.append(p.name)
                except ParamError as e:
                    self.finding("warn", "params.invalid", path, f"set {e}; kept {value!r}",
                                 hint=f"anyshape unset {path}.{p.name}")
            out[p.name] = value
        node.params = out
        node.param_spec = [p.to_dict() for p in d.params]
        return out

    # -- leaves -------------------------------------------------------------------------------
    def _leaf(self, node: Node, d: Definition, params: dict) -> None:
        def make():
            shape, ports = split_result(d.fn(**params), d)
            notes = empty(shape)
            return (None if notes else shape), ports, notes  # nothing in it: a failed leaf every reader skips
        self._make(node, self.keys.part(d, params), make)

    def _make(self, node: Node, key: str, make) -> None:
        """The shape at `key`: from the cache, else `make() -> (shape, ports, notes)` runs once."""
        hit = self.provider.get(key)
        if hit is None:
            import build123d  # noqa: F401 -- loaded before the clock starts: a part's ms is its own
            t0 = time.perf_counter()
            try:
                shape, ports, notes = make()
            except USER as e:  # design code
                self.error(node.path, e)
                return
            notes = [n.to_dict() for n in notes]
            if shape is not None:
                self.provider.put(key, shape, ports, notes)
                self.built.append({"path": node.path, "key": key, "definition": node.definition,
                                   "ms": round((time.perf_counter() - t0) * 1000, 1)})
        else:
            self.hits += 1
            shape, ports, notes = hit
        for n in notes:  # findings of a partial build, kept with the shape so a cache hit repeats them
            if node.kind == "hole" and n.get("severity") != "error":
                continue  # a thin wall of a hole is no wall; an op that failed is still said
            self.findings.append(Finding(**{**n, "path": node.path}))
        if shape is not None:
            node.shape_key = key
            node.ports = {k: list(v) for k, v in ports.items()}

    # -- assemblies ---------------------------------------------------------------------------
    def _run_assembly(self, node: Node, d: Definition, params: dict) -> None:
        try:
            a = d.fn(**params)
            if not isinstance(a, Assembly):
                raise TypeError(f"{d.ref} must return an Assembly, got {type(a).__name__}")
        except USER as e:  # design code
            self.error(node.path, e)
            a = Assembly()
        self._children(node, a)

    def _children(self, node: Node, a: Assembly) -> None:
        placed: dict[int, Node] = {}
        self._couple(node, a)
        for inst in a.children:
            self._child(node, inst, placed)
        self._hand_children(node, a, placed)
        for pname, f in a.ports.items():
            try:
                node.ports[pname] = self._at(f, placed, node.path)
            except Exception as e:  # noqa: BLE001
                self.finding("error", "build.port", node.path, f"port {pname}: {e}")
        if a.wires:
            node.meta["wires"] = [dict(w) for w in a.wires]
        if a.couplings:
            node.meta["couplings"] = [dict(c) for c in a.couplings]

    def _couple(self, node: Node, a: Assembly) -> None:
        """Values of the joints that follow another: `ratio * leader + offset`."""
        named = {i.name: i for i in a.children}
        for c in a.couplings:
            f, l = named.get(str(c.get("follower"))), named.get(str(c.get("leader")))
            bad = [n for n, i in ((c.get("follower"), f), (c.get("leader"), l))
                   if i is None or i.joint.kind == "fixed" or i.joint.kind in MULTI]  # one value each
            if bad:
                self.finding("error", "build.couple", node.path, f"couple {c.get('follower')} to {c.get('leader')}: "
                             f"{', '.join(map(str, bad))} is not a jointed child here")
                continue
            lpath = f"{node.path}/{l.name}" if node.path else l.name
            fpath = f"{node.path}/{f.name}" if node.path else f.name
            if fpath in self.coupled:
                self.finding("error", "build.couple", fpath, f"{f.name} already follows a joint")
                continue
            lead = self.coupled.get(lpath, (self.poses.get(lpath, l.joint.value), None))[0]
            try:
                lead = float(lead)
                if not math.isfinite(lead):
                    raise ValueError(lead)
                lead = min(max(lead, l.joint.lo if l.joint.lo is not None else lead),
                           l.joint.hi if l.joint.hi is not None else lead)
            except (TypeError, ValueError):
                lead = float(l.joint.value)
            self.coupled[fpath] = (c["ratio"] * lead + c["offset"], lpath, c["ratio"], c["offset"])

    def _child(self, parent: Node, inst: Instance, placed: dict) -> Node:
        path = f"{parent.path}/{inst.name}" if parent.path else inst.name
        child = self.node(inst.spec, path, inst.name, inst)
        child.locked = any(path == p or path.startswith(p + "/") for p in self.locked)
        try:
            at = self._at(inst.at, placed, path, child)
        except Exception as e:  # noqa: BLE001
            self.finding("error", "build.at", path, str(e))
            at = F.identity()
        ref = inst.at.origin if isinstance(inst.at, Instance) else inst.at
        if isinstance(ref, PortRef) and ref.instance is not None and id(ref.instance) in placed:
            child.meta["on"] = placed[id(ref.instance)].path  # the sibling it sits on: the kinematic tree
        motion = self._motion(child, inst.joint, at)
        if inst.port:
            child.meta["port"] = inst.port  # the child's own port it is held by: a towed body hangs there
            port = child.ports.get(inst.port)
            if port is None:
                self.finding("error", "build.port", path,
                             f"{child.definition} has no port {inst.port!r}; it has {sorted(child.ports)}")
                port = F.identity()
            child.local = F.mul(at, motion, F.inverse(port))
        else:
            child.local = F.mul(at, motion)
        self._place(child, parent)
        self.done[path] = child
        placed[id(inst)] = child
        parent.children.append(child)
        return child

    def _hand_children(self, node: Node, a: Assembly, placed: dict | None = None) -> None:
        """Children added by hand under this node: `add[path]` of the project file."""
        self.add_used.add(node.path)
        for i, item in enumerate(self.adds.get(node.path) or []):
            try:
                name = str(item.get("name") or f"item{i + 1}")
                use = str(item.get("use") or "")
                params = dict(item.get("params") or {})
                at = placement(item.get("pos"), item.get("rot"))
                qty = int(item.get("qty") or 1)
            except (AttributeError, TypeError, ValueError) as e:
                self.finding("warn", "add.invalid", node.path, f"add item {i + 1} {item!r}: {e}",
                             hint="anyshape remove PATH, then add it again")
                continue
            if any(c.name == name for c in node.children):
                self.finding("warn", "add.duplicate", node.path, f"a child named {name} already exists")
                continue
            inst = Instance(name, self._use(use, params), at, None, Joint(), qty, {"hand": True})  # no code to go back to
            self._child(node, inst, placed if placed is not None else {})

    def _use(self, use: str, params: dict) -> Spec:
        if use.startswith("shape:"):
            return Spec("made", None, params, use)
        d = self.sources.lookup(use) if ":" in use else None
        if isinstance(d, Definition):
            names = {p.name for p in d.params}
            return Spec(d.kind, d, {k: v for k, v in params.items() if k in names})
        return Spec("bought", None, params, use)

    def _at(self, at: Any, placed: dict, path: str, child: Node | None = None) -> list:
        if isinstance(at, Instance):
            at = at.origin
        if isinstance(at, PortRef):
            base = F.identity()
            port = F.identity()
            other = None  # a mate on a shape has no parent node
            if at.instance is not None:
                other = placed.get(id(at.instance))
                if other is None:
                    raise ValueError(f"attached to {at.instance.name}, which is not placed before it")
                base = other.local
                if at.port is not None:
                    if at.port not in other.ports:
                        raise ValueError(f"{other.path} has no port {at.port!r}; it has {sorted(other.ports)}")
                    port = other.ports[at.port]
            if child is not None and hasattr(at, "solve"):  # a mate: the child's frame from its faces and its parent's
                return F.mul(base, port, at.solve(self, other, child))
            return F.mul(base, port, frame(at.offset))
        return frame(at)

    def _motion(self, child: Node, j: Joint, at: list) -> list:
        if j.kind == "fixed":
            return F.identity()
        if j.kind in MULTI:
            return self._motion_multi(child, j, at)
        follow = self.coupled.get(child.path)
        if follow is not None and child.path in self.poses:
            self.finding("warn", "pose.coupled", child.path, f"{child.path} follows {follow[1]}; its pose is ignored",
                         hint=f"anyshape pose {follow[1]}=VALUE")
        raw = follow[0] if follow is not None else self.poses.get(child.path, j.value)
        try:
            value = float(raw)
            if not math.isfinite(value):
                raise ValueError(raw)
        except (TypeError, ValueError):
            self.finding("warn", "pose.invalid", child.path, f"pose {raw!r} is not a number; kept {j.value:g}",
                         hint=f"anyshape pose --reset {child.path}")
            value = float(j.value)
        lo, hi = j.lo, j.hi
        clamped = min(max(value, lo if lo is not None else value), hi if hi is not None else value)
        if clamped != value:
            rng = f"[{'' if lo is None else f'{lo:g}'}, {'' if hi is None else f'{hi:g}'}]"
            self.finding("warn", "joint.limit", child.path, f"pose {value:g} is outside {rng}; "
                         f"clamped to {clamped:g}", value=value, limit=clamped,
                         unit="mm" if j.kind == "slider" else "deg")
        child.joint = {**j.to_dict(), "value": clamped, "frame": at}
        if follow is not None:
            child.joint.update(leader=follow[1], ratio=follow[2], offset=follow[3])
        self.joints.add(child.path)
        return F.translate(0, 0, clamped) if j.kind == "slider" else F.rot_z(clamped)

    def _motion_multi(self, child: Node, j: Joint, at: list) -> list:
        """Cylindrical (deg, mm), planar (x, y, deg) and ball (rx, ry, rz): each value clamped alone."""
        units = MULTI[j.kind]
        raw = self.poses.get(child.path, j.value)
        try:
            vals = [float(v) for v in raw]
            if len(vals) != len(units) or not all(math.isfinite(v) for v in vals):
                raise ValueError(raw)
        except (TypeError, ValueError):
            self.finding("warn", "pose.invalid", child.path, f"pose {raw!r} is not {len(units)} numbers "
                         f"({', '.join(units)}); kept the code's value", hint=f"anyshape pose --reset {child.path}")
            vals = [float(v) for v in j.value]
        lo, hi = j.lo or (None,) * len(units), j.hi or (None,) * len(units)
        out = [min(max(v, a if a is not None else v), b if b is not None else v) for v, a, b in zip(vals, lo, hi)]
        if out != vals:
            self.finding("warn", "joint.limit", child.path, f"pose {','.join(f'{v:g}' for v in vals)} is outside "
                         f"the limits; clamped to {','.join(f'{v:g}' for v in out)}")
        child.joint = {**j.to_dict(), "value": out, "frame": at}
        self.joints.add(child.path)
        if j.kind == "cylindrical":
            return F.mul(F.rot_z(out[0]), F.translate(0, 0, out[1]))
        if j.kind == "planar":
            return F.mul(F.translate(out[0], out[1], 0), F.rot_z(out[2]))
        return euler_xyz(out)

    def _place(self, node: Node, parent: Node | None = None) -> None:
        pl = self.places.get(node.path)
        if pl:
            try:
                mt = pl.get("mate")
                m = placement(pl.get("pos"), pl.get("rot"))
            except (AttributeError, TypeError, ValueError) as e:
                self.finding("warn", "place.invalid", node.path, f"place {pl!r}: {e}",
                             hint=f"anyshape place {node.path} --clear")
                return
            if mt is not None and parent is not None:
                self._mate(node, parent, mt)
            node.local = F.mul(m, node.local)
            node.meta["place"] = pl  # the window composes a drag with it

    def _mate(self, node: Node, parent: Node, mt: Any) -> None:
        """A mate kept as data (`place PATH flush=FACE,OTHER:FACE`): the node's frame from its faces and
        the other part's, by the solver the code's mates use. One that cannot hold is a finding, and the
        node stays where the code puts it.

        ponytail: the other part is one built before this one under the same parent (an earlier
        sibling, or a part inside one), since the frames above the parent are not known while it is
        built. Trigger: a mate to a later sibling or across assemblies. Upgrade: solve the data mates
        after the tree, in dependency order."""
        from . import mates
        on = str(mt.get("on") or "").strip("/") if isinstance(mt, dict) else ""
        try:
            m = mates.from_data(mt)
            pre = f"{parent.path}/" if parent.path else ""
            if not on or on == node.path or on.startswith(node.path + "/"):
                raise ValueError(f"a part mates with another part, not {on or 'nothing'}")
            if on not in self.done or not on.startswith(pre):
                raise ValueError(f"{on} is not a part added before {node.path} in {parent.path or 'the design'}")
            if node.joint:
                raise ValueError(f"{node.path} moves on a joint, which a mate would hold still")
            base, at = F.identity(), parent.path
            for name in on[len(pre):].split("/"):
                at = f"{at}/{name}" if at else name
                base = F.mul(base, self.done[at].local)
            local = F.mul(base, m.solve(self, self.done[on], node))
        except Exception as e:  # noqa: BLE001 -- a face that is gone, a kernel error: the design still builds
            if stop_now(e):
                raise
            kind = mt.get("kind") if isinstance(mt, dict) else None
            msg = str(e).replace(": parent:", f": {on}:").replace(": child:", f": {node.path}:")
            self.finding("error", "place.mate", node.path, f"{kind or 'mate'} on {on or '?'} does not hold: {msg}",
                         hint=f"anyshape measure {on or 'PATH'} --features lists its faces and holes; mate again with "
                              f"anyshape place {node.path} {kind or 'flush'}=FACE,OTHER:FACE, or free it with "
                              f"anyshape place {node.path} --clear")
            node.meta["mate"] = {**(mt if isinstance(mt, dict) else {}), "broken": True}
            return
        node.local = local
        node.meta["mate"] = dict(mt)
        try:  # the way `offset` moves it, in the parent's frame: the one direction a drag in the window can take it
            far = mates.from_data({**mt, "offset": float(mt.get("offset") or 0.0) + 1.0})
            far = F.origin(F.mul(base, far.solve(self, self.done[on], node)))
            node.meta["mate"]["axis"] = [round(b - a, 9) + 0.0 for a, b in zip(F.origin(local), far)]
        except Exception as e:  # noqa: BLE001 -- the mate holds; only the drag goes without
            if stop_now(e):
                raise
        if "/" not in on[len(pre):]:
            node.meta["on"] = on  # the sibling it sits on

    # -- after the tree ---------------------------------------------------------------------
    def stale(self) -> None:
        for path, params in self.sets.items():
            for p in params:
                if (path, p) in self.used_sets:
                    continue
                where_ = f"{path}.{p}" if path else f".{p}"
                msg = (f"set {where_}: no node at {path!r}" if path not in self.seen
                       else f"set {where_}: the node has no parameter {p!r}")
                self.finding("warn", "params.stale", path, msg, hint=f"anyshape unset {where_}")
        for path in self.swaps:
            if path not in self.seen:
                self.finding("warn", "swap.stale", path, f"swap {path}: no node there",
                             hint=f"anyshape swap {path} --clear")
        for path in self.poses:
            if path not in self.joints and path not in self.coupled:
                what = "the node is fixed" if path in self.seen else "no node there"
                self.finding("warn", "pose.stale", path, f"pose {path}: {what}", hint="anyshape pose --reset")
        for path in self.adds:
            if path not in self.add_used:
                what = "it is not an assembly" if path in self.seen else "no node there"
                self.finding("warn", "add.stale", path, f"add under {path or '/'}: {what}",
                             hint="anyshape remove PATH")
        for path in self.places:
            if path not in self.seen:
                self.finding("warn", "place.stale", path, f"place {path}: no node there",
                             hint=f"anyshape place {path} --clear")


def empty(shape: Any) -> list:
    """A `build.empty` note for a shape with no faces at all (a cut that removed everything)."""
    try:
        if shape.faces():
            return []
    except Exception:  # noqa: BLE001 -- not a kernel shape we can explore: say nothing
        return []
    return [Finding("error", "build.empty", "", "the part has nothing in it: no faces, no volume",
                    hint="check its cuts and booleans")]


def split_result(out: Any, d: Definition) -> tuple[Any, dict]:
    """A part function's return value as (shape, {port: frame})."""
    ports: dict = {}
    if isinstance(out, tuple) and len(out) == 2 and isinstance(out[1], dict):
        out, ports = out
    if hasattr(out, "part") and not hasattr(out, "wrapped"):  # a BuildPart builder
        out = out.part
    if out is None or not hasattr(out, "wrapped"):
        raise TypeError(f"{d.ref} must return a shape or (shape, ports), got {type(out).__name__}")
    return out, {str(k): frame(v) for k, v in ports.items()}


def world(node: Node, parent: list | None = None) -> None:
    node.world = F.mul(parent, node.local) if parent is not None else list(node.local)
    for c in node.children:
        world(c, node.world)


def revision(root: Node, findings: list[Finding]) -> str:
    h = hashlib.blake2b(digest_size=8)
    h.update(json.dumps(root.to_dict(), sort_keys=True, default=repr).encode())
    h.update(json.dumps([f.to_dict() for f in findings], sort_keys=True, default=repr).encode())
    return h.hexdigest()


_FROZE = False


def _freeze() -> None:
    """Once per process, after the kernel is loaded: a full collection then costs 0.1 ms, not 35
    (cart_tug, 311k objects).

    ponytail: the first build's own design modules are frozen with the kernel, so one copy of a
    design's module data lives as long as the process. Trigger: a design that loads a large table at
    import. Upgrade: import the kernel and freeze when the daemon starts, before any design runs.
    """
    global _FROZE
    _FROZE = True
    gc.freeze()


def build(project: Any, provider: Any = None) -> Design:
    from .. import background
    background.stay()  # before design code, which may open a window
    t0 = time.perf_counter()
    if provider is None:
        from .cache import provider_for
        provider = provider_for(project)
    # print() in design code goes to stderr: stdout carries the verb's records (`--json` is JSON lines)
    with Interrupts(), contextlib.redirect_stdout(sys.stderr), Sources(project) as sources:
        ev = Evaluator(project, provider, sources)
        root = ev.root()
        requirements = sources.requirements()
        library = sources.library()
    gc.collect()  # the replaced design modules are cycles (fn.__globals__ holds fn): free them now
    if not _FROZE and "build123d" in sys.modules:
        _freeze()  # the kernel and libraries live as long as the process: later collections skip them
    ev.stale()
    world(root)
    design = Design(project, root, provider, ev.findings, requirements)
    design.definitions, design.library = ev.definitions, library
    try:
        from .measure import fill
    except ImportError:
        fill = None
        design.findings.append(Finding("info", "build.measure", "", "sizes, mass and centre of mass are not "
                                       "computed: anyshape.core.measure is not available"))
    if fill is not None:
        try:
            fill(design)
        except Exception as e:  # noqa: BLE001 -- measuring must not lose the design
            design.findings.append(Finding("warn", "build.measure", "", f"{type(e).__name__}: {e}"))
    design.rev = revision(root, design.findings)
    design.stats = {"nodes": len(design._index), "built": ev.built, "hits": ev.hits,
                    "ms": round((time.perf_counter() - t0) * 1000, 1)}
    return design
