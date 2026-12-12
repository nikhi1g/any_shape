"""AGENTS.md in every project: `new` writes it, `project agents` writes or refreshes it and never
overwrites a person's, `doctor` says when it is missing, and every example has it. No kernel."""
import json
import os
import re
from pathlib import Path

import pytest

from anyshape import cli
from anyshape.commands import doctor, new

ROOT = Path(__file__).resolve().parents[1]
VENDORS = re.compile(r"claude|anthropic|openai|chatgpt|\bgpt|codex|gemini|copilot|cursor|llama|mistral|"
                     r"iterm|tmux|vs ?code|\bomp\b", re.I)


def run(capsys, *argv):
    code = cli.main(["--no-daemon", *argv])
    out, err = capsys.readouterr()
    return code, out, err


def rows(out, head):
    return [r for r in map(json.loads, out.splitlines()) if r["_"] == head]


@pytest.fixture(autouse=True)
def _no_project_env(monkeypatch):
    monkeypatch.delenv("ANYSHAPE_PROJECT", raising=False)


@pytest.mark.parametrize("template", ["scene", "part", "assembly", "drone"])
def test_p_agentsfile_new_writes_agents_md(capsys, tmp_path, template):
    code, out, err = run(capsys, "-C", str(tmp_path), "new", "lamp", "--from", template)
    assert code == 0, err
    assert [ln.split()[0] for ln in out.splitlines()] == ["new"]  # nothing to say when it was simply written
    f = tmp_path / "lamp" / "AGENTS.md"
    text = f.read_text()
    assert text == new.agents_text() and new.agents_kind(f) == "current"
    assert len(text.split()) < 160, len(text.split())
    assert not VENDORS.search(text) and chr(0x2014) not in text  # no em dash
    for want in ("Any Shape", "anyshape guide --short", "`anyshape guide`", "design.py", "`out/`",
                 "anyshape.json", "window", "source", "Buy nothing", "contact no supplier"):
        assert want in text, want
    for verb in ("set", "add", "place", "shape", "build", "check", "bom", "draw", "export", "make", "report"):
        assert f"`{verb}`" in text or f"anyshape {verb}`" in text, verb
        assert verb in cli.VERBS
    for kind in ("measured", "computed", "datasheet", "estimate"):
        assert kind in text
    loop = text.index("## Loop")
    assert text.index("design.py", loop) < text.index("build", loop) < text.index("report", loop)


def test_p_agentsfile_new_keeps_a_persons_agents_md_and_says_so(capsys, tmp_path):
    d = tmp_path / "repo"
    d.mkdir()
    (d / "AGENTS.md").write_text("# My rules\nTabs, not spaces.\n")
    code, out, err = run(capsys, "-C", str(tmp_path), "--json", "new", "repo", "--from", "part")
    assert code == 0, err
    assert (d / "AGENTS.md").read_text() == "# My rules\nTabs, not spaces.\n"
    assert (d / "AGENTS.anyshape.md").read_text() == new.agents_text()
    (r,) = rows(out, "agents")
    assert r["file"] == "AGENTS.anyshape.md" and r["action"] == "written"
    assert "changed by a person" in r["why"] and "AGENTS.anyshape.md" in r["why"]


def test_p_agentsfile_project_agents_writes_refreshes_and_never_overwrites(capsys, tmp_path, monkeypatch):
    assert run(capsys, "-C", str(tmp_path), "new", "p")[0] == 0
    d = tmp_path / "p"
    f, beside = d / "AGENTS.md", d / "AGENTS.anyshape.md"

    def agents():
        code, out, err = run(capsys, "-C", str(d), "--json", "project", "agents")
        return code, (rows(out, "agents") or [None])[0], err

    f.unlink()
    assert agents()[1] == {"_": "agents", "file": "AGENTS.md", "action": "written"}
    assert f.read_text() == new.agents_text()
    assert agents()[1]["action"] == "unchanged"
    # A file this product wrote from an older text is still ours: refreshed in place.
    with monkeypatch.context() as m:
        m.setattr(new, "AGENTS", new.AGENTS.replace("Every output", "Each output"))
        old = new.agents_text()
    f.write_text(old)
    assert new.agents_kind(f) == "stale"
    assert agents()[1]["action"] == "refreshed" and f.read_text() == new.agents_text()
    # Line endings changed by a checkout do not make it a person's.
    f.write_text(new.agents_text().replace("\n", "\r\n"))
    assert new.agents_kind(f) == "current"
    # A person's edit, anywhere in it, is kept: the file is written beside it, and the row says so.
    for edit in (lambda s: s.replace("Drive it", "Run it"), lambda s: s + "Ask me first.\n",
                 lambda s: s.split("<!--")[0]):
        f.write_text(edit(new.agents_text()))
        before = f.read_text()
        code, r, _ = agents()
        assert code == 0 and f.read_text() == before
        assert r["file"] == "AGENTS.anyshape.md" and "changed by a person" in r["why"]
        assert beside.read_text() == new.agents_text()
    # Both a person's: nothing is overwritten and the command fails with what to do.
    beside.write_text("mine too\n")
    code, r, err = agents()
    assert code == 1 and r is None and "agents.kept" in err and "neither was overwritten" in err
    assert beside.read_text() == "mine too\n" and f.read_text() == before


def test_p_agentsfile_a_link_or_a_folder_named_agents_md_is_never_written_through(capsys, tmp_path):
    assert run(capsys, "-C", str(tmp_path), "new", "p")[0] == 0
    d = tmp_path / "p"
    target = tmp_path / "elsewhere.md"
    target.write_text("someone else's\n")
    (d / "AGENTS.md").unlink()
    (d / "AGENTS.md").symlink_to(target)
    assert run(capsys, "-C", str(d), "project", "agents")[0] == 0
    assert target.read_text() == "someone else's\n" and (d / "AGENTS.anyshape.md").exists()
    (d / "AGENTS.md").unlink()
    (d / "AGENTS.anyshape.md").unlink()
    (d / "AGENTS.md").mkdir()
    code, out, _ = run(capsys, "-C", str(d), "project", "agents")
    assert code == 0 and "file=AGENTS.anyshape.md" in out and (d / "AGENTS.md").is_dir()


def test_p_agentsfile_project_agents_usage(capsys, tmp_path):
    assert run(capsys, "-C", str(tmp_path), "new", "p")[0] == 0
    code, _, err = run(capsys, "-C", str(tmp_path / "p"), "project", "agents", "--force")
    assert code == 2 and "code=usage" in err
    code, _, err = run(capsys, "-C", str(tmp_path), "project", "agents")  # no project here
    assert code == 1 and "project.none" in err and not (tmp_path / "AGENTS.md").exists()
    # `agents` is the subcommand; the fields still work beside it
    assert run(capsys, "-C", str(tmp_path / "p"), "project", "budget=12")[0] == 0


def doctor_rows(capsys, monkeypatch, where):
    monkeypatch.setenv("PATH", os.devnull)
    monkeypatch.setattr(doctor, "APPS", [])
    code, out, _ = run(capsys, "-C", str(where), "--json", "doctor")
    assert code == 0
    return [r for r in rows(out, "tool") if r["name"] == "AGENTS.md"]


def test_p_agentsfile_doctor_says_when_it_is_missing(capsys, monkeypatch, tmp_path):
    assert doctor_rows(capsys, monkeypatch, tmp_path) == []  # not a project: no row
    assert run(capsys, "-C", str(tmp_path), "new", "p")[0] == 0
    d = tmp_path / "p"
    (r,) = doctor_rows(capsys, monkeypatch, d)
    assert r["found"] is True and r["state"] == "current" and "install" not in r
    (d / "AGENTS.md").unlink()
    (r,) = doctor_rows(capsys, monkeypatch, d)
    assert r["found"] is False and r["state"] == "missing" and r["install"] == "anyshape project agents"
    assert r["without"] and r["path"].endswith("AGENTS.md")
    (d / "sub").mkdir()  # from a folder inside the project, the project's file
    assert doctor_rows(capsys, monkeypatch, d / "sub")[0]["state"] == "missing"
    (d / "AGENTS.md").write_text("# Ours\nTabs.\n")  # a person's file that says nothing of the product
    (r,) = doctor_rows(capsys, monkeypatch, d)
    assert r["found"] is True and r["state"] == "person" and "AGENTS.anyshape.md" in r["install"]
    assert run(capsys, "-C", str(d), "project", "agents")[0] == 0
    (r,) = doctor_rows(capsys, monkeypatch, d)
    assert r["install"] == "add a line to AGENTS.md: Read AGENTS.anyshape.md"
    (d / "AGENTS.md").write_text("# Ours\nRead AGENTS.anyshape.md: it says how to drive anyshape.\n")
    (r,) = doctor_rows(capsys, monkeypatch, d)
    assert r["state"] == "person" and "install" not in r


def test_p_agentsfile_every_example_has_the_current_file():
    dirs = sorted(p for p in (ROOT / "examples").iterdir() if (p / "anyshape.json").is_file())
    assert len(dirs) >= 10
    for d in dirs:
        assert new.agents_kind(d / "AGENTS.md") == "current", f"{d.name}: anyshape -C {d} project agents"


def test_p_agentsfile_usage_and_guide_lines(capsys):
    assert cli.VERBS["project"].endswith("| agents")
    code, out, _ = run(capsys, "project", "--help")
    assert code == 0 and "agents" in out and "AGENTS.anyshape.md" in out
    for doc in ("docs/guide.md", "tools/docs/guide_src.md"):
        text = (ROOT / doc).read_text()
        assert "anyshape project agents" in text and "AGENTS.anyshape.md" in text, doc
    assert "| agents" in (ROOT / "docs" / "design.md").read_text()
