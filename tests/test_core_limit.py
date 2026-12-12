import io
import re
import time

from anyshape.core import limit


def slow(s):
    time.sleep(s)
    return "done"


def test_timeout_kills_and_reports():
    t = time.monotonic()
    out, f = limit.run(slow, 5, limit=0.5)
    assert out is None and [x.code for x in f] == ["build.timeout"]
    assert time.monotonic() - t < 3


def test_within_limit_and_default_in_process():
    assert limit.run(slow, 0, limit=5) == ("done", [])
    assert limit.run(slow, 0) == ("done", [])
    assert limit.limit_s({}) == 120 and limit.limit_s({"build": {"limit_s": 3}}) == 3


def die():
    import os
    os._exit(3)


def test_p_rev3_a_child_that_dies_is_a_finding_not_a_traceback():
    out, f = limit.run(die, limit=5)
    assert out is None and [x.code for x in f] == ["build.crashed"] and "exit 3" in f[0].msg


# -- the build under build.limit_s: headless and through the application's command path ----------

SPIN = """
from anyshape import Assembly, assembly

@assembly
def main():
    n = 0
    while True:
        n += 1
"""

QUICK = """
from anyshape import Assembly, assembly

@assembly
def main():
    print("hello from the design")
    return Assembly()
"""

DIE = """
import os
from anyshape import assembly

@assembly
def main():
    os._exit(3)
"""


def limited(make_project, src, s=1, root="design:main"):
    return make_project({"design.py": src}, root=root, settings={"build": {"limit_s": s}})


def ready():
    """Start the forkserver first when this process uses one (the kernel is loaded by an earlier test):
    its one start per process is not the design's time."""
    if limit._context().get_start_method() == "forkserver":
        from multiprocessing import forkserver
        forkserver.ensure_running()


def timeout_line(lines):
    (ln,) = [x for x in lines if "build.timeout" in x]
    assert re.search(r"stopped at design\.py:\d+ in main", ln), ln
    return ln


def test_p_limit_the_setting_is_opt_in(make_project):
    def lim(**settings):
        return limit.configured(make_project(settings=settings))
    assert lim() is None and lim(build={}) is None and lim(build={"limit_s": 0}) is None
    assert lim(build={"limit_s": 2.5}) == 2.5 and lim(build={"limit_s": "x"}) == limit.DEFAULT_S
    assert lim(build=7) is None


def test_p_limit_a_design_that_never_returns_is_a_timeout_headless(make_project, run):
    proj = limited(make_project, SPIN)
    ready()
    t = time.monotonic()
    code, out, err = run(proj, "build")
    assert time.monotonic() - t < 1 + 2
    assert code == 1
    timeout_line(out + err)


def test_p_limit_through_the_app_the_process_lives_on(make_project):
    from anyshape.app.daemon import Daemon
    proj = limited(make_project, SPIN)
    d = Daemon(proj.dir, log=io.StringIO())  # no build= : the application's own build path
    ready()
    try:
        t = time.monotonic()
        r = d.command(["build"])
        assert time.monotonic() - t < 1 + 2
        assert r["code"] == 1
        timeout_line((r["out"] + r["err"]).splitlines())
        t = time.monotonic()  # the stopped design is kept until a file changes: no second wait
        assert d.command(["build"])["code"] == 1 and time.monotonic() - t < 0.9
    finally:
        d.server.server_close()


def test_p_limit_within_the_limit_the_design_is_whole_and_prints_once(make_project, capfd):
    from anyshape.core import build
    d = build(limited(make_project, QUICK, 30))
    assert not [f for f in d.findings if f.code in ("build.timeout", "build.crashed")]
    assert d.root.definition == "design:main" and d.rev
    assert capfd.readouterr().err.count("hello from the design") == 1


def test_p_limit_a_design_that_ends_its_process_is_a_finding_and_this_one_lives(make_project):
    from anyshape.core import build
    d = build(limited(make_project, DIE, 30))
    assert [f.code for f in d.findings] == ["build.crashed"] and "exit 3" in d.findings[0].msg


BOOL = """
from anyshape import part

@part
def plate():
    from build123d import Box, Cylinder
    return Box(20, 20, 4) - Cylinder(3, 4)
"""


def test_p_limit_a_warm_kernel_still_builds_in_the_child(make_project):
    # The application's kernel has run booleans before; its thread pool does not survive a fork, so a
    # child forked from it waited forever on the next boolean (every build was build.timeout).
    from build123d import Box, Cylinder
    assert (Box(2, 2, 2) - Cylinder(0.5, 2)).volume > 0
    from anyshape.core import build
    d = build(limited(make_project, BOOL, 30, "design:plate"))
    assert not [f for f in d.findings if f.code in ("build.timeout", "build.crashed")], d.findings
    assert d.root.shape_key and d.stats["hits"] >= 1  # the child's shape, read back here from the disk cache


def test_p_limit_a_serving_application_stops_the_loop_and_answers_again(make_project):
    # Serving means threads, so the build's child comes from the forkserver from the first build on.
    import json
    import threading
    from anyshape import app
    from anyshape.app.daemon import Daemon
    proj = limited(make_project, SPIN)
    d = Daemon(proj.dir, log=io.StringIO())
    th = threading.Thread(target=d.serve, daemon=True)
    th.start()
    try:
        assert limit._context().get_start_method() == "forkserver"
        ready()
        t = time.monotonic()
        status, raw = app.http(d.port, "POST", "/api/cmd", d.token, {"argv": ["build"]}, timeout=30)
        assert time.monotonic() - t < 1 + 2
        r = json.loads(raw)
        assert status == 200 and r["code"] == 1
        timeout_line((r["out"] + r["err"]).splitlines())
        status, raw = app.http(d.port, "POST", "/api/cmd", d.token, {"argv": ["status"]}, timeout=30)
        assert status == 200 and json.loads(raw)["code"] == 0  # still answering
    finally:
        d.shutdown("test")
        th.join(10)
    assert not th.is_alive()
