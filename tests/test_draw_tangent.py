import pytest

bd = pytest.importorskip("build123d")

from anyshape.draw.views import project, tangent_split  # noqa: E402


def _thin_ys(shape, view):
    vis, _ = project(shape, view, hidden=False)
    hard, tan = tangent_split(shape, view, vis)
    assert len(hard) + len(tan) == len(vis)
    return hard, tan


def test_p_rev4_a_fillet_rim_seen_from_the_side_is_thin():
    # a boss with a 3 mm fillet on its top: from the front, the rim where the fillet meets the side (z 17)
    # is a tangent line across the view; it was drawn wide because the side faces the eye edge-on at one
    # sample of the circle
    boss = bd.fillet(bd.Cylinder(15, 20).edges().group_by(bd.Axis.Z)[-1], 3)
    hard, tan = _thin_ys(boss, "front")
    lines = [x for x in tan if x[0] == "line"]
    assert lines and all(x[2] == pytest.approx(7) and x[4] == pytest.approx(7) for x in lines)  # z 17, centred
    assert not any(x[0] == "line" and x[2] == pytest.approx(7) and x[4] == pytest.approx(7) for x in hard)
    # in the isometric both rims are curves; each is found on its sampled path, not only by luck
    hard, tan = _thin_ys(boss, "iso")
    assert len(tan) >= 2
    # seen from above, the side rim lies on the outline circle: it stays wide
    hard, tan = _thin_ys(boss, "top")
    assert len(tan) == 1 and len(hard) == 1


def test_p_rev4_a_box_keeps_its_outline_wide():
    b = bd.fillet(bd.Box(40, 30, 20).edges().filter_by(bd.Axis.Z), 5)
    hard, tan = _thin_ys(b, "top")
    assert len(tan) == 0
    hard, tan = _thin_ys(b, "front")
    assert len(tan) == 2  # the two fillet-to-front-face lines; the sides are the outline


def test_p_rev4_a_fillet_rim_gets_no_diameter():
    # a boss Ø24 with an R3 fillet on top: the rim seen from above is a Ø18 circle, but no feature
    from anyshape.draw import sheet_for
    from anyshape.model import Design
    base = bd.Box(60, 40, 8, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    boss = base + bd.Pos(0, 0, 8) * bd.Cylinder(12, 16, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    boss = bd.fillet(boss.edges().group_by(bd.Axis.Z)[-1], 3)
    text = repr(sheet_for(Design.of({"boss": (boss, {"material": "AL6061"})}, name="t"), "boss").items)
    assert "Ø24" in text and "R3" in text and "Ø18" not in text


def test_p_rev4_settings_draw_tangent_is_read(make_project):
    # the setting was named but only a module constant changed the drawing
    from anyshape.draw import sheet_for
    from anyshape.model import Design
    b = bd.fillet(bd.Box(40, 30, 20).edges().filter_by(bd.Axis.Z), 5)
    d = Design.of({"blk": (b, {"material": "AL6061"})}, name="t")

    def thin(mode):
        d.project = make_project(name=f"t_{mode}", settings={"draw": {"tangent": mode}})
        return sum(1 for x in sheet_for(d, "blk").items if x[1] == "thin")
    assert thin("thin") > thin("none") == thin("full")
    d.project = make_project(name="t_bad", settings={"draw": {"tangent": "faint"}})
    with pytest.raises(ValueError, match="one of thin, none or full"):
        sheet_for(d, "blk")


def test_p_drawholes_a_side_running_into_a_fillet_gets_its_radius_not_a_height():
    """docs/review/sprint_draw_ui.md: a block with R2 on its top edges was given a height 18 to where
    the fillet starts, and, where the fillets meet in a corner the outline is a spline, no R2."""
    from anyshape.draw import sheet_for
    from anyshape.model import Design
    box = bd.Box(40, 30, 20)
    for edges in (box.edges().group_by(bd.Axis.Z)[-1], box.edges().group_by(bd.Axis.Z)[-1].filter_by(bd.Axis.Y)):
        sh = sheet_for(Design.of({"b": (bd.fillet(edges, 2), {})}, name="f"), "b")
        texts = [t[4] for t in sh.texts()]
        assert sh.info["heights"] == [] and "18" not in texts
        assert "2X R2" in texts or "R2" in texts, texts
