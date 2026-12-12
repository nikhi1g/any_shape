"""core: design code that interrupts, prints or builds nothing (review R10, R11, R12)."""
from __future__ import annotations

import pytest

from anyshape.core import build

SRC = '''
from anyshape import Assembly, P, assembly, part


@part
def good(w=10.0):
    from build123d import Box
    return Box(w, w, w)


@part
def rude(mode=P("kbd", choices=("kbd", "ok"))):
    if mode == "kbd":
        raise KeyboardInterrupt
    from build123d import Box
    return Box(1, 1, 1)


@part
def chatty(w=11.0):
    print("hello from a part")
    from build123d import Box
    return Box(w, w, w)


@part
def nothing():
    from build123d import Box
    return Box(10, 10, 10) - Box(20, 20, 20)


@assembly
def main():
    a = Assembly()
    a.add("g", good())
    a.add("r", rude())
    a.add("c", chatty())
    a.add("e", nothing())
    return a
'''


def test_design_code_cannot_stop_the_build_print_into_records_or_be_empty_quietly(make_project, capsys):
    p = make_project({"design.py": SRC}, root="design:main")
    for _ in range(2):  # the second build comes from the cache and says the same
        d = build(p)
        f = {x.path: x for x in d.findings if x.severity != "info"}
        assert f["r"].code == "build.error" and "KeyboardInterrupt" in f["r"].msg
        assert f["e"].code == "build.empty" and f["e"].severity == "error" and d.node("e").shape_key is None
        assert d.node("g").shape_key and set(f) == {"r", "e"}
    out, err = capsys.readouterr()
    assert "hello from a part" not in out and "hello from a part" in err


def test_a_real_interrupt_still_stops_the_build(make_project):
    src = SRC.replace('raise KeyboardInterrupt', 'import os, signal, time\n        os.kill(os.getpid(), signal.SIGINT)\n        time.sleep(1)')
    p = make_project({"design.py": src}, root="design:main")
    with pytest.raises(KeyboardInterrupt):
        build(p)
    import signal
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler  # put back as it was


def test_a_stop_that_is_not_design_code_passes_through(make_project):
    class Stop(BaseException):  # as the daemon's own stop on SIGTERM
        pass
    import builtins
    builtins._anyshape_test_stop = Stop
    try:
        src = SRC.replace("raise KeyboardInterrupt", "import builtins\n        raise builtins._anyshape_test_stop()")
        with pytest.raises(Stop):
            build(make_project({"design.py": src}, root="design:main"))
    finally:
        del builtins._anyshape_test_stop


def test_a_project_inside_a_project_is_its_own(make_project):
    p = make_project({"design.py": SRC, "variant/design.py": SRC, "variant/anyshape.json": "{}"}, root="design:main")
    assert [x.name for x in p.sources()] == ["design.py"]


def test_history_strays_and_a_read_only_folder(make_project, tmp_path):
    import os
    import stat
    from anyshape.project import Project, ProjectError
    p = make_project({"design.py": SRC}, root="design:main")
    p.data["budget_usd"] = 5
    p.save()
    (p.state / "history" / "undo" / "zz-stray.json").write_text("{}")
    assert p.undo() and Project.load(p.dir).data["root"] == "design:main"
    ro = tmp_path / "ro"
    q = Project(ro, {"name": "ro"})
    q.save()
    os.chmod(ro, stat.S_IRUSR | stat.S_IXUSR)
    try:
        q.data["budget_usd"] = 1
        with pytest.raises(ProjectError) as e:
            q.save()
        assert e.value.code == "project.readonly"
    finally:
        os.chmod(ro, stat.S_IRWXU)


def test_a_loose_item_keeps_its_electrical_keywords(make_project):
    src = SRC.replace('a.add("g", good())', 'a.add("g", good())\n    a.add("plug", buy("odd_plug_xyz", price=1.0, role="plug", pins={"out": {"type": "power_out"}}))')
    src = src.replace("from anyshape import Assembly, P, assembly, part", "from anyshape import Assembly, P, assembly, buy, part")
    d = build(make_project({"design.py": src}, root="design:main"))
    plug = d.node("plug")
    assert plug.meta["loose"] and plug.meta["role"] == "plug" and "out" in plug.meta["pins"]


def test_an_empty_shape_cached_by_an_older_evaluator_is_made_again(make_project, monkeypatch):
    from anyshape.core import evaluate
    p = make_project({"design.py": SRC}, root="design:main")
    with monkeypatch.context() as m:  # the evaluator before KEY_VERSION 2: no emptiness check
        m.setattr(evaluate, "KEY_VERSION", "1")
        m.setattr(evaluate, "empty", lambda shape: [])
        assert build(p).node("e").shape_key is not None
    d = build(p)
    assert d.node("e").shape_key is None and any(f.code == "build.empty" for f in d.findings)
