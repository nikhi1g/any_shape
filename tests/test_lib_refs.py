"""lib.refs: every real-world object builds, with ports, at its default size."""
import pytest

from anyshape.api import Definition
from anyshape.lib import refs

DEFS = [v for v in vars(refs).values() if isinstance(v, Definition)]


def test_ten_references_with_sources():
    assert len(DEFS) >= 10
    for d in DEFS:
        assert d.kind == "reference" and d.doc and d.name in refs.SOURCES


@pytest.mark.parametrize("d", DEFS, ids=lambda d: d.name)
def test_reference_builds(d):
    shape, ports = d.fn(**d.resolve({}))
    assert shape.is_valid and shape.volume > 0 and ports


def test_cart_matches_the_customer_model():
    shape, ports = refs.trash_cart_96gal.fn(**refs.trash_cart_96gal.resolve({}))
    bb = shape.bounding_box()
    assert 1000 < bb.size.Z < 1100 and 650 < bb.size.Y < 750 and bb.min.Z == pytest.approx(0, abs=1)
    assert ports["axle"].position.Z == pytest.approx(127)


def test_kerb_lip_is_at_height():
    shape, ports = refs.kerb.fn(**refs.kerb.resolve({"height": 120}))
    assert ports["lip"].position.Z == pytest.approx(120) and shape.bounding_box().max.Z == pytest.approx(120)
