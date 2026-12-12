"""Real-world objects a design works with: checked for fit, used in simulation, never made or bought.

Each stands on the ground (Z=0) unless its doc says otherwise. Sizes are nominal; `SOURCES` names
where each came from and whether it is a standard (datasheet) or a typical value (estimate).
"""
from __future__ import annotations

from ..api import P, reference
from .parts import _box, _cyl, _ports, _tube

SOURCES = {
    "paper_towel_roll": ("estimate", "typical US kitchen roll: 11 in sheet width, 5 to 6 in across, 1.6 in core"),
    "trash_cart_96gal": ("estimate", "oh_my_trash/cad/model.py cart(): wheel radius 127 mm sourced, body and handle estimated; ANSI Z245.30 cart class"),
    "kerb": ("estimate", "typical road kerb 100 to 180 mm high; 150 mm default"),
    "sloped_ground": ("estimate", "ground plane; ADA ramps are 1:12 (4.8 degrees) at most"),
    "hand": ("datasheet", "adult hand, 50th percentile: length 190 mm, breadth 85 mm (anthropometric tables after ISO 7250)"),
    "phone": ("estimate", "typical 6.1 in phone, 147 x 72 x 8 mm"),
    "drinks_can": ("datasheet", "US 12 fl oz (355 ml) can, 66 mm diameter, 122 mm tall"),
    "door_frame": ("estimate", "US interior door 32 x 80 in; clear opening about 29.5 in"),
    "person": ("datasheet", "adult envelope, 50th percentile stature 1750 mm, shoulder breadth 450 mm (ISO 7250 tables)"),
    "table": ("estimate", "desk or dining table 750 mm high"),
    "box": ("estimate", "an object of the world given as its envelope in the design"),
    "cylinder": ("estimate", "an object of the world given as its envelope in the design"),
    "butter_stick": ("datasheet", "US quarter pound stick, 113 g; Elgin size 4.75 x 1.25 x 1.25 in (121 x 32 x 32 mm), "
                                  "https://en.wikipedia.org/wiki/Butter#Size_and_shape"),
    "butter_dish": ("estimate", "covered dish for one US stick: base about 190 x 100 mm, lid 165 x 75 x 60 mm, typical listings"),
    "plate": ("estimate", "dinner plate 10.5 in (267 mm) across, 25 mm tall, typical listings"),
    "bowl": ("estimate", "cereal bowl 6 in (152 mm) across, 70 mm tall, typical listings"),
    "mug": ("estimate", "11 fl oz ceramic mug, 82 mm across, 95 mm tall, typical maker specs"),
    "glass": ("estimate", "tumbler, 75 mm across, 120 mm tall, typical listings"),
    "sock": ("estimate", "adult sock lying flat, about 250 x 90 x 15 mm, 40 g"),
    "floor": ("estimate", "a level floor; its top face is Z=0"),
    "laundry_basket": ("estimate", "laundry basket about 600 x 430 x 270 mm, typical listings"),
}


@reference
def paper_towel_roll(d=P(140.0, 60, 250, "mm"), length=P(280.0, 100, 400, "mm"), core_d=P(42.0, 20, 80, "mm")):
    "Kitchen paper towel roll, axis Z, standing on Z=0."
    return _tube(d, core_d, length), _ports(bottom=(0, 0, 0), top=(0, 0, length), axis=(0, 0, length / 2))


# Parts of a reference that turn on their own: name -> [(part, joint kind, centre mm, axis,
# (diameter, width) mm, mass g)], in the reference's own frame. sim/mjcf.py exports each, for a towed
# reference, as a child body on a hinge about `axis` through `centre`: its solid is cut out of the
# reference's mesh, its mass out of the reference's. JOINTED_SOURCES gives each mass its kind.
JOINTED = {
    "trash_cart_96gal": [
        ("wheel_left", "continuous", (0.0, 315.0, 127.0), (0, 1, 0), (254.0, 50.0), 1200.0),
        ("wheel_right", "continuous", (0.0, -315.0, 127.0), (0, 1, 0), (254.0, 50.0), 1200.0),
    ],
}
JOINTED_SOURCES = {
    "trash_cart_96gal": ("estimate", "wheel 1.2 kg: half of a solid HDPE disc 254 x 50 mm (2.4 kg at 0.95 g/cm3, "
                                     "computed), as a moulded hub with spokes is; not weighed"),
}


@reference
def trash_cart_96gal(lid_open=False):
    "96 gallon wheeled cart. X runs from the axle toward the body's back, -X under the body; Z up from the ground."
    from build123d import Plane, Pos, RectangleRounded, loft

    def ring(z, x0, x1, half):
        return Plane((0, 0, z)) * Pos((x0 + x1) / 2, 0) * RectangleRounded(x1 - x0, 2 * half, 45)

    r = 127.0
    body = loft([ring(45, -600, -22, 235), ring(985, -735, 10, 345)])
    body = body - _box(135, 800, 185, (-7.5, 0, 30))  # the axle recess
    lid = _box(790, 730, 45, (-370, 0, 985)) if not lid_open else _box(45, 730, 790, (-790, 0, 985))
    grip = _cyl(28, 500, (80, -250, 1030), axis="Y")
    wheels = _cyl(2 * r, 50, (0, 290, r), axis="Y") + _cyl(2 * r, 50, (0, -340, r), axis="Y")
    axle = _cyl(19, 640, (0, -320, r), axis="Y")
    shape = body + lid + grip + wheels + axle
    return shape, _ports(axle=(0, 0, r), handle=(80, 0, 1030), front_lip=(10, 0, 985), floor=(0, 0, 0))


@reference
def kerb(height=P(150.0, 0, 400, "mm"), depth=P(300.0, 50, 2000, "mm"), width=P(2000.0, 100, 20000, "mm"),
         road=P(1000.0, 50, 20000, "mm")):
    "Road kerb: the road at Z=0 for X<0 (`road` long), the kerb top at `height` for X>0, the lip edge on X=0."
    road_slab = _box(road, width, 10, (-road / 2, 0, -10))
    step = _box(depth, width, height + 10, (depth / 2, 0, -10))
    return road_slab + step, _ports(lip=(0, 0, height), road=(-road / 2, 0, 0), top=(depth / 2, 0, height))


@reference
def sloped_ground(angle_deg=P(5.0, -30, 30, "deg"), length=P(3000.0, 100, 50000, "mm"), width=P(2000.0, 100, 20000, "mm")):
    "Ground rising along +X at `angle_deg`, through the origin. Port `uphill` is the far end."
    import math
    from build123d import Rot
    slab = Rot(0, -angle_deg, 0) * _box(length, width, 10, (0, 0, -10))
    a = math.radians(angle_deg)
    return slab, _ports(origin=(0, 0, 0), uphill=(length / 2 * math.cos(a), 0, length / 2 * math.sin(a)))


@reference
def hand(length=P(190.0, 120, 230, "mm"), breadth=P(85.0, 60, 110, "mm")):
    "Open adult hand, palm down, fingers along +X, wrist at the origin."
    t = 28.0
    palm = _box(length * 0.55, breadth, t, (length * 0.275, 0, 0))
    fingers = _box(length * 0.45, breadth * 0.9, t * 0.7, (length * 0.775, 0, 0))
    thumb = _box(length * 0.3, 22.0, 20.0, (length * 0.3, breadth / 2 + 11.0, 0))
    return palm + fingers + thumb, _ports(wrist=(0, 0, t / 2), grip=(length * 0.4, 0, 0), tip=(length, 0, t * 0.35))


@reference
def phone(x=P(72.0, 50, 100, "mm"), y=P(147.0, 100, 200, "mm"), z=P(8.0, 5, 15, "mm")):
    "Smartphone lying screen up on Z=0."
    return _box(x, y, z), _ports(bottom=(0, 0, 0), screen=(0, 0, z), port=(0, -y / 2, z / 2))


@reference
def drinks_can(d=P(66.0, 40, 100, "mm"), h=P(122.0, 60, 250, "mm")):
    "Drinks can, 355 ml, standing on Z=0."
    return _cyl(d, h), _ports(bottom=(0, 0, 0), top=(0, 0, h))


@reference
def door_frame(clear_width=P(750.0, 500, 2000, "mm"), clear_height=P(2000.0, 1500, 3000, "mm"), jamb=P(114.0, 50, 300, "mm")):
    "Door frame: the clear opening is centred on X=0, through Y, from the floor (Z=0) up."
    t = 40.0
    frame = (_box(t, jamb, clear_height, (-(clear_width + t) / 2, 0, 0)) + _box(t, jamb, clear_height, ((clear_width + t) / 2, 0, 0))
             + _box(clear_width + 2 * t, jamb, t, (0, 0, clear_height)))
    return frame, _ports(floor=(0, 0, 0), head=(0, 0, clear_height))


@reference
def person(stature=P(1750.0, 1000, 2100, "mm"), shoulder=P(450.0, 300, 600, "mm")):
    "Standing adult as a simple envelope: legs, torso, head. Facing +Y, feet on Z=0."
    leg = stature * 0.47
    torso = stature * 0.35
    head = stature * 0.13
    shape = (_box(shoulder * 0.75, 250, leg) + _box(shoulder, 260, torso, (0, 0, leg))
             + _cyl(head * 0.75, head, (0, 0, leg + torso)) )
    return shape, _ports(feet=(0, 0, 0), hand=(shoulder / 2, 0, stature * 0.48), eye=(0, 90, stature * 0.93),
                         top=(0, 0, leg + torso + head))


@reference
def table(x=P(1500.0, 300, 4000, "mm"), y=P(800.0, 300, 2000, "mm"), height=P(750.0, 300, 1200, "mm")):
    "Table on four legs, top surface at `height`."
    top_t, leg = 25.0, 50.0
    shape = _box(x, y, top_t, (0, 0, height - top_t))
    for sx in (-1, 1):
        for sy in (-1, 1):
            shape = shape + _box(leg, leg, height - top_t, (sx * (x / 2 - leg), sy * (y / 2 - leg), 0))
    return shape, _ports(floor=(0, 0, 0), top=(0, 0, height))


@reference
def box(x=P(100.0, 0.1, 1e5, "mm"), y=P(100.0, 0.1, 1e5, "mm"), z=P(100.0, 0.1, 1e5, "mm")):
    "An object of the world as its envelope: a box on Z=0, centred in X and Y. Made by ref(KEY, size=(x, y, z))."
    return _box(x, y, z), _ports(bottom=(0, 0, 0), top=(0, 0, z), center=(0, 0, z / 2))


@reference
def cylinder(d=P(100.0, 0.1, 1e5, "mm"), h=P(100.0, 0.1, 1e5, "mm")):
    "An object of the world as its envelope: a cylinder on Z=0, axis Z. Made by ref(KEY, dia=D, length=H)."
    return _cyl(d, h), _ports(bottom=(0, 0, 0), top=(0, 0, h), center=(0, 0, h / 2))


@reference
def butter_stick(x=P(121.0, 50, 200, "mm"), y=P(32.0, 20, 80, "mm"), z=P(32.0, 20, 80, "mm")):
    "A stick of butter lying on Z=0, long side X."
    return _box(x, y, z), _ports(bottom=(0, 0, 0), top=(0, 0, z))


@reference
def butter_dish(lid=True, x=P(190.0, 120, 300, "mm"), y=P(100.0, 60, 200, "mm")):
    "Covered butter dish on Z=0, long side X: a flat base and, with `lid`, its cover. Port `butter` is the base's top face."
    base_t = 12.0
    shape = _box(x, y, base_t)
    if lid:
        shape = shape + (_box(x - 25, y - 25, 60.0, (0, 0, base_t)) - _box(x - 31, y - 31, 57.0, (0, 0, base_t)))
    return shape, _ports(bottom=(0, 0, 0), butter=(0, 0, base_t), top=(0, 0, base_t + (60.0 if lid else 0.0)))


def _vessel(d, h, wall, floor):
    return _cyl(d, h) - _cyl(d - 2 * wall, h - floor, (0, 0, floor))


@reference
def plate(d=P(267.0, 100, 400, "mm"), h=P(25.0, 8, 60, "mm")):
    "Dinner plate on Z=0, axis Z. Port `food` is the floor of its well."
    return _vessel(d, h, 0.12 * d, 6.0), _ports(bottom=(0, 0, 0), food=(0, 0, 6.0), top=(0, 0, h))


@reference
def bowl(d=P(152.0, 60, 400, "mm"), h=P(70.0, 20, 200, "mm")):
    "Bowl on Z=0, axis Z, as a straight-walled vessel. Port `food` is its inside floor."
    return _vessel(d, h, 5.0, 8.0), _ports(bottom=(0, 0, 0), food=(0, 0, 8.0), top=(0, 0, h))


@reference
def mug(d=P(82.0, 50, 150, "mm"), h=P(95.0, 50, 200, "mm")):
    "Mug on Z=0, axis Z, handle on +X. Port `handle` is where a hand or gripper closes."
    body = _vessel(d, h, 4.0, 6.0)
    grip = _box(14.0, 12.0, h * 0.6, (d / 2 + 5.0, 0, h * 0.2))
    return body + grip, _ports(bottom=(0, 0, 0), top=(0, 0, h), handle=((d / 2 + 12.0, 0, h * 0.5), "+X"))


@reference
def glass(d=P(75.0, 40, 120, "mm"), h=P(120.0, 50, 250, "mm")):
    "Drinking glass on Z=0, axis Z."
    return _vessel(d, h, 2.5, 8.0), _ports(bottom=(0, 0, 0), top=(0, 0, h))


@reference
def sock(x=P(250.0, 100, 400, "mm"), y=P(90.0, 50, 150, "mm"), z=P(15.0, 3, 60, "mm")):
    "A sock lying flat on Z=0, toe toward +X: a soft envelope. Port `grip` is where a gripper pinches it."
    from build123d import Plane, RectangleRounded, extrude
    body = extrude(Plane.XY * RectangleRounded(x, y, min(x, y) * 0.45), z)
    return body, _ports(bottom=(0, 0, 0), grip=(0, 0, z), top=(0, 0, z))


@reference
def floor(x=P(3000.0, 100, 50000, "mm"), y=P(3000.0, 100, 50000, "mm")):
    "A level floor: a 10 mm slab whose top face is Z=0, centred on the origin."
    return _box(x, y, 10.0, (0, 0, -10.0)), _ports(origin=(0, 0, 0))


@reference
def laundry_basket(x=P(600.0, 300, 1000, "mm"), y=P(430.0, 200, 800, "mm"), h=P(270.0, 100, 600, "mm")):
    "Open laundry basket on Z=0, 5 mm walls. Port `inside` is its inside floor."
    shape = _box(x, y, h) - _box(x - 10.0, y - 10.0, h - 5.0, (0, 0, 5.0))
    return shape, _ports(bottom=(0, 0, 0), inside=(0, 0, 5.0), top=(0, 0, h))
