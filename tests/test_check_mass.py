"""`mass`: a stated mass its solid and material cannot have is a warning; a hollow part says so."""
from types import SimpleNamespace

from anyshape.check.mass import mass
from anyshape.model import Node


def found(doc, grams, cm3, n=1, **meta):
    root = Node("", "root", "assembly")
    root.children = [Node(f"p{i}", f"p{i}", "bought", definition="design:thing", doc=doc, shape_key="k",
                          meta={"mass_g": grams, **meta}, props={"volume_mm3": cm3 * 1000}) for i in range(n)]
    return mass(SimpleNamespace(root=root))


def test_a_cast_iron_plate_too_light_for_its_solid_is_one_warning_for_its_copies():
    f, = found("2.5 lb cast iron plate.", 1134.0, 417.0, n=4)
    assert (f.severity, f.code, f.value, f.limit) == ("warn", "mass.density", 2.72, 7.2)
    assert "4 of them" in f.msg and "157.5 cm3" in f.hint and "3002 g" in f.hint and "solid=False" in f.hint


def test_a_hollow_part_says_so_and_still_cannot_outweigh_its_material():
    assert not found("2.5 lb cast iron plate.", 1134.0, 417.0, solid=False)
    f, = found("Steel box.", 5000.0, 100.0, solid=False)
    assert "solid=False" not in f.hint


def test_a_plausible_mass_and_a_part_of_no_or_two_materials_are_not_judged():
    assert not found("3/4 in oak dowel.", 80.2, 106.4)
    assert not found("Camera module.", 5.0, 400.0)
    assert not found("Steel hub in a rubber tire.", 5.0, 400.0)
