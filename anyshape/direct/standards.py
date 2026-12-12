"""Hole sizes for metric screws. Pure data; every row names its standard. Values in mm.

Kind of every number here: datasheet (read from the standard's table), except where marked computed.
"""
import math

# ISO 273:1979, clearance holes for bolts and screws: diameter for the fine, medium and coarse
# series, named here close, normal and loose.
CLEARANCE = {
    "M1.6": (1.7, 1.8, 2.0), "M2": (2.2, 2.4, 2.6), "M2.5": (2.7, 2.9, 3.1), "M3": (3.2, 3.4, 3.6),
    "M4": (4.3, 4.5, 4.8), "M5": (5.3, 5.5, 5.8), "M6": (6.4, 6.6, 7.0), "M8": (8.4, 9.0, 10.0),
    "M10": (10.5, 11.0, 12.0), "M12": (13.0, 13.5, 14.5), "M14": (15.0, 15.5, 16.5),
    "M16": (17.0, 17.5, 18.5), "M20": (21.0, 22.0, 24.0), "M24": (25.0, 26.0, 28.0),
}
FITS = ("close", "normal", "loose")

# Counterbore for ISO 4762 socket head cap screws: diameter from DIN 974-1, row 1.
# Depth is computed: head height k max of ISO 4762 (equal to the nominal diameter) plus 0.4 mm so
# the head sits below the surface (the allowance is an estimate).
COUNTERBORE = {
    "M1.6": 3.5, "M2": 4.4, "M2.5": 5.5, "M3": 6.5, "M4": 8.0, "M5": 10.0, "M6": 11.0, "M8": 15.0,
    "M10": 18.0, "M12": 20.0, "M14": 24.0, "M16": 26.0, "M20": 33.0, "M24": 40.0,
}
COUNTERBORE_ALLOWANCE = 0.4

# Countersink, 90 degrees included, for ISO 10642 countersunk socket head screws: head diameter
# dk theoretical max from ISO 10642. M2 and M2.5 from ISO 7046-1 (cross recess, 90 degrees).
COUNTERSINK = {
    "M2": 3.8, "M2.5": 4.7, "M3": 6.72, "M4": 8.96, "M5": 11.2, "M6": 13.44, "M8": 17.92,
    "M10": 22.4, "M12": 26.88, "M14": 30.8, "M16": 33.6, "M20": 40.32,
}

# ISO 261 coarse pitch. Tap drill = nominal diameter minus pitch (computed, the usual rule for
# about 75 percent thread engagement).
PITCH = {
    "M1.6": 0.35, "M2": 0.4, "M2.5": 0.45, "M3": 0.5, "M4": 0.7, "M5": 0.8, "M6": 1.0, "M8": 1.25,
    "M10": 1.5, "M12": 1.75, "M14": 2.0, "M16": 2.0, "M20": 2.5, "M24": 3.0,
}


# A blind tapped hole is drilled deeper than its full thread: by 0.7 x the nominal diameter, room for the
# tap's lead (a common shop rule, an estimate: no page read; docs/research/drawings.md shows 0.5 x, M4 x
# 10/12). The model's flat-bottomed hole runs on to where a 118 degree drill's point ends, (d / 2) /
# tan(59 deg), so a wall or floor check sees the whole tool. A drawing states the full diameter's depth,
# without the point (ASME Y14.5-2009 1.8.10; ISO 15786 thread over drill depth): M4 x 10/12.8, which is
# what draw/part.py's hole note prints.
TAP_RUNOUT = 0.7
DRILL_POINT = 0.5 / math.tan(math.radians(59))  # point length per mm of drill diameter, about 0.3


def tap_drill_depth(size: str, thread: float) -> float:
    """Drill depth of a blind tapped hole whose full thread is `thread` deep."""
    return round(thread + TAP_RUNOUT * nominal(size) + DRILL_POINT * tap_drill(size), 3)


def nominal(size: str) -> float:
    return float(size[1:])


def clearance(size: str, fit: str = "normal") -> float:
    return CLEARANCE[size][FITS.index(fit)]


def tap_drill(size: str) -> float:
    return round(nominal(size) - PITCH[size], 2)


def counterbore(size: str) -> tuple[float, float]:
    """(diameter, depth)."""
    return COUNTERBORE[size], nominal(size) + COUNTERBORE_ALLOWANCE


def countersink(size: str) -> float:
    """Diameter at the surface of a 90 degree countersink."""
    return COUNTERSINK[size]


# Heat-set threaded inserts for printed parts, the common knurled brass kind: (outside diameter,
# length) as modeled by bd_warehouse 0.x HeatSetNut "CNCKitchen" sizes (read 2026-12-12).
# Pilot hole: 4.0 for M3 (datasheet, docs/research/fasteners.md); other sizes outside diameter
# minus 0.6 mm, the same margin (estimate). Default depth: insert length plus 1 mm (estimate).
INSERT = {"M2": (3.6, 3.0), "M2.5": (4.6, 4.0), "M3": (4.6, 5.7), "M4": (6.3, 8.1), "M5": (7.1, 9.5),
          "M6": (8.7, 12.7)}
INSERT_PILOT = {"M3": 4.0}


def insert(size: str) -> tuple[float, float]:
    """(pilot diameter, default depth) for a heat-set insert."""
    od, length = INSERT[size]
    return INSERT_PILOT.get(size, round(od - 0.6, 2)), length + 1.0
