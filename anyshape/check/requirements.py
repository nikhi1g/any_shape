"""`requirements`: run each `@requirement` the design states and say whether it holds.

A requirement returns True or None (pass), False or a string (fail), `(ok, message)`, or one or
more Findings, as `anyshape.api.requirement` documents. An exception is an error, never a pass.
"""
from __future__ import annotations

import re
import threading
import traceback

from ..model import Finding

# A message that marks one of its numbers as an estimate: `(estimate)`, `estimated` or `(E)`.
_ESTIMATE = re.compile(r"\bestimated?\b|\(E\)")


def _kind(msg: str) -> str:
    """The weakest kind a requirement's own message admits: a result that rests on an estimate is an
    estimate, whatever arithmetic carried it."""
    return "estimate" if _ESTIMATE.search(msg) else "computed"


def _where(exc: BaseException) -> str:
    frames = traceback.extract_tb(exc.__traceback__)
    user = [f for f in frames if "/anyshape/check/" not in f.filename] or frames
    if not user:
        return ""
    f = user[-1]
    return f" ({f.filename.rsplit('/', 1)[-1]}:{f.lineno})"


def _one(req) -> tuple:
    fn = getattr(req, "fn", req)
    name = getattr(req, "name", None) or getattr(fn, "__name__", "requirement")
    doc = getattr(req, "doc", "") or ""
    return fn, name, doc


def _judge(name: str, doc: str, out) -> list[Finding]:
    what = doc.splitlines()[0] if doc else ""
    said = f"{name}: {what}" if what else name
    if out is None or out is True:
        return [Finding("info", "requirement.ok", "", said)]
    if out is False:
        return [Finding("error", "requirement.fail", "", said,
                        hint=f"change the design until {name} holds")]
    if isinstance(out, str):
        return [Finding("error", "requirement.fail", "", f"{name}: {out}" if out else said, kind=_kind(out),
                        hint=f"change the design until {name} holds")]
    if isinstance(out, Finding):
        return [out]
    if isinstance(out, tuple) and len(out) == 2 and not isinstance(out[0], Finding):
        ok, msg = out[0] is None or bool(out[0]), str(out[1] or "")
        said = f"{name}: {msg}" if msg else said
        if ok:
            return [Finding("info", "requirement.ok", "", said, kind=_kind(msg))]
        return [Finding("error", "requirement.fail", "", said, kind=_kind(msg),
                        hint=f"change the design until {name} holds")]
    if hasattr(out, "__iter__") and not isinstance(out, (dict, bytes)):
        out = list(out)
    if isinstance(out, list) and all(isinstance(f, Finding) for f in out):
        if not out:
            return [Finding("info", "requirement.ok", "", said)]
        return list(out)
    if type(out).__name__ == "bool_":  # a numpy comparison
        return _judge(name, doc, bool(out))
    return [Finding("error", "requirement.error", "",
                    f"{name}: returned {type(out).__name__}, which is neither pass nor fail",
                    hint="return True, False, a message, (ok, message) or Findings")]


def _setting(design, key: str, default):
    p = getattr(design, "project", None)
    return p.setting(key, default) if p is not None and hasattr(p, "setting") else default


LIMIT_S = 30.0
# A thread cannot be stopped from outside, so a requirement that ran out of time runs on. This bounds
# how many may do so at once in a long-lived process; past it, a requirement is not started.
MAX_HUNG = 8
_HUNG: list = []
_LOCK = threading.Lock()


def _hung() -> int:
    """How many requirements that ran out of time are still running."""
    with _LOCK:
        _HUNG[:] = [t for t in _HUNG if t.is_alive()]
        return len(_HUNG)


def _limit(raw):
    """(seconds, what was wrong): `inf` is no limit (None); anything that is not a number above 0
    falls back to the default and is named, so a bad setting never stops the requirements running."""
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return LIMIT_S, repr(raw)
    if v == float("inf"):
        return None, ""
    if not v > 0:  # zero, negative or nan
        return LIMIT_S, repr(raw)
    return v, ""


def _run(fn, design, limit: float | None):
    """Runs `fn(design)` in a daemon thread for at most `limit` seconds. Returns (done, value,
    error). A hung requirement is left behind as a daemon, so it never blocks exit."""
    box: list = []

    def go():
        try:
            out = fn(design)
            if hasattr(out, "__iter__") and not isinstance(out, (str, dict, bytes, tuple, list)):
                out = list(out)  # a generator runs here, under the limit
            box.append((out, None))
        except BaseException as e:  # any other exit would leave the box empty and read as time running out
            box.append((None, e))

    t = threading.Thread(target=go, name="requirement", daemon=True)
    t.start()
    t.join(limit)
    if not box:
        with _LOCK:
            _HUNG.append(t)
        return False, None, None
    return True, box[0][0], box[0][1]


def requirements(design) -> list[Finding]:
    """Runs each `@requirement` the design states, each within `check.requirement_s` seconds
    (default 30): True or None holds; False, a message, an exception or the time running out
    fails it, as an error."""
    out: list[Finding] = []
    limit, bad = _limit(_setting(design, "check.requirement_s", LIMIT_S))
    if bad and design.requirements:
        out.append(Finding("warn", "requirement.limit", "",
                           f"check.requirement_s is {bad}, not a number of seconds above 0: {LIMIT_S:g} s used",
                           hint="set check.requirement_s to seconds, or to inf for no limit"))
    for req in design.requirements:
        fn, name, doc = _one(req)
        if _hung() >= MAX_HUNG:
            out.append(Finding("error", "requirement.timeout", "",
                               f"{name}: not run: {MAX_HUNG} requirements that ran out of time are still running",
                               hint="fix the requirements that hang, then restart anyshape"))
            continue
        done, val, e = _run(fn, design, limit)
        if not done:
            out.append(Finding("error", "requirement.timeout", "",
                               f"{name}: did not finish within {limit:g} s",
                               hint=f"make {name} faster, or raise check.requirement_s"))
            continue
        if e is None:
            try:
                out.extend(_judge(name, doc, val))
            except (Exception, SystemExit) as e2:
                e = e2
            else:
                continue
        out.append(Finding("error", "requirement.error", "",
                           f"{name}: raised {type(e).__name__}: {e}{_where(e)}",
                           hint=f"fix {name} so it can run; until then it is not met"))
    return out
