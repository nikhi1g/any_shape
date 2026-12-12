"""`anyshape spec`: one sheet per part on examples/parking_drone, a made part (the frame) and a
bought part (a motor), through the verb as an agent runs it."""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def drone(tmp_path_factory):
    """One copy of the example and one host: the design builds once for both sheets."""
    from anyshape.context import Ctx, HeadlessHost
    d = tmp_path_factory.mktemp("spec") / "parking_drone"
    shutil.copytree(ROOT / "examples" / "parking_drone", d, ignore=shutil.ignore_patterns("out", ".anyshape", "__pycache__"))
    host = HeadlessHost()

    def go(*argv):
        from anyshape.commands import spec
        out, err = [], []
        code = spec.run(list(argv), Ctx(host, str(d), True, out.append, err.append))
        return code, [json.loads(x) for x in out if x.startswith("{")], err
    return d, go


def _text(html: str) -> str:
    """The page's words, tags and pictures left out."""
    import html as _h
    return _h.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"data:[^\"]+", "", html))))


def test_spec_of_a_made_part(drone):
    d, go = drone
    code, rows, err = go("quad/frame")
    assert code == 0, err
    sheet = next(r for r in rows if r.get("_") == "spec")
    assert sheet["path"] == "quad/frame" and sheet["file"] == "out/spec/quad-frame.html"
    html = (d / "out" / "spec" / "quad-frame.html").read_text()
    assert (d / "out" / "spec" / "quad-frame.pdf").read_bytes()[:5] == b"%PDF-"
    assert html.count("data:image/png;base64,") == 4  # the isometric and the three standard views, inlined
    t = _text(html)
    for words in ("Isometric", "Front", "Top", "Right", "Overall size", "PETG", "fdm", "Holes", "Tolerances",
                  "ISO 2768-1", "Key dimensions", "reach", "Checks", "passes"):
        assert words in t, words
    assert re.search(r"Mass [\d.]+ g, (computed|estimate)", t), t[:600]
    assert "reach 85 mm 70 to 110 mm centre to motor axis" in t  # the parameter, its range and meaning
    assert re.search(r"A1 (TOP|FRONT|RIGHT) [\d.]+ [\d.]+", t)  # the drawing's hole table, measured from the view
    assert re.search(r"overall X [\d.]+ mm \+/- 0\.[35] mm", t)  # ISO 2768-1 m by size: 30 to 400 mm
    assert re.search(r"Price \$[\d.]+ each", t) and "Supplier" not in t  # a made part's price has no supplier
    assert "Datasheet" not in t
    assert sheet["checks_passed"] >= 1 and sheet["checks_passed"] <= sheet["checks"]
    assert not [r for r in rows if r.get("_") == "gap"], rows
    drawing = d / "out" / "drawings" / "parking_drone-quad-frame.pdf"  # where `anyshape draw` puts it
    assert drawing.is_file() and re.search(r"Drawing \.\./drawings/parking_drone-quad-frame\.pdf ?, third angle", t)
    from pypdf import PdfReader
    pages = PdfReader(str(d / "out" / "spec" / "quad-frame.pdf")).pages
    assert len(pages) >= 2 and "HOLE TABLE" in pages[-1].extract_text()  # the drawing follows the sheet

    code, rows, err = go("quad/frame", "--no-make", "--no-checks", "--no-pdf")  # the pictures already made
    assert code == 0, err
    html = (d / "out" / "spec" / "quad-frame.html").read_text()
    assert html.count("data:image/png;base64,") == 4 and "The checks did not run" in _text(html)


def test_spec_of_a_bought_part(drone):
    d, go = drone
    code, rows, err = go("quad/motor1")
    assert code == 0, err
    sheet = next(r for r in rows if r.get("_") == "spec")
    assert sheet["qty"] == 4 and sheet["file"] == "out/spec/quad-motor1.html"  # one sheet for the four motors
    t = _text((d / "out" / "spec" / "quad-motor1.html").read_text())
    for words in ("RaceDayQuads", "Flywoo NIN V2", "$17.99 each, datasheet", "2026-12-12", "racedayquads.com",
                  "Datasheet", "Brushless outrunner 1404", "Pins", "phases", "0 to 17.4 V", "Checks"):
        assert words in t, words
    assert re.search(r"Mass 8\.7 g, datasheet \(the offer's listing, read 2026-12-12\)", t)
    assert re.search(r"phases power_in 0 to 17\.4 V [\d.]+ A estimate the design's buy\(\)", t)  # the design's pins
    assert "stator 1404 catalog anyshape catalog outrunner_1404" in t  # the entry's, not the design's
    for made_only in ("Holes", "Tolerances", "Finish", "Key dimensions"):
        assert made_only not in t, made_only
    assert (d / "out" / "spec" / "quad-motor1.pdf").is_file()


def test_spec_refuses_what_is_not_a_part(drone):
    d, go = drone
    code, rows, err = go("quad/nosuch")
    assert code != 0 and any("nosuch" in e for e in err)
    code, rows, err = go("ground/phone")  # a reference object is drawn, never made or bought
    assert code != 0 and any("reference" in e for e in err)
    code, rows, err = go("ground")  # bought parts only: none without --all, and the row says how
    assert code == 0 and rows == [{"_": "spec", "parts": 0, "hint": "no made part here; --all adds the bought ones"}]
    code, rows, err = go("--frobnicate")
    assert code == 2
