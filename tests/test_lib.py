"""lib: materials, processes, catalog stand-ins."""
import pytest

from anyshape.api import Definition
from anyshape.lib import catalog, materials, processes
from anyshape.model import FACT_KINDS

REQUIRED = ["PLA", "PETG", "ABS", "ASA", "TPU 95A", "PA12", "PC", "resin", "6061-T6", "7075-T6", "5052",
            "mild steel", "304", "316", "brass", "copper", "titanium grade 5", "acrylic",
            "polycarbonate sheet", "POM", "HDPE", "plywood", "MDF", "carbon fibre plate", "FR4"]


@pytest.mark.parametrize("name", REQUIRED)
def test_every_required_material_has_sourced_numbers(name):
    m = materials.get(name)
    for k in materials.NUMBERS:
        assert isinstance(m[k], (int, float)) and m[k] > 0, (name, k)
        f = m["facts"][k]
        assert f["kind"] in FACT_KINDS and f["source"], (name, k)
    assert m["processes"] and all(processes.key(p) for p in m["processes"])
    assert m["yield_mpa"] <= m["ultimate_mpa"]
    assert 0 < m["poisson"] < 0.5


def test_material_sanity_against_physics():
    # Density ordering every engineer knows; catches a unit slip (kg/m3 vs g/cm3).
    d = {k: materials.get(k)["density_g_cm3"] for k in ("HDPE", "PLA", "6061", "ti_grade5", "304", "copper")}
    assert d["HDPE"] < 1 < d["PLA"] < d["6061"] < d["ti_grade5"] < d["304"] < d["copper"]
    assert materials.get("steel")["modulus_mpa"] == pytest.approx(200000, rel=0.05)
    assert materials.density_g_mm3("6061-T6") == pytest.approx(0.0027)


def test_material_keys_and_errors():
    assert materials.key("tpu95a") == materials.key("TPU 95A") == "TPU95A"
    assert materials.key("Aluminium 6061-T6") == "6061-T6"
    assert materials.key("delrin") == "POM"
    with pytest.raises(KeyError, match="PETG"):
        materials.get("PTEG")
    a = materials.get("PLA")
    a["facts"]["density_g_cm3"]["kind"] = "x"
    assert materials.get("PLA")["facts"]["density_g_cm3"]["kind"] != "x"  # callers get copies


def test_prices_are_estimates_with_a_date():
    for m in materials.all():
        f = m["facts"]["price_usd_kg"]
        assert f["kind"] == "estimate" and f["read"]


def test_processes():
    keys = [p["key"] for p in processes.all()]
    for k in ("fdm", "sla", "sls", "cnc_mill", "cnc_lathe", "laser_cut", "waterjet", "sheet_metal", "pcb"):
        assert k in keys
    fdm = processes.get("3d print")
    assert fdm["key"] == "fdm" and "PETG" in fdm["materials"] and "6061-T6" not in fdm["materials"]
    assert len(fdm["max_size_mm"]) == 3 and fdm["facts"]["max_size_mm"]["kind"] == "datasheet"
    with pytest.raises(KeyError):
        processes.get("teleport")


def test_resolve_standin_box_and_cylinder():
    from build123d import Solid  # noqa: F401  (kernel present)
    d, p, meta = catalog.resolve("bought", "mystery_widget", {"color": "red"},
                                 {"size": (40, 20, 10), "mass_g": 30, "price": 4.5, "supplier": "shop"})
    assert isinstance(d, Definition) and d.kind == "bought"
    r = d.resolve(p)
    shape, ports = d.fn(**r)
    bb = shape.bounding_box()
    assert (bb.size.X, bb.size.Y, bb.size.Z) == pytest.approx((40, 20, 10))
    assert bb.min.Z == pytest.approx(0) and ports["top"].position.Z == pytest.approx(10)
    assert meta["mass_g"] == 30 and meta["mass_kind"] == "estimate"
    assert meta["offer"] == {"price": 4.5, "supplier": "shop"} and meta["params"] == {"color": "red"}

    d, p, meta = catalog.resolve("bought", "rod", {}, {"dia": 8, "length": 100})
    shape, _ = d.fn(**d.resolve(p))
    assert shape.volume == pytest.approx(3.14159 * 16 * 100, rel=1e-3)
    assert meta["standin"] == "cylinder" and "mass_g" not in meta


def test_resolve_unknown_without_envelope_names_the_key():
    with pytest.raises(KeyError, match="nothing_like_this"):
        catalog.resolve("bought", "nothing_like_this", {}, {})


def test_lib_import_does_not_load_the_kernel():
    import subprocess
    import sys
    code = ("import sys, anyshape.lib.catalog, anyshape.lib.materials, anyshape.lib.processes, "
            "anyshape.lib.parts, anyshape.lib.refs, anyshape.lib.features, anyshape.commands.lib; assert 'build123d' not in sys.modules, 'kernel loaded'")
    subprocess.run([sys.executable, "-c", code], check=True)


def test_asa_and_pc_from_the_maker_sheets_read_today():
    # review_numbers N9: the old links were dead; the values now come from the sheets themselves
    asa, pc = materials.get("ASA"), materials.get("PC")
    assert (asa["modulus_mpa"], asa["yield_mpa"]) == (1600, 42) and asa["facts"]["yield_mpa"]["kind"] == "datasheet"
    assert (pc["modulus_mpa"], pc["yield_mpa"]) == (1900, 63) and pc["facts"]["modulus_mpa"]["kind"] == "datasheet"
    from anyshape.lib._data import load
    dead = ("prusament.com/materials/asa/", "pc-blend/", "acrylite-cast-sheet", "dupont.com", "eos.info/polymer-materials",
            "metsagroup.com/plywood/products", "awc.org/publications/nds-supplement")
    for s in load("materials.json")["_sources"].values():
        assert not any(d in s["url"] for d in dead), s["url"]


def test_printed_pla_is_the_horizontal_bar_not_the_filament():
    # review_numbers N25: 57 MPa is the filament; printed bars read 50.8 flat, 37.6 across layers
    pla = materials.get("PLA")
    assert (pla["modulus_mpa"], pla["yield_mpa"]) == (2200, 50.8) and pla["facts"]["yield_mpa"]["kind"] == "datasheet"
    assert materials.get("foam_board")["density_g_cm3"] == 0.06
