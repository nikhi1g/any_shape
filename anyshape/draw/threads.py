"""ISO 6410-1 simplified representation of an internal (tapped) thread.

End-on: a full circle at the minor diameter (thick) and a three-quarter circle at
the major diameter (thin), its gap in the upper right quadrant.
In section: thin lines at the major diameter, thick lines at the minor diameter, and a thick
line across the major diameter where the full thread ends (ISO 6410-1 clause 6).
Hidden: the same lines dashed.

Metric coarse minor diameter: D1 = D - 1.082532 P (ISO 724 basic profile, 5/8 H * 2).

`end_view` and `section_view` give SVG path data; `end_on` and `side` draw into a display list
(`dl.Sheet`, +Y up, angles counter-clockwise), which is what the part sheet uses.
"""
import math

GAP = (0.0, 90.0)  # the open quarter of the thin end-on arc, sheet degrees: upper right


def minor_diameter(d, pitch):
    return d - 1.082532 * pitch


def _circle(cx, cy, r):
    return (f"M{cx + r:.4f},{cy:.4f} A{r:.4f},{r:.4f} 0 1,0 {cx - r:.4f},{cy:.4f} "
            f"A{r:.4f},{r:.4f} 0 1,0 {cx + r:.4f},{cy:.4f} Z")


def end_view(cx, cy, d, pitch):
    """(thick, thin): thick full circle at the minor diameter, thin 3/4 arc at the major.
    SVG y points down; the arc runs from 0 deg (right) round through the bottom to 90 deg (top),
    leaving the upper right quadrant open."""
    r_min, r_maj = minor_diameter(d, pitch) / 2, d / 2
    thin = (f"M{cx + r_maj:.4f},{cy:.4f} "
            f"A{r_maj:.4f},{r_maj:.4f} 0 1,1 {cx:.4f},{cy - r_maj:.4f}")
    return _circle(cx, cy, r_min), thin


def section_view(x0, x1, cy, d, pitch):
    """(thick, thin) along a hole axis from x0 to x1 at height cy (axis horizontal)."""
    r_min, r_maj = minor_diameter(d, pitch) / 2, d / 2
    line = lambda r: f"M{x0:.4f},{cy - r:.4f} L{x1:.4f},{cy - r:.4f} M{x0:.4f},{cy + r:.4f} L{x1:.4f},{cy + r:.4f}"  # noqa: E731
    return line(r_min), line(r_maj)


def end_on(sh, c, d, pitch, s, hidden=False):
    """The end-on symbol at sheet point `c`, view scale `s`: thick minor circle, thin 3/4 major arc
    open in the upper right. Seen through material (`hidden`), both dashed."""
    r_min, r_maj = s * minor_diameter(d, pitch) / 2, s * d / 2
    sh.arc(*c, r_min, 0.0, 360.0, "hidden" if hidden else "visible")
    sh.arc(*c, r_maj, GAP[1], 360.0 + GAP[0], "hidden" if hidden else "thin")


def side(sh, p0, p1, d, pitch, s, end=True, hidden=False, minor=True):
    """The thread seen from the side, from the open face `p0` to the end of the full thread `p1`
    (sheet points on the hole axis): thin lines at the major diameter, thick at the minor, and
    with `end` the thick thread limit across the major diameter at `p1`. `minor=False` leaves the
    minor lines to the geometry when it already draws the drill there."""
    L = math.dist(p0, p1)
    if L < 1e-9:
        return
    nx, ny = -(p1[1] - p0[1]) / L, (p1[0] - p0[0]) / L
    r_min, r_maj = s * minor_diameter(d, pitch) / 2, s * d / 2
    radii = [(r_maj, "hidden" if hidden else "thin")] + ([(r_min, "hidden" if hidden else "visible")] if minor else [])
    for r, layer in radii:
        for k in (-1, 1):
            sh.line(p0[0] + k * r * nx, p0[1] + k * r * ny, p1[0] + k * r * nx, p1[1] + k * r * ny, layer)
    if end:
        sh.line(p1[0] - r_maj * nx, p1[1] - r_maj * ny, p1[0] + r_maj * nx, p1[1] + r_maj * ny,
                "hidden" if hidden else "visible")
