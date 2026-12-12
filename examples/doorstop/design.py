"""doorstop: one printed wedge that holds a door open on a hard floor.

The thin end slides under the door. The door's bottom edge lands on the slope where the slope's
height equals the gap under the door, and the closing door pushes the wedge into the floor.
Printed in TPU 95A, a flexible filament, so it grips the floor and does not mark it.
"""
import math

from anyshape import P, part, requirement
from anyshape.model import Finding

# The world this wedge works in. Each number is an estimate, stated as one.
GAP_MM = (6.0, 19.0)  # gap under an interior door: 1/4 in to 3/4 in (estimate: common undercuts)
MU_FLOOR = 0.4  # static friction, TPU 95A on dry smooth tile or sealed wood (estimate, not measured;
#                 the test is ASTM D1894). Low end of soft polyurethane on hard floors.
SAFETY = 1.5  # on friction: dust, wax and wear lower it


@part(material="TPU95A", process="fdm", color="#57606a")
def wedge(length=P(120.0, 60, 250, "mm"), width=P(40.0, 20, 120, "mm"),
          heel=P(25.0, 8, 60, "mm", "height at the back end"),
          tip=P(2.0, 0.8, 10, "mm", "height at the thin end"),
          hole=P(10.0, 0, 30, "mm", "hanging hole near the heel; 0 for none"),
          corner=P(3.0, 0, 10, "mm", "radius of the four upright corners")):
    "A wedge on Z=0, thin end at -X, heel at +X, centred in X and Y."
    from build123d import Axis, BuildPart, BuildSketch, Cylinder, Locations, Mode, Plane, Polygon, Pos, extrude, fillet
    with BuildPart() as p:
        with BuildSketch(Plane.XZ):
            Polygon((-length / 2, 0), (length / 2, 0), (length / 2, heel), (-length / 2, tip), align=None)
        extrude(amount=width / 2, both=True)
        if corner > 0:
            fillet(p.edges().filter_by(Axis.Z), radius=min(corner, width / 4))
        if hole > 0:
            with Locations((length / 2 - hole / 2 - 6, 0, 0)):
                Cylinder(hole / 2, heel * 3, mode=Mode.SUBTRACT)
    return p.part, {"tip": Pos(-length / 2, 0, tip), "heel": Pos(length / 2, 0, heel), "floor": Pos(0, 0, 0)}


main = wedge  # the project's root is design:main


def _p(design):
    """Length, heel and tip measured on the built wedge, so the requirements hold for any variant
    (the coded wedge, the hand-built one, or a swap)."""
    from build123d import Box, Pos
    shape = design.shape(design.root)
    bb = shape.bounding_box()
    def height_at(x):
        probe = Pos(x, (bb.min.Y + bb.max.Y) / 2, (bb.min.Z + bb.max.Z) / 2) * Box(0.5, 2, bb.size.Z + 2)
        return (shape & probe).bounding_box().max.Z - bb.min.Z
    ends = sorted([height_at(bb.min.X + 0.25), height_at(bb.max.X - 0.25)])
    return {"length": bb.size.X, "tip": ends[0], "heel": ends[1]}


def _result(name, ok, msg, value, limit, unit, kind):
    """A requirement's verdict with its number, limit and kind, so the report can show them."""
    return Finding("info" if ok else "error", "requirement.ok" if ok else "requirement.fail", "",
                   f"{name}: {msg}", value=round(value, 3), limit=round(limit, 3), unit=unit, kind=kind,
                   hint="" if ok else f"change the wedge until {name} holds")


@requirement
def self_locking(design):
    "The door cannot push it along the floor: slope tangent at most floor friction over 1.5."
    p = _p(design)
    tan_a = (p["heel"] - p["tip"]) / p["length"]
    limit = MU_FLOOR / SAFETY
    return _result("self_locking", tan_a <= limit,
                   f"slope {math.degrees(math.atan(tan_a)):.1f} deg; limit is friction {MU_FLOOR} (estimate) / {SAFETY}",
                   tan_a, limit, "", "estimate")


@requirement
def fits_every_gap(design):
    "The thin end goes under the smallest door gap and the heel stands above the largest."
    p = _p(design)
    lo, hi = GAP_MM
    under, over = lo - 2 - p["tip"], p["heel"] - (hi + 4)
    return _result("fits_every_gap", under >= 0 and over >= 0,
                   f"tip {p['tip']:.1f} mm, heel {p['heel']:.1f} mm for gaps {lo:.0f} to {hi:.0f} mm (estimate); "
                   "value is the smaller margin", min(under, over), 0.0, "mm", "estimate")


@requirement
def door_lands_on_slope(design):
    "For every gap the door's edge meets the slope at least 15 mm from either end."
    p = _p(design)
    xs = [(g - p["tip"]) / (p["heel"] - p["tip"]) * p["length"] for g in GAP_MM]
    margin = min(xs[0], p["length"] - xs[1])
    return _result("door_lands_on_slope", margin >= 15,
                   f"contact {xs[0]:.0f} mm to {xs[1]:.0f} mm from the thin end of {p['length']:.0f} mm",
                   margin, 15.0, "mm", "estimate")
