"""`new --from drone|car|arm|board|plane|robot` copies a finished example that builds with 0 errors.
Run through tools/slot."""
import json
import os
import subprocess
import sys

import pytest

from anyshape import app, cli
from anyshape.commands.new import STARTS


def test_list(capsys):
    assert cli.main(["--no-daemon", "new", "--list"]) == 0
    out = capsys.readouterr().out
    for k in ("scene", "part", "assembly", *STARTS):
        assert k in out


@pytest.mark.parametrize("t", list(STARTS))
def test_start_builds(t, tmp_path):
    assert cli.main(["--no-daemon", "-C", str(tmp_path), "new", "mine", "--from", t, "--budget", "77",
                     "--gap", "g"]) == 0
    d = tmp_path / "mine"
    j = json.loads((d / "anyshape.json").read_text())
    assert (j["name"], j["gap"], j["budget_usd"]) == ("mine", "g", 77.0)
    assert j["root"] == "design:mine" and "def mine(" in (d / "design.py").read_text()
    assert (d / "design.py").exists() and not (d / "out").exists() and not (d / "README.md").exists()
    env = {**os.environ, "PYTHONPATH": str(app.PKG.parent)}
    r = subprocess.run([sys.executable, "-m", "anyshape", "--no-daemon", "--json", "-C", str(d), "build"],
                       capture_output=True, text=True, timeout=300, env=env)
    assert r.returncode == 0 and '"errors":0' in r.stdout.replace(" ", ""), r.stdout[-2000:] + r.stderr[-2000:]


def test_name_already_in_design(tmp_path):
    """NAME equal to a function already in the drone design keeps the example's root, which resolves and builds."""
    assert cli.main(["--no-daemon", "-C", str(tmp_path), "new", "frame", "--from", "drone"]) == 0
    d = tmp_path / "frame"
    j = json.loads((d / "anyshape.json").read_text())
    mod, _, func = j["root"].partition(":")
    src = (d / "design.py").read_text()
    assert func != "frame" and f"def {func}(" in src and src.count("def frame(") == 1
    env = {**os.environ, "PYTHONPATH": str(app.PKG.parent)}
    r = subprocess.run([sys.executable, "-m", "anyshape", "--no-daemon", "--json", "-C", str(d), "build"],
                       capture_output=True, text=True, timeout=300, env=env)
    assert r.returncode == 0 and '"errors":0' in r.stdout.replace(" ", ""), r.stdout[-2000:] + r.stderr[-2000:]
