"""anyshape doctor: every tool a row, found or missing, with its version; exit 0 always."""
import json
import os
import stat

from anyshape import cli
from anyshape.commands import doctor


def fake(bin_dir, name, out):
    p = bin_dir / name
    p.write_text(f"#!/bin/sh\necho '{out}'\n")
    p.chmod(p.stat().st_mode | stat.S_IEXEC)


def rows(capsys, monkeypatch, tmp_path, *names):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for n, out in names:
        fake(bin_dir, n, out)
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setattr(doctor, "APPS", [])
    code = cli.main(["--no-daemon", "-C", str(tmp_path), "--json", "doctor"])
    out = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    return code, {r["name"]: r for r in out if r["_"] == "tool"}


def test_found_tools_report_their_version(capsys, monkeypatch, tmp_path):
    code, by = rows(capsys, monkeypatch, tmp_path, ("gmsh", "4.13.1"), ("prusa-slicer", "PrusaSlicer-2.9.0"),
                    ("chromium", "Chromium 130.0"))
    assert code == 0
    assert by["gmsh"]["found"] and by["gmsh"]["version"] == "4.13.1" and "install" not in by["gmsh"]
    assert by["prusaslicer"]["version"] == "PrusaSlicer-2.9.0"
    assert by["chrome"]["version"] == "Chromium 130.0"
    assert by["python"]["found"] and by["python"]["version"]


def test_missing_tools_say_what_stops_and_how_to_install(capsys, monkeypatch, tmp_path):
    code, by = rows(capsys, monkeypatch, tmp_path)
    assert code == 0
    names = {"python", "kernel", "mujoco", "prusaslicer", "orcaslicer", "gmsh", "swiftc", "chrome", "kicad-cli",
             "openscad", "blender"}
    assert names <= set(by)
    for n in ("gmsh", "swiftc", "kicad-cli", "openscad", "blender", "orcaslicer"):
        assert by[n]["found"] is False and by[n]["install"] and by[n]["without"], n


def test_text_output_and_no_arguments(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", os.devnull)
    monkeypatch.setattr(doctor, "APPS", [])
    assert cli.main(["--no-daemon", "-C", str(tmp_path), "doctor"]) == 0
    out = capsys.readouterr().out
    assert "tool name=gmsh found=False" in out or "name=gmsh" in out
    assert cli.main(["--no-daemon", "-C", str(tmp_path), "doctor", "x"]) == 2


def test_p_rev3_a_version_in_another_encoding_is_read_not_raised():
    import sys

    from anyshape.commands import doctor
    # a tool that prints Latin-1 raised UnicodeDecodeError: doctor said it always exits 0
    v = doctor.version_of(sys.executable, ["-c", "import sys; sys.stdout.buffer.write(bytes([255, 254]) + b'x')"])
    assert v and v.endswith("x")
