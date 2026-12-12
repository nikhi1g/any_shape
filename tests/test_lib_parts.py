"""lib.parts: every model builds a valid solid with its ports, at every table choice."""
import pytest

from anyshape.api import Definition
from anyshape.lib import parts

DEFS = [v for v in vars(parts).values() if isinstance(v, Definition)]


def _cases():
    for d in DEFS:
        choice = next((p for p in d.params if p.choices), None)
        if choice is None:
            yield d, {}
        else:
            for c in choice.choices:
                yield d, {choice.name: c}


def _build(d, given):
    out = d.fn(**d.resolve(given))
    shape, ports = out if isinstance(out, tuple) else (out, {})
    return shape, ports


@pytest.mark.parametrize("d,given", list(_cases()), ids=lambda v: v.name if isinstance(v, Definition) else str(v))
def test_part_builds(d, given):
    assert d.kind == "bought" and d.doc
    shape, ports = _build(d, given)
    assert shape.is_valid and shape.volume > 0, (d.name, given)
    bb = shape.bounding_box()
    assert ports, d.name
    for name, loc in ports.items():  # every port lies on or near the part
        p = loc.position
        for i, (lo, hi) in enumerate(((bb.min.X, bb.max.X), (bb.min.Y, bb.max.Y), (bb.min.Z, bb.max.Z))):
            assert lo - 1e-6 <= (p.X, p.Y, p.Z)[i] <= hi + 1e-6 or name in ("extended", "rail"), (d.name, given, name)


def test_known_dimensions():
    shape, _ = _build(parts.ball_bearing, {"code": "608"})
    bb = shape.bounding_box()
    assert (bb.size.X, bb.size.Z) == pytest.approx((22, 7))
    shape, ports = _build(parts.stepper, {"frame": "17"})
    bb = shape.bounding_box()
    assert bb.size.X == pytest.approx(42.3) and ports["hole1"].position.X == pytest.approx(15.5)
    shape, ports = _build(parts.screw, {"size": "M3", "length": 12})
    assert ports["tip"].position.Z == pytest.approx(-12) and shape.bounding_box().size.X == pytest.approx(5.5)
    shape, _ = _build(parts.nut, {"size": "M3"})
    assert shape.bounding_box().size.Y == pytest.approx(5.5)  # across flats
    shape, ports = _build(parts.board, {"code": "rpi4"})
    assert shape.bounding_box().size.X == pytest.approx(85) and len([k for k in ports if k.startswith("hole")]) == 4
    assert ports["hole2"].position.X - ports["hole1"].position.X == pytest.approx(58)


def test_lipo_size_tracks_energy():
    small, _ = _build(parts.lipo, {"cells": 3, "capacity_mah": 1000})
    big, _ = _build(parts.lipo, {"cells": 6, "capacity_mah": 2000})
    assert big.volume == pytest.approx(4 * small.volume, rel=0.05)  # the lead stubs do not scale


def test_outrunner_rejects_a_bad_stator():
    with pytest.raises(ValueError, match="four digits"):
        _build(parts.outrunner, {"stator": "22"})


@pytest.mark.parametrize("stator", ["1104", "2207", "3508"])
def test_prop_on_its_motor_does_not_overlap(stator):
    motor, mp = _build(parts.outrunner, {"stator": stator})
    prop, _ = _build(parts.propeller, {})
    placed = mp["prop"] * prop
    assert (motor & placed).volume < 1e-6


def test_port_axes():
    from build123d import Plane
    _, ports = _build(parts.gearmotor, {"kind": "tt"})  # review_agent mail: the TT shaft comes out of the side
    z = Plane(ports["shaft"]).z_dir
    assert (z.X, z.Y, z.Z) == pytest.approx((0, 1, 0))
    for code in ("rpi_camera_v3", "rpi_camera_v2", "esp32_cam", "fpv_camera_micro"):
        shape, ports = _build(parts.board, {"code": code})
        assert ports["lens"].position.Z == pytest.approx(shape.bounding_box().max.Z)
    for axis, want in (("+X", (1, 0, 0)), ("-X", (-1, 0, 0)), ("-Y", (0, -1, 0)), ("-Z", (0, 0, -1))):
        z = Plane(parts._ports(p=((0, 0, 0), axis))["p"]).z_dir
        assert (z.X, z.Y, z.Z) == pytest.approx(want)


def _limits():
    from anyshape.lib import refs
    for mod in (parts, refs):
        for d in [v for v in vars(mod).values() if isinstance(v, Definition)]:
            for q in d.params:
                if q.lo is not None and q.hi is not None and not q.choices:
                    for v in (q.lo, q.hi):
                        yield d, {q.name: v}


@pytest.mark.parametrize("d,given", list(_limits()), ids=lambda v: v.name if isinstance(v, Definition) else str(v))
def test_every_model_at_each_limit_builds_or_says_why(d, given):
    # a kernel failure tells a designer nothing; a ValueError names the size that does not fit
    try:
        shape, _ = _build(d, given)
    except ValueError as e:
        assert "must" in str(e), (d.name, given, e)
        return
    assert shape.is_valid and shape.volume > 0, (d.name, given)


@pytest.mark.parametrize("form", parts.FORMS)
def test_an_envelope_form_fills_exactly_its_box(form):
    shape, ports = _build(parts.envelope, {"x": 40, "y": 30, "z": 20, "form": form})
    bb = shape.bounding_box()
    assert (bb.size.X, bb.size.Y, bb.size.Z, bb.min.Z) == pytest.approx((40, 30, 20, 0)) and shape.is_valid
    assert ("lens" in ports) == (form == "camera")


def test_recognisable_shapes_stay_in_their_envelopes():
    # lead mail 04:19: props, packs, cameras and GPS read as what they are
    for g in ({}, {"dia_in": 10, "pitch_in": 4.5, "blades": 2}):
        shape, ports = _build(parts.propeller, g)
        bb = shape.bounding_box()
        assert bb.min.Z >= -1e-6 and bb.max.Z <= ports["top"].position.Z + 1e-6  # blades within the hub height
        assert bb.size.X == pytest.approx(g.get("dia_in", 5) * 25.4, rel=0.05) or bb.size.Y > 0.8 * g.get("dia_in", 5) * 25.4
    shape, ports = _build(parts.board, {"code": "rpi_camera_v3"})
    assert shape.bounding_box().max.Z == pytest.approx(ports["lens"].position.Z)
    shape, _ = _build(parts.board, {"code": "gps_neo_m8n"})
    assert shape.bounding_box().size.Z == pytest.approx(9.6)


def test_range_sensors_have_a_beam_port():
    # review_agent mail 04:28: a check or requirement must find where a range sensor looks
    for code in ("vl53l0x", "vl53l1x", "hc_sr04"):
        shape, ports = _build(parts.board, {"code": code})
        assert ports["beam"].position.Z == pytest.approx(shape.bounding_box().max.Z), code


def test_xt_connectors_are_keyed_and_stand_on_z0():
    for k in ("xt30", "xt60", "xt90"):
        shape, ports = _build(parts.connector, {"kind": k})
        bb = shape.bounding_box()
        x, y, z = parts.CONNECTORS[k]
        assert (bb.min.Z, bb.max.Z) == pytest.approx((0, z)) and shape.volume < 0.98 * x * y * z  # two corners cut
