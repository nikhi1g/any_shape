from anyshape import P, part


@part(material='TPU95A', process='fdm')
def wedge_by_hand(a1_width=P(120, 30, 480, 'mm'), a1_depth=P(40, 10, 160, 'mm'),
                  a1_height=P(2, 0.5, 8, 'mm'), a3_diameter=P(10, 2.5, 40, 'mm'),
                  a3_height=P(60, 15, 240, 'mm')):
    "Promoted from the hand-built shape wedge_by_hand."
    from build123d import (Align, Axis, Box, Cylinder, Plane, Polygon, Pos, extrude, fillet)
    BASE = (Align.CENTER, Align.CENTER, Align.MIN)  # centred in X and Y, sitting on Z = 0
    # a1 box
    body = Box(a1_width, a1_depth, a1_height, align=BASE)
    # a2 wedge
    body = body + Pos(0, 0, a1_height) * extrude(Plane.XZ * Polygon((-60, 0), (60, 0), (-60, 23), align=None), 20, both=True)
    # a3 cylinder
    body = body - Pos(-49, 0, -5) * Cylinder(a3_diameter / 2, a3_height, align=BASE)
    # a4 fillet
    body = fillet(body.edges().filter_by(Axis.Z), radius=3)
    return body

