"""Security properties of the application, one test per finding in docs/security.md. Pure Python:
no daemon is started here (tests/test_app_daemon.py drives a live one for Host, Origin and token)."""
import os
import re
from pathlib import Path

import pytest

from anyshape.app.daemon import safe_join
from anyshape.direct import ops
from anyshape.report.doc import Link, safe_links
from anyshape.report.write import _cell

ROOT = Path(__file__).resolve().parents[1]


def test_files_are_served_only_from_inside_the_folder(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "a.txt").write_text("a")
    (tmp_path / "design.py").write_text("x = 1")
    (out / "leak").symlink_to(tmp_path / "design.py")
    assert safe_join(out, "a.txt") == (out / "a.txt").resolve()
    assert safe_join(out, "../design.py") is None
    assert safe_join(out, "/etc/passwd") is None or safe_join(out, "/etc/passwd").is_relative_to(out.resolve())
    assert safe_join(out, "leak") is None  # a link that leaves the folder
    assert safe_join(out, "a.txt\x00.png") is None


def test_daemon_binds_loopback_and_checks_host_origin_token():
    src = (ROOT / "anyshape/app/daemon.py").read_text()
    assert 'Server(("127.0.0.1", port)' in src
    assert "0.0.0.0" not in src
    assert "app.hosts" in src and "app.origins" in src and "hmac.compare_digest" in src
    assert "0o600" in src  # daemon.json, which holds the token, is the owner's alone


def test_window_accepts_only_loopback_urls():
    swift = (ROOT / "macos/AnyShape.swift").read_text()
    assert re.search(r'guard u\.scheme == "http", \["127\.0\.0\.1", "localhost"\]\.contains\(u\.host', swift)


def test_no_shell_strings_in_subprocess_calls():
    bad = []
    for f in (ROOT / "anyshape").rglob("*.py"):
        t = f.read_text(errors="replace")
        if re.search(r"shell\s*=\s*True|os\.system\(|os\.popen\(", t):
            bad.append(str(f.relative_to(ROOT)))
    assert bad == []


def test_report_links_with_a_script_address_become_text():
    blocks = [("table", ["a"], [[Link("x", "javascript:alert(1)")], [Link("y", "https://example.com/p")]])]
    rows = safe_links(blocks)[0][2]
    assert rows[0][0] == "x" and isinstance(rows[1][0], Link)
    assert "<script>" not in _cell("<script>alert(1)</script>", ROOT)
    assert "&lt;script&gt;" in _cell("<script>alert(1)</script>", ROOT)


def test_import_refuses_a_path_out_of_the_project():
    for bad in ("../x.step", "/etc/x.step"):
        with pytest.raises(ops.OpError):
            ops.check({"op": "import", "file": bad})


def test_import_refuses_a_link_out_of_the_project(tmp_path):
    proj, other = tmp_path / "p", tmp_path / "q"
    proj.mkdir(), other.mkdir()
    (other / "x.step").write_text("ISO-10303-21;")
    (proj / "x.step").symlink_to(other / "x.step")
    o = ops.check({"op": "import", "file": "x.step"})
    with pytest.raises(ops.OpError, match="leads out"):
        ops.tool_expr(o, {"base_dir": str(proj)})


def test_import_refuses_a_file_too_large_with_a_clear_error(tmp_path):
    big = tmp_path / "big.step"
    with open(big, "wb") as f:
        f.truncate(ops.IMPORT_MAX_BYTES + 1)  # sparse: no disk used
    o = ops.check({"op": "import", "file": "big.step"})
    with pytest.raises(ops.OpError, match="MB"):
        ops.tool_expr(o, {"base_dir": str(tmp_path)})


def test_config_names_cannot_leave_the_project():
    src = (ROOT / "anyshape/commands/config.py").read_text()
    assert 're.fullmatch(r"[A-Za-z0-9_\\-]+", name)' in src


def test_design_code_is_read_from_the_project_only():
    src = (ROOT / "anyshape/app/daemon.py").read_text()
    assert "sys.path[:] = [x for x in sys.path if x not in" in src
