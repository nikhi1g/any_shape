"""A requirement that hangs is cut off by check.requirement_s and reported; the rest still run."""
import subprocess
import sys
import threading
import time

from anyshape import check
from anyshape.api import requirement
from anyshape.model import Design, Node


class Settings:
    def __init__(self, **kv):
        self.kv = kv

    def setting(self, key, default):
        return self.kv.get(key, default)


def design(reqs, **kv):
    return Design(Settings(**kv), Node("", "d", "assembly", children=[]), findings=[],
                  requirements=list(reqs))


def test_hung_requirement_times_out_and_others_run():
    stop = threading.Event()

    @requirement
    def hangs(d):
        stop.wait(60)
        return True

    @requirement
    def quick(d):
        return True

    t0 = time.monotonic()
    fs = check.run(design([hangs, quick], **{"check.requirement_s": 0.2}), only="requirements")
    stop.set()
    assert time.monotonic() - t0 < 5
    got = [(f.severity, f.code) for f in fs]
    assert got == [("error", "requirement.timeout"), ("info", "requirement.ok")]
    assert "hangs" in fs[0].msg


def test_default_limit_is_30_s_and_errors_still_reported():
    @requirement
    def boom(d):
        raise ValueError("x")

    fs = check.run(design([boom]), only="requirements")
    assert [(f.severity, f.code) for f in fs] == [("error", "requirement.error")]


def test_hung_requirement_does_not_block_exit():
    code = (
        "import time\n"
        "from anyshape import check\n"
        "from anyshape.model import Design, Node\n"
        "class S:\n"
        "    def setting(self, k, d): return 0.1 if k == 'check.requirement_s' else d\n"
        "def hang(d): time.sleep(600)\n"
        "fs = check.run(Design(S(), Node('', 'd', 'assembly', children=[]), findings=[],"
        " requirements=[hang]), only='requirements')\n"
        "print(fs[0].code)\n"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "requirement.timeout"


def test_an_exit_that_is_not_an_exception_is_an_error_not_a_timeout():
    class Stop(BaseException):
        pass

    @requirement
    def stops(d):
        raise Stop("asked to stop")

    t0 = time.monotonic()
    (f,) = check.run(design([stops], **{"check.requirement_s": 5}), only="requirements")
    assert time.monotonic() - t0 < 2
    assert (f.severity, f.code) == ("error", "requirement.error") and "Stop: asked to stop" in f.msg


def test_a_bad_limit_falls_back_to_the_default_and_the_requirements_still_run():
    @requirement
    def fails(d):
        return False

    for bad in (0, -1, float("nan"), "soon", None):
        fs = check.run(design([fails], **{"check.requirement_s": bad}), only="requirements")
        assert [(f.severity, f.code) for f in fs] == [("error", "requirement.fail"), ("warn", "requirement.limit")], bad
        assert "30 s used" in fs[1].msg
    fs = check.run(design([fails], **{"check.requirement_s": float("inf")}), only="requirements")  # no limit
    assert [(f.severity, f.code) for f in fs] == [("error", "requirement.fail")]
    assert check.run(design([], **{"check.requirement_s": "soon"}), only="requirements") == []


def test_requirements_left_running_are_bounded(monkeypatch):
    from anyshape.check import requirements as R
    monkeypatch.setattr(R, "MAX_HUNG", 2)
    stop = threading.Event()

    def hang(d):
        stop.wait(60)
        return True

    try:
        fs = check.run(design([hang, hang, hang], **{"check.requirement_s": 0.05}), only="requirements")
        assert [f.code for f in fs] == ["requirement.timeout"] * 3
        assert sum("did not finish" in f.msg for f in fs) == 2 and sum("not run: 2 requirements" in f.msg for f in fs) == 1
        assert R._hung() == 2  # the third was never started
    finally:
        stop.set()
    t0 = time.monotonic()
    while R._hung() and time.monotonic() - t0 < 5:
        time.sleep(0.01)
    assert R._hung() == 0  # they ended, and are forgotten

    @requirement
    def quick(d):
        return True

    assert [f.code for f in check.run(design([quick]), only="requirements")] == ["requirement.ok"]
