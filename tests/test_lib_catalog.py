"""lib.catalog: every entry resolves, builds, has a mass with its kind and source; search and the command."""
import pytest

from anyshape.api import Definition
from anyshape.lib import catalog
from anyshape.model import FACT_KINDS

KEYS = catalog.keys()
PIN_TYPES = ("power_in", "power_out", "gnd", "signal")


def test_size_and_categories():
    assert len(KEYS) > 120
    cats = {catalog.lookup(k)["category"] for k in KEYS}
    for c in ("fastener", "bearing", "motor", "servo", "battery", "computer", "microcontroller", "sensor",
              "structure", "motion", "wheel", "switch", "connector", "reference"):
        assert c in cats


@pytest.mark.parametrize("key", KEYS)
def test_entry_resolves_and_builds(key):
    e = catalog.lookup(key)
    kind = "reference" if e["category"] == "reference" else "bought"
    d, p, meta = catalog.resolve(kind, key, {}, {})
    assert isinstance(d, Definition) and d.kind == kind
    shape, ports = d.fn(**d.resolve(p))
    assert shape.is_valid and shape.volume > 0 and ports
    if kind == "bought":
        assert meta["mass_g"] > 0 and meta["mass_kind"] in FACT_KINDS and meta["mass_src"], key
    for name, pin in meta.get("pins", {}).items():
        assert pin["type"] in PIN_TYPES, (key, name)
        if pin["type"] == "gnd":
            continue
        assert pin["kind"] in FACT_KINDS and pin["source"], (key, name)
        if pin["type"] == "power_out" and meta.get("regulator") == "pass":
            assert pin["i_max"] > 0  # a switch passes its input voltage through
        else:
            lo, hi = pin["v"]
            assert lo <= hi, (key, name)


def test_keys_other_modules_use():
    # bom's offers.json and elec are keyed by these (mail of 2026-12-12)
    for k in ("608zz", "m3_shcs", "nema17", "sg90", "mg996r", "rpi_pico", "rpi5", "arduino_uno", "esp32", "vl53l0x",
              "bno055", "hc_sr04", "2020_extrusion", "mgn12", "t8_leadscrew", "xt60", "lipo_3s_2200"):
        assert catalog.lookup(k)
    assert catalog.lookup("608-ZZ")["key"] == catalog.lookup("608ZZ")["key"] == "608zz"


def test_design_params_win_and_mass_follows():
    _, p, m10 = catalog.resolve("bought", "m3_shcs", {}, {})
    _, p30, m30 = catalog.resolve("bought", "m3_shcs", {"length": 30}, {})
    assert p30["length"] == 30 and p30["size"] == "M3" and m30["mass_g"] > 1.8 * m10["mass_g"]
    _, _, rod = catalog.resolve("bought", "rod_8mm", {"length": 1000}, {})
    assert rod["mass_g"] == pytest.approx(3.14159 / 4 * 64 * 1000 * 0.008, rel=1e-3) and rod["mass_kind"] == "computed"


def test_lipo_pins_follow_the_parameters():
    _, _, m = catalog.resolve("bought", "lipo_3s_2200", {"cells": 6}, {})
    assert m["v_nom"] == pytest.approx(22.2) and m["pins"]["out"]["v"] == [18.0, 25.2]
    assert m["capacity_mah"] == 2200 and m["pins"]["out"]["i_max"] == pytest.approx(66)


def test_library_model_by_name_and_extra_keys_to_meta():
    d, p, m = catalog.resolve("bought", "screw", {"size": "M5", "length": 20, "role": "clamp", "pins": {"x": {"type": "gnd"}}}, {})
    assert d.name == "screw" and p == {"size": "M5", "length": 20}
    assert m["role"] == "clamp" and m["pins"] == {"x": {"type": "gnd"}} and "params" not in m
    _, _, m = catalog.resolve("bought", "widget", {"v_nom": 12, "color": "red"}, {"size": (1, 2, 3)})
    assert m["v_nom"] == 12 and m["params"] == {"color": "red"}


def test_inline_mass_and_offer_win():
    _, _, m = catalog.resolve("bought", "nema17", {}, {"mass_g": 300, "price": 12.0, "supplier": "x"})
    assert m["mass_g"] == 300 and m["offer"] == {"price": 12.0, "supplier": "x"}


def test_search_ranks_exact_first():
    rows = catalog.search("608")
    assert rows[0]["key"] == "608zz"
    assert {r["key"] for r in catalog.search("nema")} >= {"nema14", "nema17", "nema23"}
    assert catalog.search("trash cart")[0]["key"] == "trash_cart_96gal"
    assert catalog.search("no such thing at all") == []
    with pytest.raises(KeyError, match="did you mean"):
        catalog.lookup("nema71")


def test_lib_command(capsys):
    from anyshape.commands import lib
    from anyshape.context import Ctx
    out = []
    ctx = Ctx(out=out.append, err=out.append)
    assert lib.run(["nema17"], ctx) == 0 and out[0].startswith("entry key=nema17")
    out.clear()
    assert lib.run(["--kind", "materials", "PETG"], ctx) == 0 and out == [l for l in out if l.startswith("material")] and out
    out.clear()
    assert lib.run(["bearing", "--kind", "parts"], ctx) == 0 and len(out) > 20
    out.clear()
    assert lib.run(["--kind", "bogus"], ctx) == 2 and lib.run(["--kind=bogus"], ctx) == 2
    assert lib.run(["zzzz_nothing"], ctx) == 1


def test_checked_entries_name_their_source():
    checked = [k for k in KEYS if catalog.lookup(k).get("checked")]
    assert len(checked) >= 4
    for k in checked:
        for c in catalog.lookup(k)["checked"]:
            assert c["url"].startswith("http") and c["read"] and c["what"] and c["kind"] in FACT_KINDS


def test_buy_keywords_that_are_model_parameters():
    from anyshape.api import buy
    spec = buy("m3_shcs", length=12)  # buy() files `length` under the envelope
    _, p, m = catalog.resolve("bought", spec.key, spec.params, spec.inline)
    assert p["length"] == 12 and m["mass_g"] == pytest.approx(1.16, abs=0.01)
    spec = buy("rod_8mm", length=1000)
    _, p, _ = catalog.resolve("bought", spec.key, spec.params, spec.inline)
    assert p["length"] == 1000
    with pytest.raises(KeyError, match="anyshape lib QUERY"):
        catalog.resolve("bought", "no_such_part_xyz", {}, {})


def test_mass_over_model_volume_is_a_real_density():
    # Catches unit slips and masses that do not fit their model: nothing here is denser than copper.
    for k in KEYS:
        if catalog.lookup(k)["category"] == "reference":
            continue
        d, p, m = catalog.resolve("bought", k, {}, {})
        shape, _ = d.fn(**d.resolve(p))
        rho = m["mass_g"] / shape.volume * 1000
        assert 0.05 < rho < 9.0, (k, round(rho, 2))


def test_listed_mass_is_marked_when_the_size_changes():
    _, _, m = catalog.resolve("bought", "gearmotor_37mm", {}, {})
    assert m["mass_kind"] == "datasheet"
    _, _, m = catalog.resolve("bought", "nema17", {"length": 60}, {})
    assert m["mass_g"] == 280 and m["mass_kind"] == "estimate" and "not for {'length': 60" in m["mass_src"]


def test_an_envelope_given_in_code_wins_over_the_catalog_model():
    # examples_b mail: a buy() named by an alias kept the catalog's 181 x 77 box and turned the battery 90 degrees
    d, p, m = catalog.resolve("bought", "battery 12 V 18 Ah SLA", {}, {"size": (77, 181, 167), "mass_g": 5400})
    assert d.name == "box" and p == {"x": 77, "y": 181, "z": 167}
    assert m["catalog"] == "sla_12v_18ah" and m["envelope"] == "box" and m["pins"]["out"]["type"] == "power_out"
    d, p, m = catalog.resolve("bought", "battery disconnect key switch 50 A", {}, {"dia": 30, "length": 60})
    assert d.name == "cylinder" and p == {"d": 30, "h": 60} and m["regulator"] == "pass" and m["mass_g"] == 60
    _, p, m = catalog.resolve("bought", "2020_extrusion", {}, {"length": 500})  # a model parameter is not an envelope
    assert p["length"] == 500 and "envelope" not in m


def test_a_reference_takes_an_envelope_and_an_unknown_one_says_how():
    d, p, m = catalog.resolve("reference", "my_own_dish", {"size": (184, 95, 70)}, {})
    assert d.kind == "reference" and d.name == "box" and p == {"x": 184, "y": 95, "z": 70} and "params" not in m
    d, p, _ = catalog.resolve("reference", "my_vase", {"dia": 90, "length": 250}, {})
    assert d.kind == "reference" and p == {"d": 90, "h": 250}
    d, p, m = catalog.resolve("reference", "mug", {"size": (90, 90, 100)}, {})
    assert d.kind == "reference" and m["catalog"] == "mug" and p["x"] == 90
    _, p, _ = catalog.resolve("reference", "paper_towel_roll", {"length": 200}, {})
    assert p["length"] == 200
    with pytest.raises(KeyError, match=r"ref\('teapot', size="):
        catalog.resolve("reference", "teapot", {}, {})
    with pytest.raises(KeyError, match=r"buy\('gizmo_9000', size=.*ref\('gizmo_9000'"):
        catalog.resolve("bought", "gizmo_9000", {}, {})


def test_household_references():
    for k in ("butter_dish", "butter_stick", "plate", "bowl", "mug", "glass"):
        e = catalog.lookup(k)
        assert e["category"] == "reference" and e["mass_kind"] in FACT_KINDS and e["mass_src"]
    assert {r["key"] for r in catalog.search("butter")} >= {"butter_dish", "butter_stick"}


def test_l298n_drives_two_motors():
    # review_agent mail: no outputs, so no motor could be powered from it
    m = catalog.resolve("bought", "l298n")[2]
    pins = m["pins"]
    assert pins["out1"]["type"] == pins["out3"]["type"] == "power_out" and pins["out1"]["i_max"] == 2.0
    assert pins["out2"]["type"] == pins["out4"]["type"] == "gnd"
    for n in ("ena", "in1", "in2", "enb", "in3", "in4"):
        assert pins[n]["type"] == "signal" and pins[n]["dir"] == "in"
    # switched outputs (elec's duty rule) carry the motor current; the 5 V regulator output keeps its own range
    assert pins["out1"]["v"][0] == 0 and pins["out1"]["drop_v"] == 1.8 and pins["5v_out"]["v_nom"] == 5.0 and "regulator" not in m
    assert "in" not in pins and pins["vs"]["i_max"] < 0.5


def test_lib_entry_shows_geometry_price_and_no_fixed_choices():
    from anyshape.commands import lib
    from anyshape.context import Ctx
    out = []
    ctx = Ctx(out=out.append, err=out.append)
    assert lib.run(["tt_motor"], ctx) == 0
    rows = {r.split(" ", 1)[0]: r for r in out}
    assert rows["bbox"].startswith("bbox min=") and "shaft=0,18,-11>+Y" in rows["ports"] and "face=0,0,0 " in rows["ports"]
    assert rows["price"].startswith("price usd=")
    assert not any(r.startswith("param name=kind") for r in out)  # the entry fixes it
    out.clear()
    assert lib.run(["rpi_camera_v3"], ctx) == 0
    assert "lens=" in next(r for r in out if r.startswith("ports")) and not any("choices=" in r for r in out)
    out.clear()
    assert lib.run(["m3_shcs"], ctx) == 0
    assert any(r.startswith("param name=length") for r in out) and not any(r.startswith("param name=size") for r in out)


def test_signal_directions_and_leads_for_elec():
    # elec mail 04:00: inputs do not drive a net; GPIOs are both; switch contacts are passive
    for k in ("rpi4", "pico", "arduino_uno", "esp32_devkitc", "teensy41", "metro_328", "esp32_feather_v2"):
        sig = [p for p in catalog.lookup(k)["pins"].values() if p["type"] == "signal"]
        assert sig and all(p.get("dir") in ("io", "out") for p in sig), k
    assert catalog.lookup("relay_module_1ch")["pins"]["in"]["dir"] == "in"
    assert catalog.lookup("stepper_driver_tmc2209")["pins"]["step_dir"]["dir"] == "in"
    assert catalog.lookup("tactile_6mm")["pins"]["a"]["dir"] == "passive"
    assert catalog.lookup("outrunner_2207")["pins"]["phases"]["conductors"] == 3
    assert catalog.resolve("bought", "sg90")[2]["lead"] == "servo"
    d = catalog.lookup("tt_motor")["drive"]
    assert d["stall_nm"] == pytest.approx(0.8 * 9.80665 / 100, rel=0.01) and d["kind"] == "datasheet"


def test_buses_are_split_into_their_lines():
    # review_agent mail: one 'i2c' pin made a one pin connector and hid the second GPIO
    for k in KEYS:
        pins = catalog.lookup(k).get("pins", {})
        assert not {"i2c", "uart", "spi"} & set(pins), k
    p = catalog.lookup("vl53l0x")["pins"]
    assert p["sda"]["dir"] == p["scl"]["dir"] == "io"
    p = catalog.lookup("gps_neo_m8n")["pins"]
    assert (p["tx"]["dir"], p["rx"]["dir"]) == ("out", "in")
    assert catalog.lookup("b3 charger")["category"] == "charger"


def test_lib_reads_well_on_what_the_examples_buy():
    from anyshape.commands import lib
    from anyshape.context import Ctx
    out = []
    ctx = Ctx(out=out.append, err=out.append)
    assert lib.run(["M8", "bolt"], ctx) == 0 and any("key=m8_shcs" in r for r in out)  # people say bolt
    out.clear()
    assert lib.run(["propeller"], ctx) == 0  # parking_drone buys the model by name
    assert out[0].startswith("model name=parts:propeller use=buy") and any(r.startswith("param name=bore") for r in out)
    assert any(r.startswith("part key=prop_5in") for r in out)
    out.clear()
    assert lib.run(["sla_12v_18ah"], ctx) == 0
    assert not any(r.startswith("param") for r in out) and any(r.startswith("bbox min=-90.5,-38.5,0") for r in out)


def test_a_datasheet_mass_names_its_page():
    n = 0
    for k in KEYS:
        e = catalog.lookup(k)
        if e.get("mass_kind") == "datasheet":
            n += 1
            assert "http" in e["mass_src"] or any(c["url"] in e["mass_src"] or c["kind"] == "datasheet" for c in e.get("checked", [])), k
    assert n >= 20
    assert len([k for k in KEYS if catalog.lookup(k).get("checked")]) >= 30


@pytest.mark.parametrize("inline", [{"size": (10, 20)}, {"size": (10, 0, 5)}, {"size": (10, -1, 5)}, {"size": "big"},
                                    {"size": (10, float("nan"), 5)}, {"dia": 0, "length": 10}, {"dia": "x", "length": 10}])
def test_a_bad_envelope_says_what_it_takes(inline):
    with pytest.raises(ValueError, match="takes"):
        catalog.resolve("bought", "gizmo", {}, inline)


def test_lib_query_falls_back_to_materials_processes_and_features():
    from anyshape.commands import lib
    from anyshape.context import Ctx
    out = []
    ctx = Ctx(out=out.append, err=out.append)
    assert lib.run(["PETG"], ctx) == 0 and out[0].startswith("material key=PETG")
    out.clear()
    assert lib.run(["counterbore"], ctx) == 0 and out[0].startswith("feature name=counterbore")
    out.clear()
    assert lib.run(["--kind", "features"], ctx) == 0
    assert out[0] == "module name=anyshape.lib.features use=\"from anyshape.lib.features import NAME\""
    out.clear()
    assert lib.run(["laser"], ctx) == 0 and any(r.startswith("process key=laser_cut") for r in out)


def test_a_stand_in_is_drawn_as_what_its_key_or_form_says():
    d, p, m = catalog.resolve("bought", "caddx_ant", {"form": "camera"}, {"size": (14, 14, 16), "mass_g": 2})
    assert d.name == "envelope" and p["form"] == "camera" and m["standin"] == "camera" and "params" not in m
    assert catalog.resolve("bought", "hglrc_m100_mini gps", {}, {"size": (18, 18, 7)})[1]["form"] == "gps"
    assert catalog.resolve("bought", "betafpv_literadio_4_neo", {}, {"size": (172, 118, 72)})[1]["form"] == "radio"
    d, p, _ = catalog.resolve("bought", "relays 12 V 40 A with sockets, 5 pack", {}, {"size": (60, 70, 40)})
    assert d.name == "box"
    d, _, _ = catalog.resolve("reference", "my cam stand", {"size": (10, 10, 10)}, {})
    assert d.kind == "reference" and d.name == "box"


def test_references_that_ride_on_machines_have_a_mass():
    # dyn mail 04:24: a carried reference with no mass is left out of the dynamics
    for k in ("paper_towel_roll", "phone", "drinks_can", "mug", "plate", "bowl", "glass", "butter_stick", "butter_dish",
              "trash_cart_96gal"):
        m = catalog.resolve("reference", k)[2]
        assert m["mass_g"] > 0 and m["mass_kind"] in FACT_KINDS and m["mass_src"], k
    m = catalog.resolve("reference", "paper_towel_roll", {"d": 120})[2]
    assert m["mass_kind"] == "estimate" and "not for" in m["mass_src"]  # listed for the catalog size only


def test_lib_list_is_the_bare_listing():
    from anyshape.commands import lib
    from anyshape.context import Ctx
    out = []
    ctx = Ctx(out=out.append, err=out.append)
    assert lib.run(["list"], ctx) == 0 and out[0].startswith("category name=")
    out.clear()
    assert lib.run(["zzzz_nothing"], ctx) == 1 and "`anyshape lib` alone lists the categories" in out[0]


def test_glider_and_laundry_gaps():
    # examples_d mail 04:36
    from anyshape.lib import materials
    assert materials.get("depron")["key"] == "foam_board" and "laser_cut" in materials.get("foam_board")["processes"]
    for k in ("sock", "floor", "laundry_basket", "rc_receiver_elrs", "outrunner_2212"):
        assert catalog.lookup(k)
    assert catalog.lookup("basket")["key"] == "laundry_basket"
    esc = catalog.lookup("esc_30a")["pins"]
    assert esc["vbat"]["v"][0] <= 6.0 and esc["motor"]["type"] == "power_out" and esc["motor"]["conductors"] == 3


def test_mass_kind_and_source_given_with_the_mass_are_kept():
    # examples_a mail 04:43: a datasheet mass typed in the design stayed an estimate
    from anyshape.api import buy
    s = buy("outrunner_1404", mass_g=8.7, mass_kind="datasheet", mass_src="maker page")
    m = catalog.resolve("bought", s.key, s.params, s.inline)[2]
    assert (m["mass_g"], m["mass_kind"], m["mass_src"]) == (8.7, "datasheet", "maker page") and "params" not in m
    s = buy("caddx_ant", size=(14, 14, 16), mass_g=2, mass_kind="measured")
    assert catalog.resolve("bought", s.key, s.params, s.inline)[2]["mass_kind"] == "measured"
    assert catalog.resolve("bought", "nema17", {}, {"mass_g": 300})[2]["mass_kind"] == "estimate"
    with pytest.raises(ValueError, match="mass_kind takes"):
        catalog.resolve("bought", "nema17", {"mass_kind": "guess"}, {"mass_g": 300})


def test_buy_pins_reach_meta_on_a_catalog_key():
    # examples_d mail 04:41: dc_barrel_plug matched no entry, so the priced plug lost its pins
    from anyshape.api import buy
    pins = {"in": {"type": "power_in"}, "out": {"type": "power_out"}}
    s = buy("dc_barrel_plug", role="estop", regulator="pass", pins=pins, mass_g=3)
    m = catalog.resolve("bought", s.key, s.params, s.inline)[2]
    assert m["catalog"] == "barrel_5_5x2_1" and m["pins"] == pins and m["role"] == "estop"


def test_lib_list_gives_rows_for_an_exact_key():
    # review_window mail 04:38: the window's search reads part rows only
    from anyshape.commands import lib
    from anyshape.context import Ctx
    out = []
    ctx = Ctx(out=out.append, err=out.append)
    assert lib.run(["608zz", "--list"], ctx) == 0 and out[0].startswith("part key=608zz")


def test_maker_cad_links_are_shown():
    from anyshape.commands import lib
    from anyshape.context import Ctx
    cad = [k for k in KEYS if catalog.lookup(k).get("cad")]
    assert len(cad) >= 5 and all(catalog.lookup(k)["cad"]["url"].startswith("https://") for k in cad)
    out = []
    assert lib.run(["ball_caster"], Ctx(out=out.append, err=out.append)) == 0
    assert any(r.startswith("cad url=https://www.pololu.com/file/") for r in out)


def test_small_electronics_examples_asked_for():
    # examples_c mail 04:46
    assert {r["key"] for r in catalog.search("temperature")} >= {"bme280", "ds18b20"}
    for q, key in (("ds18b20", "ds18b20"), ("xiao", "xiao_rp2040"), ("drv8833", "drv8833"), ("tb6612", "tb6612"),
                   ("receiver", "rc_receiver_elrs")):
        assert catalog.lookup(q)["key"] == key
    assert catalog.lookup("usb_c")["pins"]["vbus"]["type"] == "power_out"
    assert catalog.lookup("buck_converter_5v")["pins"]["out"]["v"] == [4.9, 5.1]
    p = catalog.lookup("drv8833")["pins"]
    assert p["aout1"]["v"][0] == 0 and p["aout2"]["type"] == "gnd" and p["ain1"]["dir"] == "in"


def test_kerb_road_scales():
    from anyshape.lib import refs
    shape, ports = refs.kerb.fn(**refs.kerb.resolve({"road": 200, "depth": 100, "width": 300}))
    assert shape.bounding_box().size.X == pytest.approx(300) and ports["road"].position.X == pytest.approx(-100)


def test_one_wire_data_is_open_drain():
    # examples_c mail 04:56: dq never drives above its pull-up, so it must not count as a 5.5 V driver
    dq = catalog.lookup("ds18b20")["pins"]["dq"]
    assert dq["dir"] == "passive" and dq["open_drain"] is True


def test_whole_words_rank_first():
    # examples_d: 'lib sock' listed socket head screws; a whole-word hit now ranks above a word inside a word
    assert catalog.search("sock")[0]["key"] == "sock" and catalog.search("nut")[0]["name"].endswith("nut")
    rows = catalog.search("plate")
    assert rows[0]["key"] == "plate"


def test_lib_shows_every_catalog_key():
    # found 05:04: `lib door_frame` crashed on its port named head
    from anyshape.commands import lib
    from anyshape.context import Ctx
    for k in KEYS:
        out = []
        assert lib.run([k], Ctx(out=out.append, err=out.append)) == 0 and out[0].startswith(f"entry key={k} "), k


def test_stepper_holding_torque_from_maker_pages():
    # Pololu specs pages: 14, 44 and 190 oz.in
    for k, nm in (("nema14", 0.099), ("nema17_48", 0.311), ("nema23_76", 1.342)):
        d = catalog.lookup(k)["drive"]
        assert d["holding_nm"] == pytest.approx(nm, abs=0.001) and d["kind"] == "datasheet" and "Pololu" in d["source"]


def test_rubber_feet_are_found_by_what_people_call_them_and_have_an_offer():
    from anyshape.bom.offers import lib_offers
    feet = {"rubber_foot_8mm", "rubber_foot_13mm", "rubber_foot_16mm"}
    for q in ("rubber feet", "feet", "bumper", "pad", "adhesive feet"):
        assert feet <= {r["key"] for r in catalog.search(q)}, q
    assert all(o["url"] and o["date"] and o["price"] for k in feet for o in lib_offers(k))
