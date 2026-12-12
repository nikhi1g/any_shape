"""The daemon records who ran each step: a command posted by the window saves by='window', one from
the command line client (it sends its working directory, or posts to /api/run) saves by='cli'."""
import json
import sys
import threading
import types

import pytest

from anyshape import app, cli
from anyshape.app.daemon import Daemon
from anyshape.project import Project

from test_app_daemon import fake_build, make_project


@pytest.fixture
def live(tmp_path, monkeypatch):
    """A daemon serving on a thread of this process, with a verb `bump` that saves through `changed`."""
    mod = types.ModuleType("anyshape.commands.bump")

    def _run(argv, ctx):
        from anyshape.commands import changed
        ctx.project.data["budget_usd"] = float(argv[0])
        changed(ctx)
        return 0
    mod.run = _run
    monkeypatch.setitem(sys.modules, "anyshape.commands.bump", mod)
    monkeypatch.setitem(cli.VERBS, "bump", "")
    d = Daemon(make_project(tmp_path), build=fake_build)
    t = threading.Thread(target=d.serve, daemon=True)
    t.start()
    yield d
    d.shutdown("test")
    t.join(10)
    assert not t.is_alive()


def post(d, path, body):
    status, raw = app.http(d.port, "POST", path, d.token, body)
    assert status == 200, raw
    r = json.loads(raw)
    assert r["code"] == 0, r
    return Project.find(d.dir).peek("undo")


def test_the_window_posts_without_cwd_and_saves_by_window(live):
    what = post(live, "/api/cmd", {"argv": ["bump", "150"], "json": True})
    assert what["by"] == "window" and what["argv"] == ["bump", "150"]


def test_the_client_sends_cwd_and_saves_by_cli(live):
    what = post(live, "/api/cmd", {"argv": ["bump", "160"], "cwd": str(live.dir)})
    assert what["by"] == "cli" and what["argv"] == ["bump", "160"]


def test_run_is_the_client_and_saves_by_cli(live):
    what = post(live, "/api/run", {"argv": ["bump", "170"], "cwd": str(live.dir), "version": live.version,
                                   "project": str(live.dir)})
    assert what["by"] == "cli"


def test_command_defaults_to_cli(live):
    assert live.command(["bump", "180"])["code"] == 0
    assert Project.find(live.dir).peek("undo")["by"] == "cli"
    assert live.command(["bump", "190"], by="window")["code"] == 0
    assert Project.find(live.dir).peek("undo")["by"] == "window"
