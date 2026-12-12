"""Every verb in cli.VERBS, run in process on a copy of examples/doorstop with hostile arguments:
no traceback, exit code 0, 1 or 2, stderr under 2 kB. Known failures are xfail and listed in docs/review/fuzz.md."""
import shutil
from pathlib import Path

import pytest

from anyshape import cli

ROOT = Path(__file__).resolve().parents[1]
HOSTILE = ["", "x" * 10_000, "--", "-h", "../x", "nan", "1e309", "-1", "é中\U0001f600", "a b/c d",
           "--no-such-flag"]
SKIP = {"open": "launches the viewer window"}
ECHO = ("the error message repeats the whole 10 kB argument, stderr is about 10 kB "
        "(docs/review/fuzz.md)")
XFAIL = {(v, 1): ECHO for v in (
    "guide new project build tree show set unset pose measure check render export draw bom make print sim calc "
    "lib shape remove config diff undo redo wire note report status stop selection").split()}


def _cases():
    for verb in cli.VERBS:
        for i, arg in enumerate(HOSTILE):
            marks = []
            if verb in SKIP:
                marks.append(pytest.mark.skip(reason=SKIP[verb]))
            elif (verb, i) in XFAIL:
                marks.append(pytest.mark.xfail(reason=XFAIL[verb, i], strict=False))
            yield pytest.param(verb, arg, id=f"{verb}-{i}", marks=marks)


@pytest.mark.parametrize("verb,arg", list(_cases()))
def test_hostile_argument(verb, arg, tmp_path, monkeypatch, capsys):
    proj = tmp_path / "doorstop"
    shutil.copytree(ROOT / "examples" / "doorstop", proj)
    monkeypatch.chdir(proj)
    monkeypatch.setenv("ANYSHAPE_NO_DAEMON", "1")
    monkeypatch.setattr("sys.stdin", None)
    code = cli.main(["--no-daemon", "-C", str(proj), verb, arg])
    out, err = capsys.readouterr()
    assert "Traceback" not in out + err
    assert code in (0, 1, 2), (code, err[-500:])
    assert len(err.encode()) < 2048, err[:500]
