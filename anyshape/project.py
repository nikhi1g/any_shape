"""A design project on disk: one folder, one `anyshape.json`.

    my_design/
      anyshape.json   name, root, budget, and every edit made by command or by hand in the window
      design.py       the definitions (more .py files may sit beside it)
      notes.jsonl     notes pinned to geometry
      out/            generated files
      .anyshape/      cache and daemon state

Pure standard library. The file is written atomically, so a reader never sees half a file.
"""
from __future__ import annotations

import json
import os
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

FILE = "anyshape.json"
DEFAULTS = {
    "name": "",
    "root": "scene",  # "scene": built by hand from `add`; or module:function of a root definition
    "gap": "",  # the problem this hardware solves, in the user's words
    "budget_usd": None,
    "shapes": {},  # name -> {"ops": [...], "material", "process", "color", "ports"}: direct modeling
    "add": {},  # parent path -> [{"name", "use", "pos", "rot", "params", "qty"}]: children added by hand
    "place": {},  # path -> {"pos": [x, y, z], "rot": [rx, ry, rz]}: a move applied in the parent frame
    "locked": [],  # paths of parts that hand edits leave alone, with all under them (`anyshape lock`)
    "set": {},  # "path.param" -> value; a root parameter is ".param" or just "param"
    "swap": {},  # "path" -> "module:function", "shape:NAME" or a catalog key
    "pose": {},  # "path of the jointed child" -> degrees or millimetres
    "configs": {},  # name -> {"set", "swap", "pose", "place", "shapes", "add"}: saved variants
    "offers": {},  # catalog key -> [Offer dict]; what `anyshape source add` records
    "settings": {},  # per-module sections: {"printer": {...}, "check": {...}, ...}
}
_BATCH = ContextVar("project_batch", default=None)
HISTORY = 200  # undo steps kept per project


class ProjectError(Exception):
    """No project here (`code` project.none), or a project file that cannot be read
    (project.damaged). `hint` says what to do about it."""

    def __init__(self, msg: str, code: str = "project.none", hint: str = "anyshape new NAME, or -C DIR"):
        super().__init__(msg)
        self.code, self.hint = code, hint


class Project:
    def __init__(self, root: Path, data: dict | None = None):
        self.dir = Path(root).resolve()
        self.data = {**json.loads(json.dumps(DEFAULTS)), **(data or {})}
        self._read: str | None = None  # the file's text when loaded: what this command started from
        self.stepped: dict | None = None  # what the last undo or redo reverted: {step, argv, by, at}

    # -- finding and loading -------------------------------------------------------------
    @classmethod
    def find(cls, start: str | os.PathLike | None = None) -> "Project":
        """The project at `start`, or the nearest one above it. Honors $ANYSHAPE_PROJECT."""
        start = start or os.environ.get("ANYSHAPE_PROJECT") or os.getcwd()
        p = Path(start).resolve()
        for d in (p, *p.parents):
            if (d / FILE).is_file():
                return cls.load(d)
        raise ProjectError(f"no {FILE} at {p} or above it; run `anyshape new NAME` or pass -C DIR")

    @classmethod
    def load(cls, root: str | os.PathLike) -> "Project":
        path = Path(root) / FILE
        fix = dict(code="project.damaged", hint="fix it at the line and column given, or anyshape undo to go back to the last save")
        try:
            text = path.read_text(encoding="utf-8-sig")  # a byte order mark is harmless
            data = json.loads(text)
        except FileNotFoundError:
            raise ProjectError(f"{path} does not exist") from None
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            raise ProjectError(f"{path} does not parse: {e}", **fix) from None
        if not isinstance(data, dict):
            raise ProjectError(f"{path} holds a {type(data).__name__}, not an object", **fix)
        p = cls(Path(root), data)
        p._read = text
        return p

    def save(self, argv: list | None = None, by: str | None = None) -> None:
        """Write the project file. The version it replaces becomes one undo step.

        `argv` (the command that saved) and `by` ('cli' or 'window') are kept beside that step, with
        the time, so undo and redo can say what they reverted.

        Under the lock, merge independent edits with any made since the file was read.
        A conflict leaves the file and both history stacks untouched.
        """
        try:
            self._save(argv, by)
        except PermissionError as e:
            raise ProjectError(f"cannot write {self.dir}: permission denied ({e.filename})",
                               code="project.readonly", hint="make the project folder writable") from None

    def _save(self, argv: list | None = None, by: str | None = None) -> None:
        with self._lock():
            old = self.file.read_text(encoding="utf-8-sig") if self.file.is_file() else None
            if self._read is not None and old != self._read:
                if old is None:
                    raise _conflict(FILE)
                try:
                    theirs, base = json.loads(old), json.loads(self._read)
                except ValueError:
                    raise _conflict(FILE) from None
                if not isinstance(theirs, dict) or not isinstance(base, dict):
                    raise _conflict(FILE)
                defaults = json.loads(json.dumps(DEFAULTS))
                merged = merge({**defaults, **base}, self.data, {**defaults, **theirs})
                # Removing the last instance also frees its shape. A concurrent add or swap
                # can make that deletion invalid even though it touches a different key.
                if isinstance(base.get("shapes"), dict) and isinstance(merged.get("shapes"), dict):
                    removed = base["shapes"].keys() - merged["shapes"].keys()
                    if removed:
                        from .direct.edit import users
                        candidate = Project(self.dir, merged)
                        for name in sorted(removed):
                            if users(candidate, name):
                                raise _conflict(f"shape:{name}")
                self.data = merged
            try:
                new = json.dumps(self.data, indent=2, sort_keys=False, allow_nan=False) + "\n"
            except ValueError:  # NaN is not JSON: a browser cannot read the file, and the kernel can hang on it
                raise ValueError("refusing to save a number that is not finite (NaN or infinity) in anyshape.json") from None
            if old == new:
                self._read = old
                return
            self._write(new)
            self._read = new
            if old is None:
                return
            import time
            batch = _BATCH.get()
            undo = self._stack("undo")
            why = {"at": round(time.time(), 3)}
            if batch and batch[0] == self.dir:
                _, token, argv, by = batch
                why["batch"] = token
                # Only adjacent saves may share a snapshot. Another writer splits the gesture.
                last = max((f for f in undo.glob("*.json") if f.stem.isdigit()), default=None)
                joined = last is not None and self._record(last).get("batch") == token
                (self.state / "history" / "last_pose").unlink(missing_ok=True)
            else:
                joined = self._same_drag(old, by)
            if not joined:
                why.update(argv=[str(a) for a in argv] if argv is not None else None, by=by)
                self._push(undo, old, why)
            for f in [*self._stack("redo").glob("*.json"), *self._stack("redo").glob("*.why")]:
                f.unlink()

    def _same_drag(self, old: str, by: str | None) -> bool:
        """Whether this save only moves the same joints as the save just before it, within a second:
        a joint dragged in the window saves many times and is one undo step."""
        import time
        try:
            was = json.loads(old)
            moved = sorted(k for k in set(was.get("pose") or {}) | set(self.data.get("pose") or {})
                           if (was.get("pose") or {}).get(k) != (self.data.get("pose") or {}).get(k))
            # Each command-line edit ends any window gesture, even on the same joint.
            only_pose = by != "cli" and all(was.get(f) == self.data.get(f) for f in set(was) | set(self.data) if f != "pose")
        except (ValueError, TypeError, AttributeError):
            return False
        mark = self.state / "history" / "last_pose"
        now = time.time()
        try:
            t, keys = mark.read_text().split(" ", 1)
            same = only_pose and moved and keys == ",".join(moved) and now - float(t) < 1.0
        except (OSError, ValueError):
            same = False
        try:
            if only_pose and moved:
                mark.parent.mkdir(parents=True, exist_ok=True)
                mark.write_text(f"{now} {','.join(moved)}")
            elif mark.exists():
                mark.unlink()
        except OSError:
            pass
        return bool(same)

    def _lock(self, name="lock"):
        """An exclusive lock on the project's state folder, held from reading the file to writing it."""
        import contextlib
        import fcntl

        @contextlib.contextmanager
        def held():
            self.dir.mkdir(parents=True, exist_ok=True)  # a new project's first save makes its folder
            with open(self.state / name, "a") as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                yield
        return held()

    def undo(self) -> bool:
        """Step the project file back one save. False when there is nothing to undo."""
        return self._step("undo", "redo")

    def redo(self) -> bool:
        return self._step("redo", "undo")

    @contextmanager
    def one_step(self, argv: list, by: str):
        """Group consecutive writes from this batch, including writes after a project reload."""
        import secrets
        previous = _BATCH.set((self.dir, secrets.token_hex(16), argv, by))
        try:
            yield
        finally:
            _BATCH.reset(previous)

    def peek(self, take: str = "undo") -> dict | None:
        """What the next undo (or redo) would revert, without doing it: {step, argv, by, at}, the last
        three None for a step saved before records were kept. None when there is nothing to step."""
        entries = sorted(f for f in self._stack(take).glob("*.json") if f.stem.isdigit())
        return {"step": len(entries), **self._why(entries[-1])} if entries else None

    def history(self, take: str = "undo", n: int | None = None) -> list[dict]:
        """The last `n` steps (all when None), newest first, each as `peek` gives it; changes nothing."""
        entries = sorted(f for f in self._stack(take).glob("*.json") if f.stem.isdigit())
        steps = [{"step": i, **self._why(f)} for i, f in enumerate(entries, 1)][::-1]
        return steps if n is None else steps[:max(0, n)]

    @staticmethod
    def _record(entry: Path) -> dict:
        try:
            w = json.loads(entry.with_suffix(".why").read_text())
        except (OSError, ValueError):  # a history from before records were kept, or a damaged record
            w = None
        return w if isinstance(w, dict) else {}

    @staticmethod
    def _why(entry: Path) -> dict:
        w = Project._record(entry)
        argv, by, at = w.get("argv"), w.get("by"), w.get("at")
        # a damaged record reads as None field by field, never as a value that breaks the row
        ok = isinstance(argv, list) and all(isinstance(a, str) for a in argv)
        good_at = isinstance(at, (int, float)) and not isinstance(at, bool) and 0 < at < 4e9
        return {"argv": argv if ok else None, "by": by if isinstance(by, str) else None,
                "at": at if good_at else None}

    def _step(self, take: str, give: str) -> bool:
        with self._lock():
            entries = sorted(f for f in self._stack(take).glob("*.json") if f.stem.isdigit())
            if not entries:
                self.stepped = None
                return False
            why = self._why(entries[-1])
            old = self.file.read_text()
            text = entries[-1].read_text()
            self._write(text)
            (self.state / "history" / "last_pose").unlink(missing_ok=True)
            self._push(self._stack(give), old, why if any(why.values()) else None)
            self.stepped = {"step": len(entries), **why}
            entries[-1].unlink()
            entries[-1].with_suffix(".why").unlink(missing_ok=True)
            self._read = text
            self.data = {**json.loads(json.dumps(DEFAULTS)), **json.loads(text)}
            return True

    def saved(self, n: int) -> dict | None:
        """The project file as it was `n` saves ago (1: before the last save); None past the history."""
        entries = sorted(f for f in self._stack("undo").glob("*.json") if f.stem.isdigit())
        if not 1 <= n <= len(entries):
            return None
        try:
            return {**json.loads(json.dumps(DEFAULTS)), **json.loads(entries[-n].read_text())}
        except (ValueError, TypeError):  # a damaged save, kept so undo can step over it
            return None

    def _stack(self, name: str) -> Path:
        d = self.state / "history" / name
        d.mkdir(parents=True, exist_ok=True)
        return d

    @staticmethod
    def _push(stack: Path, text: str, why: dict | None = None) -> None:
        entries = sorted(f for f in stack.glob("*.json") if f.stem.isdigit())
        n = int(entries[-1].stem) + 1 if entries else 0
        Project._replace(stack / f"{n:08d}.json", text)
        if why is not None:  # beside the step, not in it: a step is the project file verbatim
            (stack / f"{n:08d}.why").write_text(json.dumps(why))
        else:
            (stack / f"{n:08d}.why").unlink(missing_ok=True)
        for f in entries[: max(0, len(entries) + 1 - HISTORY)]:
            f.unlink()
            f.with_suffix(".why").unlink(missing_ok=True)

    def _write(self, text: str) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        self._replace(self.file, text)

    @staticmethod
    def _replace(path: Path, text: str) -> None:
        """Publish a complete revision for both the live file and its restore points."""
        import tempfile  # here, not at the top: every command imports this module, few save
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".anyshape.", suffix=".tmp")
        try:
            try:  # mkstemp makes the file 0600: keep the mode the project file had, else 0644
                mode = path.stat().st_mode & 0o777
            except OSError:
                mode = 0o644
            os.fchmod(fd, mode)
            with os.fdopen(fd, "w") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    # -- places --------------------------------------------------------------------------
    @property
    def file(self) -> Path:
        return self.dir / FILE

    @property
    def out(self) -> Path:
        return self.dir / "out"

    @property
    def state(self) -> Path:
        """`.anyshape/`: cache and daemon files. Created on first use."""
        d = self.dir / ".anyshape"
        d.mkdir(exist_ok=True)
        return d

    def sources(self) -> list[Path]:
        """Every Python file of the design, sorted. Their contents decide what must rebuild.

        Generated and hidden folders are pruned before they are walked, so a large cache or `out/`
        costs nothing here (this runs on every command, through `stamp`).
        """
        skip = {"out", "__pycache__", "node_modules"}
        found = []
        for root, dirs, files in os.walk(self.dir):
            dirs[:] = [d for d in dirs if d not in skip and not d.startswith(".")
                       and not os.path.isfile(os.path.join(root, d, FILE))]  # a project inside is its own
            found.extend(Path(root) / f for f in files if f.endswith(".py"))
        return sorted(found)

    # -- fields --------------------------------------------------------------------------
    @property
    def name(self) -> str:
        """Safe in a file name: writers put it in out/ paths, and a hand edit may hold '../..'."""
        import re
        raw = str(self.data["name"] or self.dir.name)
        return re.sub(r"[^\w .-]", "_", raw).strip(" .") or "design"

    @property
    def root_ref(self) -> str:
        return self.data["root"]

    @property
    def budget_usd(self) -> float | None:
        return self.data["budget_usd"]

    def setting(self, dotted: str, default: object = None) -> object:
        """`project.setting("printer.volume", [220, 220, 250])`: the module supplies its own default."""
        node: object = self.data["settings"]
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def imports(self) -> list[Path]:
        """Files the hand-built shapes import (`{"op": "import", "file": ...}`), relative to the project."""
        out = []
        for sd in (self.data.get("shapes") or {}).values():
            for op in (sd.get("ops") or []) if isinstance(sd, dict) else []:
                if isinstance(op, dict) and op.get("op") == "import" and op.get("file"):
                    out.append(self.dir / str(op["file"]))
        return out

    def stamp(self) -> tuple:
        """Changes when the project file, a design source or an imported file changes. Stat calls only."""
        files = [self.file, *self.sources(), *self.imports()]
        out = []
        for f in files:
            try:
                st = f.stat()
                out.append((str(f), st.st_mtime_ns, st.st_size))
            except OSError:
                out.append((str(f), 0, 0))
        return tuple(out)


_GONE = object()


def _conflict(target: str) -> ProjectError:
    return ProjectError(f"{target} changed while this command was running", code="project.conflict",
                        hint="review the latest project and run the command again")


def _children(rows, parent: str) -> dict:
    """Index a parent's ordered list without silently dropping malformed or duplicate entries."""
    if rows is _GONE:
        return {}
    if not isinstance(rows, list):
        raise _conflict(parent)
    children = {}
    for child in rows:
        name = child.get("name") if isinstance(child, dict) else None
        if not isinstance(name, str) or not name or name in children:
            raise _conflict(parent)
        children[name] = child
    return children


def merge(base: dict, mine: dict, theirs: dict) -> dict:
    """Merge by field, then by key, and for add[parent] by child name. Each leaf has one writer."""
    return _merge_keys(base, mine, theirs, ())


def _merge_keys(base: dict, mine: dict, theirs: dict, path: tuple[str, ...]) -> dict:
    out = dict(theirs)
    # Keep committed siblings in place and append this command's new children in their original order.
    for key in dict.fromkeys((*base, *mine)):
        b, m, t = base.get(key, _GONE), mine.get(key, _GONE), theirs.get(key, _GONE)
        if m == b:
            continue
        if t != b:
            here = (*path, key or "(root)")
            if not path and b is _GONE:
                b = DEFAULTS.get(key, _GONE)
            if not path and all(isinstance(v, dict) for v in (b, m, t)):
                m = _merge_keys(b, m, t, here)
            elif path == ("add",):
                before, ours, saved = (_children(v, key or "(root)") for v in (b, m, t))
                # A reorder can change how mates resolve. Never discard it by treating it as an append.
                if list(ours) != [k for k in before if k in ours] + [k for k in ours if k not in before]:
                    raise _conflict(" / ".join(here))
                children = _merge_keys(before, ours, saved, here)
                m = list(children.values()) if children else _GONE
            else:
                raise _conflict(" / ".join(here))
        if m is _GONE:
            out.pop(key, None)
        else:
            out[key] = m
    return out


def split_target(target: str) -> tuple[str, str]:
    """`"arm/forearm.length"` -> `("arm/forearm", "length")`; `"height"` and `".height"` -> `("", "height")`."""
    target = target.strip()
    if "." not in target:
        return "", target
    path, _, param = target.rpartition(".")
    return path.strip("/"), param
