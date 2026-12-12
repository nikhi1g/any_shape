"""`clearance`: the smallest gap between solids that move relative to each other, at the current pose.

Two leaves move relative to each other when a revolute, continuous or slider joint lies between
them: they ride on different links (a link is everything under one moving joint, down to the next,
and what is placed on it with `at=`).
For each pair of links the exact smallest distance is found with few distance calls: candidate
pairs come from boxes grown by the search radius, sorted by their box gap (a lower bound), and the
search stops once that bound passes the best distance found.

Pairs in contact by design are left out: a bearing, a declared `meta["fit"]`, or `meta["contact"]`.
The whole range of motion is the sweep's job (`anyshape sim sweep JOINT`); this is the pose as built.
"""
from __future__ import annotations

from ..model import Finding
from . import geo
from .clash import _setting, fit_of
from .joints import link_of, moving


def _contact(a, b) -> bool:
    return any(geo.is_a(n, "bearing") or n.meta.get("contact") for n in (a, b)) or bool(fit_of(a, b) or fit_of(b, a))


def clearance(design) -> list[Finding]:
    """Smallest exact distance between solids on links that move relative to each other, at the
    current pose, against `settings.check.clearance_min_mm` (0.5 mm); contacts by design excluded."""
    js = moving(design)
    if not js:
        return [Finding("info", "clearance.none", "", "no moving joints: nothing moves relative to anything")]
    link = link_of(design, js)
    nodes, boxes = [], []
    for n in geo.solids(design):
        b = geo.world_box(design, n) if not n.meta.get("keepout") else None  # a zone is no solid
        if b is not None:
            nodes.append(n)
            boxes.append(b)
    search = float(_setting(design, "check.clearance_search_mm", 10.0))
    need = float(_setting(design, "check.clearance_min_mm", 0.5))
    links = [link(n.path) for n in nodes]

    groups: dict = {}
    touching = set()  # link pairs in contact by design somewhere
    for i, j in geo.pairs(boxes, margin=search / 2):
        if links[i] == links[j]:
            continue
        if _contact(nodes[i], nodes[j]):
            touching.add(tuple(sorted((links[i], links[j]))))
            continue
        lb = max(0.0, geo.box_gap(boxes[i], boxes[j]))
        if lb > search:
            continue
        groups.setdefault(tuple(sorted((links[i], links[j]))), []).append((lb, i, j))

    memo: dict = {}
    out: list[Finding] = []
    best_all = None
    for (la, lb_), cands in groups.items():
        cands.sort()
        best = None
        for bound, i, j in cands:
            if best is not None and bound >= best[0]:
                break
            d = geo.distance(design, nodes[i], nodes[j], memo)
            if best is None or d < best[0]:
                best = (d, nodes[i], nodes[j])
        if best is None or best[0] > search:
            continue
        joint = max((la, lb_), key=len)
        if best_all is None or best[0] < best_all[0]:
            best_all = (*best, joint)
        if best[0] < need:
            d, a, b = best
            out.append(Finding(
                "warn", "clearance.tight", joint,
                f"{a.path} and {b.path} move against each other at {joint} with {d:.2f} mm between them",
                round(d, 3), need, "mm",
                hint=f"open the gap by {need - d:.2f} mm (move or trim {a.name} or {b.name}); then "
                     f"`anyshape sim sweep {joint}` for the whole range, or add contact=True to "
                     f"add(\"{b.name}\", ...) if they are meant to touch"))
    if best_all is None:
        left = f"; {len(touching)} link pairs in contact by design left out" if touching else ""
        out.append(Finding("info", "clearance.min", "",
                           f"no solids on different links within {search:g} mm of each other at this pose{left}",
                           None, search, "mm"))
    else:
        d, a, b, joint = best_all
        out.append(Finding("info", "clearance.min", joint,
                           f"smallest gap between moving solids {d:.2f} mm, {a.path} to {b.path}, at this pose "
                           f"({len(js)} joints)", round(d, 3), need, "mm"))
    return out
