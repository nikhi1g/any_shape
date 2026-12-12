"""The app's verbs in process: status, stop, open, view, selection, note, undo, redo."""
import base64
import json
import re

import pytest

from anyshape import cli
from anyshape.app import notes
from anyshape.commands import open as open_cmd
from anyshape.context import Ctx, Host
from anyshape.model import Design, Node
from anyshape.project import Project


class FakeHost(Host):
    def __init__(self, windows=0, answer=None):
        self.events, self._w, self.answer, self.asked = [], windows, answer, []

    def design(self, project):
        root = Node("", "p", "assembly", children=[
            Node("arm", "arm", "assembly", children=[Node("arm/link", "link", "made", shape_key="k")])])
        return Design(project, root, rev="r1")

    def emit(self, event, data):
        self.events.append((event, data))

    def ask_ui(self, what, data=None, timeout=5.0):
        self.asked.append(what)
        return self.answer

    def windows(self):
        return self._w


@pytest.fixture
def proj(tmp_path):
    d = tmp_path / "p"
    Project(d, {"name": "p", "budget_usd": 50}).save()
    return d


def run(proj, *argv, host=None):
    out, err = [], []
    ctx = Ctx(host=host or FakeHost(), project_dir=str(proj), out=out.append, err=err.append)
    code = cli.dispatch(list(argv), ctx)
    return code, "\n".join(out), "\n".join(err)


def test_status_without_a_process(proj):
    code, out, _ = run(proj, "status")
    assert code == 0 and "project name=p" in out and "budget_usd=50" in out and "app state=off" in out
    assert run(proj, "status", "x")[0] == 2


def test_stop_when_nothing_runs(proj):
    code, out, _ = run(proj, "stop")
    assert code == 0 and out == "stop state=off"


def test_undo_and_redo(proj):
    p = Project.load(proj)
    p.data["budget_usd"] = 75
    p.data["set"] = {".height": 300}
    p.save()
    host = FakeHost()
    code, out, _ = run(proj, "undo", host=host)
    assert code == 0 and re.fullmatch(r"undo step=1 at=\S+ changed=budget_usd,set", out) and host.events == [("scene", {})]
    assert Project.load(proj).budget_usd == 50
    code, out, _ = run(proj, "redo")
    assert code == 0 and Project.load(proj).budget_usd == 75
    assert run(proj, "redo")[0] == 1
    assert run(proj, "undo")[0] == 0
    code, _, err = run(proj, "undo")
    assert code == 1 and "nothing to undo" in err


def test_a_damaged_project_file_says_so_and_undo_restores_the_last_save(proj):
    p = Project.load(proj)
    p.data["budget_usd"] = 75
    p.save()
    good = (proj / "anyshape.json").read_text()
    (proj / "anyshape.json").write_text('{"name": "p",')  # a person's editor saved half a file
    code, _, err = run(proj, "status")
    assert code == 1 and "code=project.damaged" in err and "line 1 column 14" in err and "anyshape undo" in err
    code, _, err = run(proj.parent / "elsewhere", "status")
    assert code == 1 and "code=project.none" in err
    host = FakeHost()
    code, out, err = run(proj, "undo", host=host)
    assert code == 0 and re.fullmatch(r"undo step=1 at=\S+ changed=file was=damaged", out), (out, err)
    assert Project.load(proj).budget_usd == 50 and host.events == [("scene", {})]
    code, out, _ = run(proj, "redo")  # the damaged text was kept: redo brings it back, nothing is lost
    assert code == 0 and (proj / "anyshape.json").read_text() == '{"name": "p",'
    assert run(proj, "undo")[0] == 0 and run(proj, "redo")[0] == 0 and run(proj, "undo")[0] == 0
    assert Project.load(proj).budget_usd == 50 and good != (proj / "anyshape.json").read_text()


def test_project_name_never_leads_outside_the_project(proj):
    """R31: render, draw and print write files named after the project; a name with a path escapes."""
    for bad in ("../../../escaped", "a/b", "..", "x\\y", " . ", "n\x00"):
        code, _, err = run(proj, "project", f"name={bad}")
        assert code == 2 and "letters, digits" in err, bad
    assert Project.load(proj).name == "p"
    assert run(proj, "project", "name=parking drone-2.v1")[0] == 0 and Project.load(proj).name == "parking drone-2.v1"


def test_project_shows_damaged_settings_and_a_new_setting_replaces_them(proj):
    (proj / "anyshape.json").write_text('{"name": "p", "settings": "x"}')
    code, out, err = run(proj, "project")
    assert code == 0 and "setting key=settings value=x" in out, err
    code, out, err = run(proj, "project", "settings.app.idle_minutes=5")
    assert code == 0 and Project.load(proj).setting("app.idle_minutes") == 5, err
    p = Project.load(proj)
    p.data["settings"] = {"fab": "hobby"}  # a section that is not an object
    p.save()
    code, out, err = run(proj, "project", "settings.fab.rate_set=service")
    assert code == 0 and Project.load(proj).setting("fab.rate_set") == "service", err
    assert run(proj, "project", "settings.fab.x=-")[0] == 0


def test_notes_add_list_resolve(proj):
    host = FakeHost()
    code, out, _ = run(proj, "note", "add", "make", "this", "wider", "--path", "arm/link", "--face", "3",
                       "--at", "1,2.5,3", "--by", "human", host=host)
    assert code == 0 and out.startswith("note id=n1 by=human path=arm/link face=3 at=1,2.5,3")
    assert host.events == [("notes", {"id": "n1"})]
    run(proj, "note", "add", "second")
    code, out, _ = run(proj, "note", "list")
    assert out.count("note id=") == 2
    assert run(proj, "note", "resolve", "n1")[0] == 0
    code, out, _ = run(proj, "note", "list")
    assert "id=n1" not in out and "id=n2" in out
    code, out, _ = run(proj, "note", "list", "--all")
    assert "id=n1" in out and "resolved=" in out
    code, _, err = run(proj, "note", "resolve", "n9")
    assert code == 1 and "n1, n2" in err
    code, _, err = run(proj, "note", "add", "x", "--path", "arm/lnk")
    assert code == 1 and "arm/link" in err  # the nearest path is suggested
    assert run(proj, "note", "add", "x", "--at", "1,2")[0] == 2
    assert run(proj, "note", "frob")[0] == 2
    assert run(proj, "note")[0] == 2


def test_note_at_takes_negative_coordinates(proj):
    """A pin left of the origin: `--at -1,2,3` is a value, not an option (the window sends it so)."""
    code, out, err = run(proj, "note", "add", "here", "--at", "-1,2,3", "--face", "2")
    assert code == 0, err
    assert "at=-1,2,3" in out and "face=2" in out
    code, out, err = run(proj, "note", "add", "there", "--at", "-1.5,-2,-.5")
    assert code == 0 and "at=-1.5,-2,-0.5" in out, err
    code, out, err = run(proj, "note", "add", "-3", "degrees", "--at=-0,0,1")  # text that starts with a minus
    assert code == 0 and "text=\"-3 degrees\"" in out, out + err
    p = cli.parser("x")
    p.add_argument("--flag", action="store_true")
    p.add_argument("n", nargs="?")
    assert p.parse_args(["--flag", "-5"]).n == "-5"  # a flag that takes no value is not glued


def test_notes_file_is_append_only_and_survives_a_torn_line(proj):
    p = Project.load(proj)
    notes.add(p, "a")
    with open(proj / "notes.jsonl", "a") as f:
        f.write('{"id": "n2", "te')  # a crash mid-write
    assert [n["text"] for n in notes.all_notes(p)] == ["a"]
    with pytest.raises(ValueError):
        notes.add(p, "   ")


def test_a_note_has_a_length_bound(proj):
    """R28: every note list prints each note whole; a pasted page is refused, saying the bound."""
    code, _, err = run(proj, "note", "add", "x" * 200_000)
    assert code != 0 and "at most 2000 characters" in err and "200000" in err
    assert not (proj / "notes.jsonl").exists()
    assert run(proj, "note", "add", "y" * 2000)[0] == 0


def test_a_damaged_notes_file_keeps_the_good_notes_and_says_which_lines(proj):
    """R18: lines that are not notes are left out, named once; ids read as text."""
    p = Project.load(proj)
    notes.add(p, "first")
    with open(proj / "notes.jsonl", "a") as f:
        f.write('not json\n{"id": 5}\n[1]\n{"text": "no id"}\n')
    notes.add(p, "second")
    code, out, err = run(proj, "note", "list")
    assert code == 0, err
    assert "text=first" in out and "text=second" in out and "id=5" in out
    assert "code=note.damaged" in out and "lines=2,4,5" in out
    code, out, err = run(proj, "note", "resolve", "999")
    assert code == 1 and "no note" in err and "crash" not in err
    assert run(proj, "note", "resolve", "5")[0] == 0


def test_view_needs_a_window(proj):
    code, _, err = run(proj, "view", "fit")
    assert code == 1 and "anyshape open" in err


@pytest.mark.parametrize("argv,event", [
    (["fit"], {"op": "fit", "paths": []}),  # everything
    (["fit", "arm/link"], {"op": "fit", "paths": ["arm/link"]}),  # these parts
    (["focus", "arm/link"], {"op": "focus", "path": "arm/link"}),
    (["select"], {"op": "select", "paths": []}),
    (["hide", "arm", "arm/link"], {"op": "hide", "paths": ["arm", "arm/link"]}),
    (["section", "x=10"], {"op": "section", "axis": "x", "offset": 10.0}),
    (["section", "z", "-5"], {"op": "section", "axis": "z", "offset": -5.0}),
    (["section", "off"], {"op": "section", "axis": None, "offset": None}),
    (["explode", "0.5"], {"op": "explode", "k": 0.5}),
    (["camera", "iso"], {"op": "camera", "view": "iso"}),
])
def test_view_ops_become_events(proj, argv, event):
    host = FakeHost(windows=1)
    code, out, err = run(proj, "view", *argv, host=host)
    assert code == 0, err
    assert host.events == [("view", event)] and out.startswith(f"view op={argv[0]}")


@pytest.mark.parametrize("argv,row", [(["show"], "view op=show paths=all"), (["select"], "view op=select paths=none"),
                                      (["section", "off"], "view op=section axis=off"),
                                      (["hide", "arm"], "view op=hide paths=arm")])
def test_view_rows_say_what_happened(proj, argv, row):
    assert run(proj, "view", *argv, host=FakeHost(windows=1))[1] == row


@pytest.mark.parametrize("argv", [["focus"], ["section", "w=3"], ["explode", "-1"], ["camera", "sideways"],
                                  ["zoom"], ["hide"]])
def test_view_usage_errors(proj, argv):
    assert run(proj, "view", *argv, host=FakeHost(windows=1))[0] == 2


def test_view_checks_paths(proj):
    code, _, err = run(proj, "view", "focus", "arm/lnk", host=FakeHost(windows=1))
    assert code == 1 and "did you mean arm/link" in err


def test_view_shot_writes_the_png(proj):
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 100
    host = FakeHost(windows=1, answer={"png": "data:image/png;base64," + base64.b64encode(png).decode()})
    code, out, _ = run(proj, "view", "shot", host=host)
    assert code == 0 and out == f"shot file=out/renders/p-window.png bytes={len(png)}"
    assert (proj / "out" / "renders" / "p-window.png").read_bytes() == png
    code, _, err = run(proj, "view", "shot", host=FakeHost(windows=1, answer={"png": "nonsense"}))
    assert code == 1 and "no picture" in err


def test_view_shot_file_is_from_where_it_runs_and_says_where(proj, tmp_path, monkeypatch):
    """Lead 04:46: -C elsewhere, a relative FILE lands in the caller's folder; the row names it whole."""
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 10
    host = FakeHost(windows=1, answer={"png": base64.b64encode(png).decode()})
    caller = tmp_path / "caller"
    caller.mkdir()
    monkeypatch.chdir(caller)
    code, out, _ = run(proj, "view", "shot", "out/w.png", host=host)
    assert code == 0 and out == f"shot file={(caller / 'out' / 'w.png').resolve()} bytes={len(png)}"
    monkeypatch.chdir(proj)
    code, out, _ = run(proj, "view", "shot", "w.png", host=host)
    assert code == 0 and out == f"shot file=w.png bytes={len(png)}"  # inside the project: from its folder


def test_selection(proj, monkeypatch):
    from anyshape.commands import measure
    measured = []

    def fake_measure(argv, ctx):
        measured.append(argv)
        ctx.row("face", path=argv[0], n=int(argv[2]), kind="plane")
        return 0
    monkeypatch.setattr(measure, "run", fake_measure)
    host = FakeHost(windows=1, answer={"paths": ["arm/link"], "face": 4, "edge": None, "point": [1.23456, 2, 3]})
    code, out, _ = run(proj, "selection", host=host)
    assert code == 0 and host.asked == ["selection"]
    assert out == "selection paths=arm/link face=4 point=1.235,2,3\nface path=arm/link n=4 kind=plane"
    assert measured == [["arm/link", "--face", "4"]]  # one part and a face clicked: that face, measured
    host = FakeHost(windows=1, answer={"paths": ["a", "b"], "face": None, "edge": 2})
    assert run(proj, "selection", host=host)[0] == 0 and len(measured) == 1  # two parts: nothing to measure
    code, _, err = run(proj, "selection", host=FakeHost(windows=1, answer=None))
    assert code == 1 and "did not answer" in err
    assert run(proj, "selection")[0] == 1  # no window


def test_open(proj, monkeypatch, tmp_path):
    import anyshape.app as app
    monkeypatch.delenv("ANYSHAPE_NO_DAEMON", raising=False)
    monkeypatch.setattr(app, "ensure", lambda d, extra=None: {"pid": 1, "port": 4321, "token": "t"})
    launched = []
    monkeypatch.setattr(open_cmd, "launch", launched.append)
    monkeypatch.setattr(open_cmd, "NATIVE", tmp_path / "none.app")
    monkeypatch.setattr(open_cmd, "BUILD", tmp_path / "no_build.sh")
    code, out, _ = run(proj, "open", "--url")
    assert code == 0 and out == 'open url="http://127.0.0.1:4321/?token=t" app=none' and not launched
    code, out, _ = run(proj, "open", "--sheet")
    assert code == 0 and "app=browser" in out and launched[-1][-1] == "http://127.0.0.1:4321/?token=t&sheet=1"
    native = tmp_path / "AnyShape.app"
    _fake_app(native)
    monkeypatch.setattr(open_cmd, "NATIVE", native)
    shown = []
    monkeypatch.setattr(open_cmd, "wait_window", lambda ctx, info, before: shown.pop(0))
    shown.append(True)
    code, out, _ = run(proj, "open")
    # the app is handed the address and token; it reads nothing from the project folder
    assert code == 0 and out == "open url=http://127.0.0.1:4321/ app=native"
    assert launched[-1] == ["open", "-a", str(native), "http://127.0.0.1:4321/?token=t"]
    shown.append(True)
    run(proj, "open", "--sheet")
    assert launched[-1][-1] == "http://127.0.0.1:4321/?token=t&sheet=1"
    shown.append(False)  # no window came: the browser opens, and the agent is told
    code, out, _ = run(proj, "open", "--sheet")
    assert code == 0 and "code=open.native" in out and out.endswith('open url="http://127.0.0.1:4321/?sheet=1" app=browser')
    assert launched[-1] == ["open", "http://127.0.0.1:4321/?token=t&sheet=1"]
    monkeypatch.setattr(open_cmd, "windows", lambda ctx, info: 1)  # a window is up: brought forward, no wait
    code, out, _ = run(proj, "open")
    assert code == 0 and out == "open url=http://127.0.0.1:4321/ app=native" and not shown
    assert launched[-1] == ["open", "-a", str(native), "http://127.0.0.1:4321/?token=t"]
    monkeypatch.setenv("ANYSHAPE_NO_DAEMON", "1")
    code, _, err = run(proj, "open")
    assert code == 1 and "ANYSHAPE_NO_DAEMON" in err


def _fake_app(app):
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "MacOS" / "AnyShape").write_text("")
    (app / "Contents" / "Info.plist").write_text("")


def test_open_builds_the_native_app_once_when_it_is_missing(proj, monkeypatch, tmp_path):
    import sys as _sys
    import anyshape.app as app
    monkeypatch.delenv("ANYSHAPE_NO_DAEMON", raising=False)
    monkeypatch.setattr(app, "ensure", lambda d, extra=None: {"pid": 1, "port": 4321, "token": "t"})
    monkeypatch.setattr(_sys, "platform", "darwin")
    monkeypatch.setattr(open_cmd.shutil, "which", lambda name: "/usr/bin/" + name)
    launched = []
    monkeypatch.setattr(open_cmd, "launch", launched.append)
    monkeypatch.setattr(open_cmd, "wait_window", lambda ctx, info, before: True)
    native = tmp_path / "dist" / "AnyShape.app"
    monkeypatch.setattr(open_cmd, "NATIVE", native)
    build = tmp_path / "build.sh"
    build.write_text(f"#!/bin/sh\necho x >> {tmp_path / 'builds'}\nmkdir -p {native}/Contents\n")  # fails halfway
    build.chmod(0o755)
    monkeypatch.setattr(open_cmd, "BUILD", build)
    code, out, _ = run(proj, "open")
    assert code == 0 and "app=browser" in out  # a half-built app is never launched
    build.write_text(f"#!/bin/sh\necho x >> {tmp_path / 'builds'}\nexit 3\n")
    code, out, _ = run(proj, "open")
    assert code == 0 and "code=open.build" in out and "app=browser" in out
    build.write_text(f"#!/bin/sh\necho x >> {tmp_path / 'builds'}\nmkdir -p {native}/Contents/MacOS\n"
                     f"touch {native}/Contents/MacOS/AnyShape {native}/Contents/Info.plist\n")
    code, out, _ = run(proj, "open")
    assert code == 0 and "app=native" in out and launched[-1][:3] == ["open", "-a", str(native)]
    run(proj, "open")
    assert (tmp_path / "builds").read_text().count("x") == 3  # built once, then reused
    import os as _os
    source = tmp_path / "AnyShape.swift"
    source.write_text("// newer than the app")
    monkeypatch.setattr(open_cmd, "SOURCE", source)
    binary = native / "Contents" / "MacOS" / "AnyShape"
    _os.utime(binary, (1, 1))  # the app predates its source: built again
    monkeypatch.setattr(open_cmd, "in_use", lambda a: a == native)
    code, out, _ = run(proj, "open")  # its window is open: the files stay, the window is used and told of
    assert code == 0 and "code=open.older" in out and "app=native" in out
    assert (tmp_path / "builds").read_text().count("x") == 3
    monkeypatch.setattr(open_cmd, "in_use", lambda a: False)
    run(proj, "open")
    assert (tmp_path / "builds").read_text().count("x") == 4
    run(proj, "open")
    assert (tmp_path / "builds").read_text().count("x") == 4  # now current


def test_every_app_verb_has_help():
    for verb in ("guide", "new", "status", "open", "stop", "view", "selection", "note", "undo", "redo"):
        h, _ = cli.doc(verb)
        assert h and len(h) < 90 and "—" not in h, verb


def test_guide_is_short_and_names_only_real_verbs(proj):
    import re
    from anyshape.commands.guide import GUIDE
    code, out, _ = run(proj, "guide")
    assert code == 0 and out == GUIDE.rstrip("\n")
    lines = GUIDE.splitlines()
    assert len(lines) < 120 and max(map(len, lines)) <= 110
    named = set(re.findall(r"(?<!from )anyshape ([a-z]+)", GUIDE))
    assert named - set(cli.VERBS) == set(), named - set(cli.VERBS)
    words = set(re.findall(r"[a-z]+", GUIDE))
    assert set(cli.VERBS) - words - {"guide"} == set(), set(cli.VERBS) - words  # every other verb is in it
    assert "—" not in GUIDE


def test_guide_example_is_valid_python_against_the_api():
    """The design in the guide runs against the real authoring API (no kernel: functions only)."""
    import textwrap
    from anyshape.commands.guide import GUIDE
    block = GUIDE.split("  from anyshape import *\n", 1)[1].split("  Joints:", 1)[0]
    src = "from anyshape import *\n" + textwrap.dedent(block).replace("...", "return True")
    ns = {"__name__": "design"}
    exec(compile(src, "guide", "exec"), ns)
    asm = ns["main"].fn()
    assert [c.name for c in asm.children] == ["base", "lid", "motor", "roll"]
    assert asm.children[1].joint.kind == "slider" and asm.children[2].spec.kind == "bought"
    assert ns["holds_a_roll"].name == "holds_a_roll"


def test_project_shows_and_changes_its_fields(proj):
    code, out, _ = run(proj, "project")
    assert code == 0 and out == "project name=p root=scene budget_usd=50"
    host = FakeHost()
    code, out, err = run(proj, "project", "budget=20", "gap=doors slam", "root=design:wedge",
                         "settings.fab.rate_set=hobby", "settings.app.idle_minutes=5", "settings.print.volume=[220,220,250]",
                         host=host)
    assert code == 0, err
    assert out == "project changed=budget_usd,gap,root,settings.fab.rate_set,settings.app.idle_minutes,settings.print.volume"
    p = Project.load(proj)
    assert (p.budget_usd, p.data["gap"], p.root_ref) == (20.0, "doors slam", "design:wedge")
    assert p.setting("fab.rate_set") == "hobby" and p.setting("app.idle_minutes") == 5
    assert p.setting("print.volume") == [220, 220, 250] and host.events == [("scene", {})]
    code, out, _ = run(proj, "project")
    assert "setting key=settings.app.idle_minutes value=5" in out
    assert run(proj, "project", "budget=-", "settings.app.idle_minutes=-", "settings.no.such=-")[0] == 0
    p = Project.load(proj)
    assert p.budget_usd is None and p.setting("app.idle_minutes") is None
    assert run(proj, "undo")[0] == 0 and Project.load(proj).budget_usd == 20.0  # one save, one undo step


@pytest.mark.parametrize("argv", [["budget"], ["budget=lots"], ["budget=-3"], ["root=wedge"], ["bugdet=3"],
                                  ["settings.x=1"], ["settings..x=1"]])
def test_project_usage_errors(proj, argv):
    code, _, err = run(proj, "project", *argv)
    assert code == 2, err
    assert Project.load(proj).budget_usd == 50
