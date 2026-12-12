"""`joints`: limits that make sense, the count of degrees of freedom, and an actuator for every
driven joint.

A joint is driven when it states an actuator (`effort` or `velocity`, see `anyshape.api.Joint`) or
`meta["driven"]`. Its actuator is a leaf that is a motor, servo, stepper or actuator (by
`meta["actuator"]` or by name): first one whose `meta["drives"]` names the joint, else an unclaimed
one on the link the joint moves, else one on the link it moves against (what it is placed on). Each actuator drives as many joints as its `qty`, so a
400 joint arm with one motor fails 399 times, and one line of six servos (`qty=6`) drives six.

A follower joint (`Assembly.couple`, `Node.joint["leader"]`) moves with its leader: it needs no
actuator and adds no degree of freedom.
"""
from __future__ import annotations

from collections import deque

from ..model import Finding
from . import geo

MOVING = ("revolute", "continuous", "slider", "cylindrical", "planar", "ball")
# The unit of each value a joint has, in order; its degrees of freedom are how many there are.
UNITS = {"revolute": ("deg",), "continuous": ("deg",), "slider": ("mm",), "cylindrical": ("deg", "mm"),
         "planar": ("mm", "mm", "deg"), "ball": ("deg", "deg", "deg")}


def dof_of(node) -> int:
    """Degrees of freedom a joint adds: 0 for a follower or a fixed joint, else one per value."""
    j = node.joint or {}
    return 0 if j.get("leader") else len(UNITS.get(j.get("kind"), ()))


def moving(design) -> list:
    return [n for n in design.walk() if n.path and n.joint and n.joint.get("kind") in MOVING]


def is_driven(node) -> bool:
    j = node.joint or {}
    if j.get("leader"):
        return False  # a follower moves with its leader
    if node.meta.get("driven") is not None:
        return bool(node.meta["driven"])
    return j.get("effort") is not None or j.get("velocity") is not None


def _num(v) -> str:
    if isinstance(v, (list, tuple)):
        return "/".join(_num(x) for x in v)
    return f"{v:g}" if isinstance(v, (int, float)) else str(v)


def _names(v) -> list[str]:
    """The joint names in a `drives` value: one string or a list of them; anything else names none."""
    items = [v] if isinstance(v, str) else list(v) if isinstance(v, (list, tuple, set)) else []
    return [x.strip("/") for x in items if isinstance(x, str) and x.strip("/")]


def _number(v):
    """A limit as a float, None when absent; raises ValueError when it is not a number."""
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(v)
    return float(v)


def _match(cands: list, cap: dict) -> list:
    """Most slots served: slot i may take one unit of any actuator in `cands[i]`, actuator a has
    `cap[a]` units. Augmenting paths (breadth first), so a guess never strands a joint that had
    only one choice. Returns the actuator each slot got, or None."""
    got: list = [None] * len(cands)
    holders: dict = {a: [] for a in cap}
    for s0 in range(len(cands)):
        via, came, seen, queue, end = {}, {}, set(), deque([s0]), None
        done = {s0}
        while queue and end is None:
            u = queue.popleft()
            for a in cands[u]:
                if a in seen:
                    continue
                seen.add(a)
                via[a] = u
                if len(holders[a]) < cap[a]:
                    end = a
                    break
                for v in holders[a]:
                    if v not in done:
                        done.add(v)
                        came[v] = a
                        queue.append(v)
        a = end
        while a is not None:  # shift each slot on the path to the next actuator
            u = via[a]
            old = got[u]
            got[u] = a
            holders[a].append(u)
            if old is not None:
                holders[old].remove(u)
            a = None if u == s0 else came[u]
    return got


def _parent(path: str) -> str:
    return path.rpartition("/")[0]


def link_of(design, js) -> callable:
    """`link(path)`: the moving joint in `js` a node rides on, "" for the base. It follows the tree
    and `meta["on"]`, so a part written as a sibling placed on a moving sibling rides with it."""
    roots = {n.path for n in js}
    index = getattr(design, "_index", None) or {n.path: n for n in design.walk()}
    memo: dict = {}

    def link(path: str) -> str:
        trail, p = [], path
        while p and p not in roots and p not in memo:
            trail.append(p)
            n = index.get(p)
            on = str((n.meta.get("on") if n is not None else "") or "").strip("/")
            p = on if on and on not in trail else _parent(p)
        got = memo.get(p, p)
        for t in trail:
            memo[t] = got
        return got
    return link


def _limits(n) -> list[Finding]:
    j = n.joint
    kind = j["kind"]
    if kind == "continuous":
        return []
    try:
        if kind not in ("revolute", "slider"):
            return _multi_limits(n)
        lo, hi = _number(j.get("lo")), _number(j.get("hi"))
    except (TypeError, ValueError):
        return [Finding("error", "joints.limits", n.path, f"{kind} joint limits {j.get('lo')!r} to {j.get('hi')!r} "
                        "are not numbers", hint=f"give numbers, as {kind}(-90, 90)")]
    unit = UNITS[kind][0]
    if lo is None or hi is None:
        return [Finding("error", "joints.limits", n.path, f"{kind} joint without {'lo' if lo is None else 'hi'}",
                        hint=f"give both limits, as {kind}(lo, hi), or use continuous() for a wheel")]
    if lo >= hi:
        return [Finding("error", "joints.limits", n.path, f"{kind} joint lo {lo:g} is not below hi {hi:g} {unit}",
                        lo, hi, unit, hint=f"swap them: {kind}({min(lo, hi):g}, {max(lo, hi):g})"
                        if lo != hi else "a joint that cannot move is fixed(); give it a range or fix it")]
    if kind == "revolute" and hi - lo > 360:
        return [Finding("warn", "joints.limits", n.path, f"revolute range {hi - lo:g} deg is more than a turn",
                        hi - lo, 360.0, "deg", hint="use continuous() if it really spins without end")]
    return []


def _multi_limits(n) -> list[Finding]:
    """Per value of a cylindrical, planar or ball joint: None is no limit; lo above hi is wrong."""
    j, kind = n.joint, n.joint["kind"]
    units = UNITS[kind]

    def seq(v):
        return list(v) if isinstance(v, (list, tuple)) else [v] * len(units)

    lo, hi = [_number(v) for v in seq(j.get("lo"))], [_number(v) for v in seq(j.get("hi"))]
    if len(lo) != len(units) or len(hi) != len(units):
        return [Finding("error", "joints.limits", n.path,
                        f"{kind} joint has {len(units)} values ({', '.join(units)}) but limits {lo} to {hi}",
                        hint=f"give lo and hi as {len(units)} numbers each, None for no limit")]
    out = []
    for i, (a, b, u) in enumerate(zip(lo, hi, units)):
        if a is not None and b is not None and a > b:
            out.append(Finding("error", "joints.limits", n.path,
                               f"{kind} joint value {i + 1} lo {a:g} is above hi {b:g} {u}", a, b, u,
                               hint=f"swap value {i + 1}'s limits: lo {b:g}, hi {a:g}"))
    return out


def joints(design) -> list[Finding]:
    """Limits of every moving joint, its degrees of freedom (followers excluded), and an actuator
    for each driven joint: one its `drives` names, else one on either link of the joint."""
    out = [f for f in design.findings if f.code.startswith("joint.")]  # the evaluator's clamped poses
    js = moving(design)
    for n in js:
        out.extend(_limits(n))

    actuators = [n for n in design.leaves(("made", "bought")) if geo.is_a(n, "actuator")]
    left = {a.path: max(1, int(a.qty or 1)) for a in actuators}  # joints each can still drive
    driven = [n for n in js if is_driven(n)]
    followers = [n for n in js if n.joint.get("leader")]

    need = {n.path: dof_of(n) for n in driven}  # one actuator per value a driven joint has

    def take(n, cands) -> bool:
        """Claim actuators for joint `n` from `cands`; True once it has all it needs."""
        for a in cands:
            while need[n.path] and left[a.path] > 0:
                left[a.path] -= 1
                need[n.path] -= 1
        return not need[n.path]

    named = {}
    for a in actuators:
        for t in _names(a.meta.get("drives")):
            named.setdefault(t, []).append(a)
    pending = []
    for n in driven:  # explicit claims first, so a guess cannot steal a named motor
        if not take(n, named.get(n.path, []) + named.get(n.name, [])):
            pending.append(n)
    link = link_of(design, js)
    by_link: dict = {}
    for a in actuators:
        if left[a.path] > 0:
            by_link.setdefault(link(a.path), []).append(a.path)

    def cands(n) -> list:  # on the link the joint moves, then on the link it moves against
        on = str(n.meta.get("on") or "").strip("/")
        return by_link.get(n.path, []) + by_link.get(link(on or _parent(n.path)), [])

    slots = [n for n in pending for _ in range(need[n.path])]
    got = _match([cands(n) for n in slots], left)
    for i, n in enumerate(slots):
        need[n.path] -= got[i] is not None
    for n in pending:
        if not need[n.path]:
            continue
        j = n.joint
        what = ", ".join(f"{k} {_num(j[k])}" for k in ("effort", "velocity") if j.get(k) is not None)
        short = need[n.path]
        lack = ("has no motor, servo or actuator" if short == dof_of(n) else
                f"has {dof_of(n) - short} of the {dof_of(n)} actuators its values need")
        out.append(Finding(
            "error", "joints.no_actuator", n.path,
            f"driven {j['kind']} joint{' (' + what + ')' if what else ''} {lack}",
            hint=f"add a motor inside {n.path} or beside it in {_parent(n.path) or 'the root'}, "
                 f"or give the one that drives it drives=\"{n.path}\" in its add(...) or buy(...), "
                 f"or make the joint passive by dropping effort and velocity"))

    free = [n for n in js if not n.joint.get("leader")]
    dof = sum(dof_of(n) for n in free)
    kinds = {k: sum(n.joint["kind"] == k for n in free) for k in MOVING}
    split = ", ".join(f"{v} {k}" for k, v in kinds.items() if v)
    coupled = f"; {len(followers)} coupled to a leader" if followers else ""
    out.append(Finding("info", "joints.dof", "",
                       f"{dof} degrees of freedom" + (f" in {len(free)} joints: {split}; {len(driven)} driven, "
                                                     f"{len(free) - len(driven)} passive" if free else "")
                       + coupled, float(dof), unit="dof"))
    return out
