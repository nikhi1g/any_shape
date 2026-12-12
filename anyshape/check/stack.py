"""Tolerance stack over a chain of dimensions: worst case and root-sum-square.

A chain is a list of (nominal, plus, minus) in mm. A negative nominal is a dimension that
closes the loop the other way (it is subtracted); its plus and minus still belong to the
dimension. plus is the upper deviation and minus the lower one negated, so 20 +0.05/-0 is
(20, 0.05, 0) and a shaft 20 -0.007/-0.020 is (20, -0.007, 0.020). When both are None the
ISO 2768-1 class m (medium) general tolerance for that size is used. The gap is the signed sum
of the nominals.

    stack(parse("10+-0.1, 20+0.05-0, -29.8"))           # the text `calc stack dims=...` reads
    stack_gap(design, [("box", "inner_w"), ("lid", "w")])  # inside @requirement: box minus lid
"""
from __future__ import annotations

import re
from math import isfinite, sqrt

SOURCE_ISO = "ISO 2768-1:1989, Table 1, linear dimensions, tolerance class m (medium)"
SOURCE_METHOD = ("worst case: arithmetic sum of limits; RSS: centred means, half-ranges "
                 "added in quadrature (statistical, assumes independent normal processes)")
SOURCE_LASER = ("Fabcon, Laser cutting tolerances: about +-0.10 mm hole to hole on 3 to 6 mm plate, "
                "https://fabcon.com/articles/?p=544 (read 2026-12-12); services quote +-0.13 mm "
                "(Protocase) to +-0.2 mm (LaserBoost)")
LASER_MM = 0.1
CNC = ("cnc_mill", "cnc_lathe")  # held to ISO 2768-1 by size; a router keeps the process table's value


def iso2768(size, cls="m"):
    """General tolerance (+/- mm) for a linear size under ISO 2768-1, class f, m, c or v."""
    from ..export.pmi import general
    s = abs(size)
    t = general(s, cls)
    if t is None:
        where = ("starts at 0.5 mm" if s < 0.5 else "ends at 4000 mm" if s > 4000 else
                 f"class {cls} gives none at this size")
        raise ValueError(f"ISO 2768-1 {where}; give {size:g} mm a tolerance")
    return t


def iso2768_m(size):
    """General tolerance (+/- mm) for a linear size under ISO 2768-1 class m."""
    return iso2768(size, "m")


def _nm(x: float) -> float:
    """To the nanometre, so 10 + 20 - 29.8 is 0.2 and not 0.1999999999999993; -0.0 is 0."""
    return round(x, 9) + 0.0 if isfinite(x) else x


def stack(chain):
    """Return the gap: nominal, worst-case (min, max), RSS (min, max) and sources."""
    nom = lo = hi = centre = 0.0
    var = 0.0
    defaulted = []
    for i, d in enumerate(chain):
        n, p, m = (tuple(d) + (None, None))[:3]
        if p is None and m is None:
            p = m = iso2768_m(n)
            defaulted.append(i)
        elif p is None or m is None:
            raise ValueError(f"dimension {i + 1}: give both plus and minus, or neither")
        if p + m < 0:
            raise ValueError(f"dimension {i + 1}: the upper limit {n:g}{p:+g} is below the lower {n:g}{-m:+g}")
        sign = 1.0 if n >= 0 else -1.0
        nom += n
        if sign > 0:
            hi += p
            lo += m
        else:
            hi += m
            lo += p
        centre += sign * (p - m) / 2
        var += ((p + m) / 2) ** 2
    half = sqrt(var)
    mid = nom + centre
    return {
        "nominal": _nm(nom),
        "worst_case": (_nm(nom - lo), _nm(nom + hi)),
        "rss": (_nm(mid - half), _nm(mid + half)),
        "iso2768_m_defaults": defaulted,
        "source": SOURCE_METHOD + ("; " + SOURCE_ISO if defaulted else ""),
    }


_NUM = r"(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
_DIM = re.compile(rf"([+-]?{_NUM})(?:(?:\+-|\+/-|±)({_NUM})|([+-]{_NUM})([+-]{_NUM}))?")
_HOW = "write 20, 20+-0.1, 20+0.05-0 or -20 (subtracted), separated by commas"


def parse(dims):
    """A chain from text ("10+-0.1, 20+0.05-0, -29.8"), a number, or a list of numbers and tuples.
    A dimension with no tolerance takes ISO 2768-1 m in `stack`."""
    if isinstance(dims, (int, float)):
        return [(float(dims),)]
    if not isinstance(dims, str):
        return [(float(d),) if isinstance(d, (int, float)) else tuple(d) for d in dims]
    chain = []
    for raw in re.split(r"[,;]", dims):
        t = re.sub(r"\s*(\+/-|\+-|±)\s*", r"\1", raw.strip())
        if not t:
            continue
        if re.search(r"\s", t):
            raise ValueError(f"{raw.strip()!r}: no spaces inside a dimension; {_HOW}")
        m = _DIM.fullmatch(t)
        if m is None:
            one = re.fullmatch(rf"[+-]?{_NUM}[+-]{_NUM}", t)
            raise ValueError(f"{t!r}: " + ("give both deviations (20+0.05-0) or a symmetric one (20+-0.05)"
                                           if one else f"cannot read it; {_HOW}"))
        n, sym, a, b = m.groups()
        n = float(n)
        if sym is not None:
            chain.append((n, float(sym), float(sym)))
        elif a is not None:
            up, low = max(float(a), float(b)), min(float(a), float(b))
            chain.append((n, up, -low))
        else:
            chain.append((n,))
    if not chain:
        raise ValueError(f"no dimensions; {_HOW}")
    for d in chain:
        if not all(isfinite(x) for x in d):
            raise ValueError(f"{d[0]:g}: not a finite number")
    return chain


# -- a stack from a design ---------------------------------------------------------------------
class Gap(tuple):
    """`(ok, message)`, so a requirement may return it as it is. The numbers ride along:
    nominal, worst_case (min, max), rss (min, max), chain [{path, param, label, nominal, plus,
    minus, process, source, kind}], source (the method's)."""

    def __new__(cls, ok: bool, msg: str, **facts):
        g = super().__new__(cls, (ok, msg))
        g.__dict__.update(facts)
        return g


def _one_tolerance(size: float, tol: str, who: str) -> tuple:
    """`(plus, minus)` from "+-0.05", "+0.05-0" or "-0.007-0.020"."""
    try:
        d = parse(f"{abs(size):g}{tol.strip()}")
    except ValueError:
        d = []
    if len(d) != 1 or len(d[0]) != 3:
        raise ValueError(f"{who}: cannot read the tolerance {tol!r}; give +-0.05, +0.05-0 or ISO 2768-1 f")
    return d[0][1], d[0][2]


def process_tolerance(node, size: float) -> tuple:
    """`(plus, minus, source, kind)` for a size on a part: its own `tolerance` metadata (a number,
    "+0.05-0" or an ISO 2768-1 class), else its process (FDM +-0.2, CNC mill and lathe ISO 2768-1 m,
    laser +-0.1, any other from the process table), else ISO 2768-1 m for a made part."""
    # ponytail: one tolerance per process for every size of the part. A laser part's or a board's
    # thickness is the stock's (sheet, FR-4 +-10 %), not the cut's; until sizes carry their own kind
    # (cut, stock, bore), give such a link its tolerance: (path, "t", 0.16).
    path = node.path or "(root)"
    tol = (node.meta or {}).get("tolerance")
    if isinstance(tol, (int, float)) and not isinstance(tol, bool):
        return float(tol), float(tol), f"tolerance stated on {path}", "datasheet"
    if isinstance(tol, str) and tol.strip():
        if "2768" in tol:
            from ..export.pmi import tolerance_class
            cls = tolerance_class(tol)
            t = iso2768(size, cls)
            return t, t, SOURCE_ISO.replace("class m (medium)", f"class {cls}") + f", as {path} states", "datasheet"
        return (*_one_tolerance(size, tol, path), f"tolerance stated on {path}", "datasheet")
    if node.process:
        from ..lib import processes
        key = processes.key(node.process)
        if key in CNC:
            t = iso2768(size)
            return t, t, SOURCE_ISO, "datasheet"
        if key == "laser_cut":
            return LASER_MM, LASER_MM, SOURCE_LASER, "estimate"
        p = processes.get(key)
        f = p["facts"]["tolerance_mm"]
        src = f["source"] + (f", {f['url']}" if f.get("url") else "")
        return float(p["tolerance_mm"]), float(p["tolerance_mm"]), src, f["kind"]
    if node.kind == "made":
        t = iso2768(size)
        return t, t, SOURCE_ISO + " (the general tolerance of a made part, design.md 8)", "datasheet"
    raise ValueError(f"{path} names no process and no tolerance; give one: (path, param, 0.05) "
                     "or tolerance= on the part")


def _signs(sign, n: int) -> list:
    if sign is None:
        return [1] + [-1] * (n - 1)
    if isinstance(sign, (int, float)):
        return [1 if sign >= 0 else -1] * n
    s = [1 if c in ("+", 1) or (isinstance(c, (int, float)) and c > 0) else
         -1 if c in ("-", -1) or (isinstance(c, (int, float)) and c < 0) else None
         for c in (sign.replace(" ", "") if isinstance(sign, str) else sign)]
    if len(s) != n or None in s:
        raise ValueError(f"sign: give one + or - per link ({n}), as '+--' or [1, -1, -1]; got {sign!r}")
    return s


def stack_gap(design, links, sign=None, min_gap: float | None = 0.0, max_gap: float | None = None,
              method: str = "worst_case") -> Gap:
    """The gap a chain of part parameters leaves, each with its part's process tolerance.

    links: `(path, param)` or `(path, param, tol)`, tol a +- number, a (plus, minus) pair or text
    ("+0-0.12"); param may be a number, a size of that part the design keeps no parameter for.
    A link may also be a dimension of no part: a number, or text as `parse` reads it ("7+0-0.12").
    sign: one + or - per link ('+--' or [1, -1, -1]); by default the first adds and the rest
    subtract (a space and what sits in it). The gap holds when its `method` range ("worst_case"
    or "rss") stays at or above `min_gap` and at or below `max_gap` (None: no limit; an
    interference fit is `min_gap=None, max_gap=-0.01`). Returns a `Gap`, `(ok, message)`.
    """
    if method not in ("worst_case", "rss"):
        raise ValueError(f"method is worst_case or rss, not {method!r}")
    links = list(links)
    if not links:
        raise ValueError("stack_gap: give at least one (path, param) link")
    signs = _signs(sign, len(links))
    chain, rows = [], []
    for s, link in zip(signs, links):
        if isinstance(link, (int, float, str)):
            d = parse(link)
            if len(d) != 1:
                raise ValueError(f"{link!r}: one dimension per link")
            n, p, m = d[0] if len(d[0]) == 3 else (d[0][0], None, None)
            src, kind = "given in the requirement", "estimate"
            if p is None:
                p = m = iso2768_m(n)
                src, kind = SOURCE_ISO, "datasheet"
            chain.append((s * n, p, m))
            rows.append({"path": "", "param": "", "label": "", "nominal": s * n, "plus": p,
                         "minus": m, "process": None, "source": src, "kind": kind})
            continue
        path, param, *tol = link
        node = design.node(path)
        if isinstance(param, (int, float)) and not isinstance(param, bool):
            v, label = float(param), node.path or "(root)"
        elif param in node.params:
            v, label = float(node.params[param]), f"{node.path or '(root)'}.{param}"
        else:
            raise KeyError(f"{node.path or '(root)'} has no parameter {param!r}; it has {', '.join(node.params) or 'none'}")
        if tol:
            t = tol[0]
            if isinstance(t, str):
                p, m = _one_tolerance(v, t, label)
            elif isinstance(t, (int, float)):
                p, m = float(t), float(t)
            else:
                p, m = float(t[0]), float(t[1])
            src, kind = "given in the requirement", "estimate"
        else:
            p, m, src, kind = process_tolerance(node, v)
        chain.append((s * v, p, m))
        rows.append({"path": node.path, "param": param, "label": label, "nominal": s * v, "plus": p, "minus": m,
                     "process": node.process, "source": src, "kind": kind})
    g = stack(chain)
    lo, hi = g[method]
    ok = (min_gap is None or lo >= min_gap - 1e-12) and (max_gap is None or hi <= max_gap + 1e-12)
    need = " and ".join(x for x in ((f">= {min_gap:g}" if min_gap is not None else ""),
                                    (f"<= {max_gap:g}" if max_gap is not None else "")) if x)
    terms = " ".join(f"{'+' if r['nominal'] >= 0 else '-'} " + (f"{r['label']} " if r["label"] else "") + f"{abs(r['nominal']):g}"
                     + (f" +-{r['plus']:g}" if r["plus"] == r["minus"] else f" +{r['plus']:g}/-{r['minus']:g}")
                     + f" ({r['kind']})" for r in rows).lstrip("+ ")
    wc, rs = g["worst_case"], g["rss"]
    msg = (f"gap {g['nominal']:.4g} mm, worst case {wc[0]:.4g} to {wc[1]:.4g}, RSS {rs[0]:.4g} to {rs[1]:.4g}"
           + (f"; {method.replace('_', ' ')} must stay {need} mm" if need else "") + f": {terms}")
    return Gap(ok, msg, nominal=g["nominal"], worst_case=wc, rss=rs, chain=rows, source=SOURCE_METHOD)
