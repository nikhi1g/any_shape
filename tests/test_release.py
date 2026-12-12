"""tools/release and tools/publish: the parts that decide, without building an app."""
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def tool(name):
    loader = SourceFileLoader(name, str(ROOT / "tools" / name))
    module = module_from_spec(spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


def test_a_release_takes_the_unreleased_lines_and_refuses_none():
    release = tool("release")
    text = "# C\n\n## Unreleased\n\n- a\n\n## 0.1.0 - d\n\n- b\n"
    assert release.dated(text, "0.2.0", "e") == "# C\n\n## Unreleased\n\n## 0.2.0 - e\n\n- a\n\n## 0.1.0 - d\n\n- b\n"
    with pytest.raises(SystemExit):
        release.dated("## Unreleased\n\n## 0.1.0 - d\n\n- b\n", "0.2.0", "e")
    assert release.numbers("0.10.0") > release.numbers("0.9.1")
    for bad in ("1.0", "1.0.0-dev", "v1.0.0", "01.0.0"):
        with pytest.raises(SystemExit):
            release.numbers(bad)


def test_the_gate_names_what_is_personal_and_passes_examples(tmp_path):
    from PIL import Image
    from PIL.PngImagePlugin import PngInfo
    publish = tool("publish")
    marks = {"the user name": publish.re.compile(rb"(?<![A-Za-z0-9])zebulon(?![A-Za-z0-9])", publish.re.I)}
    (tmp_path / "fine.md").write_text("someone@example.com and zebulons")
    assert publish.gate(tmp_path, marks) == []
    note = PngInfo()
    note.add_text("Author", "Zebulon " * 50, zip=True)  # compressed: not in the file's own bytes
    Image.new("RGB", (4, 4)).save(tmp_path / "p.png", pnginfo=note)
    (tmp_path / "mail.txt").write_text("write to someone" + "@somewhere.org")
    (tmp_path / "lib.so").write_bytes(b"\0\1/home/zebulon/x\0")
    (tmp_path / "zebulon").write_text("")
    assert {b.split(":")[0] for b in publish.gate(tmp_path, marks)} == {"p.png", "mail.txt", "lib.so", "zebulon"}


def test_the_public_tree_leaves_the_private_files_out():
    publish = tool("publish")
    for private in ("docs/tools/out/x", "tools/mail", "examples/a/report.md"):
        assert publish.PRIVATE.search(private)
    assert not any("HANDOFF.md".startswith(a) or "docs/research/x".startswith(a) or "AGENTS.md" == a for a in publish.PUBLIC)
