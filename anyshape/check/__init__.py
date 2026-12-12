"""`anyshape check`: every check that can say whether a design works, run in one pass.

`run(design, only=None) -> list[Finding]`, sorted errors first. Each check is `fn(design) ->
list[Finding]` and imported only when needed. Missing checks warn, crashes fail the command,
and neither stops the remaining checks.
"""
from __future__ import annotations

import importlib
import time

from ..model import SEVERITIES, Finding

# name -> "module:function". Order is the order they run in; findings are sorted afterwards.
REGISTRY: dict[str, str] = {
    "build": "anyshape.check.params:build",
    "params": "anyshape.check.params:params",
    "mass": "anyshape.check.mass:mass",
    "requirements": "anyshape.check.requirements:requirements",
    "safety": "anyshape.check.safety:safety",
    "rules": "anyshape.check.rules:rules",
    "joints": "anyshape.check.joints:joints",
    "clash": "anyshape.check.clash:clash",
    "clearance": "anyshape.check.clearance:clearance",
    "budget": "anyshape.bom.checks:budget",
    "sourcing": "anyshape.bom.checks:sourcing",
    "printability": "anyshape.fab.checks:printability",
    "dfm": "anyshape.fab.checks:dfm",
    "mesh": "anyshape.fab.mesh:mesh",
    "stability": "anyshape.sim.checks:stability",
    "electrical": "anyshape.elec.checks:electrical",
    "edge": "anyshape.sim.dynamics:edge",
    "motion": "anyshape.check.motion:motion",
    "strength": "anyshape.check.strength:strength",
}
# Checks too slow for every run: they run only when named (`--only motion`).
ON_REQUEST = frozenset({"motion", "strength"})

_RANK = {s: i for i, s in enumerate(SEVERITIES)}


def names(only=None) -> list[str]:
    """The checks to run: all but the on-request ones, or `only` (a list or a comma string, each
    name once). Unknown names raise."""
    if isinstance(only, str):
        only = only.split(",")
    want = list(dict.fromkeys(s.strip() for s in only or () if s and s.strip()))
    if not want:
        return [n for n in REGISTRY if n not in ON_REQUEST]
    bad = [s for s in want if s not in REGISTRY]
    if bad:
        raise ValueError(f"no check named {', '.join(bad)}; checks are {', '.join(REGISTRY)}")
    return want


def load(name: str):
    """The function behind a check name. Raises ImportError or AttributeError when it is missing."""
    mod, _, fn = REGISTRY[name].partition(":")
    return getattr(importlib.import_module(mod), fn)


def _as_findings(name: str, out) -> list[Finding]:
    if out is None:
        return []
    if isinstance(out, (Finding, dict)):
        out = [out]
    found = []
    for f in out:
        if isinstance(f, dict):
            f = Finding(**f)
        if not isinstance(f, Finding):
            raise TypeError(f"returned {type(f).__name__}, not a Finding")
        found.append(f)
    return found


def sort(findings: list[Finding]) -> list[Finding]:
    """Errors, then warnings, then information; within each, by code and path."""
    return sorted(findings, key=lambda f: (_RANK.get(f.severity, len(_RANK)), f.code, f.path))


def run(design, only=None, timings: dict | None = None) -> list[Finding]:
    """Run the checks on `design` and return their findings, sorted by severity.

    `timings`, when given, receives seconds per check name.
    """
    found: list[Finding] = []
    for name in names(only):
        t0 = time.perf_counter()
        try:
            try:
                fn = load(name)
            except (ImportError, AttributeError) as e:
                found.append(Finding("warn", "check.unavailable", "", f"{name}: unavailable ({e})",
                                     hint=f"check that {REGISTRY[name]} and its dependencies are installed"))
                continue
            found.extend(_as_findings(name, fn(design)))
        except (Exception, SystemExit) as e:  # one broken check must not hide the others
            found.append(Finding("error", "check.crashed", "", f"{name}: {type(e).__name__}: {e}",
                                 hint=f"reproduce with `anyshape check --only {name}`"))
        if timings is not None:
            timings[name] = time.perf_counter() - t0
    return sort(found)


def codes() -> dict[str, dict]:
    """Every finding code a module under anyshape/ can emit, read from its `Finding(severity, "code",
    ...)` calls without importing it: code -> {"severity": "error,warn", "in": "check/clash.py,...",
    "means": what it says and what to do (check/meanings.py)}.
    `check --list` prints them, so an agent can look a code up before it meets one."""
    import re
    from pathlib import Path
    pat = re.compile(r'Finding\(\s*([^,()]+?)\s*,\s*f?["\']([a-z_]+\.[a-z_.{}]+)["\']')
    root = Path(__file__).resolve().parents[1]
    out: dict[str, dict] = {}
    for f in sorted(root.rglob("*.py")):
        for sev, code in pat.findall(f.read_text(encoding="utf-8")):
            row = out.setdefault(code, {"severity": set(), "in": set()})
            lit = re.fullmatch(r'["\']([a-z]+)["\']', sev.strip())  # `"warn" if sure else "info"` varies
            row["severity"].add(lit.group(1) if lit else "varies")
            row["in"].add(f.relative_to(root).as_posix())
    from .meanings import MEANS
    return {c: {**{k: ",".join(sorted(v)) for k, v in r.items()}, "means": MEANS.get(c)}
            for c, r in sorted(out.items())}


__all__ = ["ON_REQUEST", "REGISTRY", "codes", "load", "names", "run", "sort"]
