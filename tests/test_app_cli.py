"""cli.main: global flags, the verb table, help without the kernel, unknown verbs; the `new` verb."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from anyshape import cli
from anyshape.project import Project

ROOT = Path(__file__).resolve().parents[1]


def run(capsys, *argv):
    code = cli.main(["--no-daemon", *argv])
    out, err = capsys.readouterr()
    return code, out, err


def test_parse_global_flags():
    o, verb, rest = cli.parse(["-C", "/tmp/x", "--json", "--no-daemon", "tree", "--depth", "2"])
    assert (o.dir, o.json, o.no_daemon, verb, rest) == ("/tmp/x", True, True, "tree", ["--depth", "2"])
    o, verb, rest = cli.parse(["-C/tmp/y", "show", "-C"])  # flags after the verb belong to the verb
    assert (o.dir, verb, rest) == ("/tmp/y", "show", ["-C"])
    o, verb, rest = cli.parse(["calc", "wheel_drive", "m=113", "--json"])  # --json means it anywhere
    assert (o.json, verb, rest) == (True, "calc", ["wheel_drive", "m=113"])
    o, verb, rest = cli.parse(["batch", "--", "--json"])  # after --, it is a batch line's
    assert (o.json, rest) == (False, ["--", "--json"])
    with pytest.raises(ValueError, match="did you mean --json"):
        cli.parse(["--jsno", "tree"])
    with pytest.raises(ValueError, match="needs a directory"):
        cli.parse(["-C"])


def test_verb_table_covers_the_contract():
    design = (ROOT / "docs" / "design.md").read_text()
    beyond = {"batch", "project"}  # the app's additions, mailed to the contract's owner
    for verb in set(cli.VERBS) - beyond:
        assert f"\n{verb}" in design or f"`{verb}`" in design or f" {verb} " in design, verb
    for verb in ("build", "tree", "shape", "add", "place", "config", "undo", "redo", "wire", "report"):
        assert verb in cli.VERBS


def test_every_flag_a_command_names_is_in_its_verb_line():
    """A flag in a command's own usage string or argparse table is on its line in cli.VERBS, so
    `anyshape --help`, completion and the guide name every flag the command takes ('make
    --package' was accepted and documented but missing here). The sub-verb lines (sim, shape,
    view) too: `sim` also reads its statics module. Every verb takes --help, said once."""
    import ast
    import re
    flag = re.compile(r"(?<![\w-])--[a-z][a-z0-9-]*")
    missing = {}
    also = {"sim": [ROOT / "anyshape" / "sim" / "struct_cli.py"]}
    for f in sorted((ROOT / "anyshape" / "commands").glob("*.py")):
        line = cli.VERBS.get(f.stem)
        if line is None:
            continue
        named = set()
        for n in (n for g in [f, *also.get(f.stem, [])] for n in ast.walk(ast.parse(g.read_text()))):
            if isinstance(n, ast.Assign) and any(getattr(t, "id", "").lower().startswith("usage") for t in n.targets):
                named |= {x for s in ast.walk(n.value) if isinstance(s, ast.Constant) and isinstance(s.value, str)
                          for x in flag.findall(s.value)}
            if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "add_argument":
                named |= {a.value for a in n.args if isinstance(a, ast.Constant) and str(a.value).startswith("--")}
            if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "fail" and n.args \
                    and getattr(n.args[0], "value", "") == "usage":
                hint = next((k.value for k in n.keywords if k.arg == "hint"), n.args[2] if n.args[2:] else None)
                if isinstance(hint, ast.Constant) and "[" in str(hint.value):  # a hint that spells the grammar out
                    named |= set(flag.findall(str(hint.value)))
        if gap := sorted(named - set(flag.findall(line)) - {"--help"}):
            missing[f.stem] = gap
    assert not missing, missing


def test_every_usage_error_exits_2():
    """Exit codes are one grammar: 0 ok, 1 findings or a failure, 2 usage. A `ctx.fail("usage", ...)`
    in a command returns 2."""
    import ast
    wrong = []
    for f in sorted((ROOT / "anyshape" / "commands").glob("*.py")):
        for n in ast.walk(ast.parse(f.read_text())):
            if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "fail" and n.args \
                    and getattr(n.args[0], "value", "") == "usage":
                status = next((k.value for k in n.keywords if k.arg == "status"), n.args[3] if n.args[3:] else None)
                if getattr(status, "value", None) != 2:
                    wrong.append(f"{f.name}:{n.lineno}")
    assert not wrong, wrong


def test_no_import_cycle_at_module_level():
    """The imports at the top of the modules under anyshape/ form no cycle (imports inside functions
    are free to point back: they run after every module has loaded)."""
    import ast
    import graphlib
    mods = {}
    for f in (ROOT / "anyshape").rglob("*.py"):
        parts = list(f.relative_to(ROOT).with_suffix("").parts)
        mods[".".join(parts[:-1] if parts[-1] == "__init__" else parts)] = f
    graph = {}
    for m, f in mods.items():
        here = m.split(".") if f.name == "__init__.py" else m.split(".")[:-1]
        deps = set()
        for n in ast.parse(f.read_text()).body:
            if isinstance(n, ast.Import):
                names = [a.name for a in n.names]
            elif isinstance(n, ast.ImportFrom):
                base = ".".join(here[:len(here) - n.level + 1] + [n.module or ""]).strip(".") if n.level else n.module
                names = [f"{base}.{a.name}" for a in n.names] + [base]
            else:
                continue
            deps |= {x for x in names if x in mods and x != m}
        graph[m] = deps
    graphlib.TopologicalSorter(graph).prepare()  # raises CycleError naming the cycle


def test_no_library_module_imports_a_command():
    """Commands call the library, never the reverse: a library module that needs a command's code
    gets it moved into the library (as `bom.write_csv` was, from commands/bom.py)."""
    import re
    lib = [f for f in (ROOT / "anyshape").rglob("*.py")
           if "commands" not in f.relative_to(ROOT).parts and f.name not in ("cli.py", "__main__.py")]
    bad = [str(f.relative_to(ROOT)) for f in lib
           if re.search(r"from (\.\.?|anyshape\.)commands\b|import anyshape\.commands", f.read_text())]
    assert not bad, bad


def test_help_lists_every_verb_without_the_kernel():
    code = ("import sys; from anyshape import cli; rc = cli.main(['--help']); "
            "heavy = [m for m in ('build123d', 'OCP', 'numpy', 'vtk', 'anyshape.core') if m in sys.modules]; "
            "print('HEAVY', heavy); sys.exit(rc)")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                       env={**os.environ, "ANYSHAPE_NO_DAEMON": "1"})
    assert r.returncode == 0, r.stderr
    assert "HEAVY []" in r.stdout
    listed = {ln.split()[0] for ln in r.stdout.splitlines() if ln.startswith("  ")}
    assert listed == set(cli.VERBS)
    assert "create a project folder" in r.stdout  # HELP read from commands/new.py


def test_help_json_and_verb_help(capsys):
    code, out, _ = run(capsys, "--json", "--help")
    rows = [json.loads(ln) for ln in out.splitlines()]
    assert code == 0 and {r["name"] for r in rows} == set(cli.VERBS)
    assert next(r for r in rows if r["name"] == "new")["built"] is True
    code, out, _ = run(capsys, "new", "--help")
    assert code == 0 and out.startswith("usage: anyshape new NAME")
    code, out, _ = run(capsys, "help", "new")
    assert code == 0 and "create a project folder" in out
    # help asked anywhere among the arguments is help: no picture in a file named --help, no project needed
    code, out, _ = run(capsys, "view", "shot", "--help")
    assert code == 0 and out.startswith("usage: anyshape view") and "without the panels" in out
    code, out, _ = run(capsys, "export", "quad", "-h")
    assert code == 0 and out.startswith("usage: anyshape export")
    assert cli.asks_help(["a", "--help"]) and not cli.asks_help(["--", "--help"]) and not cli.asks_help(["a"])


def test_no_verb_is_usage(capsys):
    code, out, _ = run(capsys)
    assert code == 2 and "usage: anyshape" in out


def test_unknown_verb_suggests(capsys):
    code, _, err = run(capsys, "biuld")
    assert code == 2 and "unknown verb" in err and "did you mean build" in err
    code, _, err = run(capsys, "zzzzzz")
    assert code == 2 and "anyshape --help" in err


def test_bad_flag_is_usage(capsys):
    code, _, err = run(capsys, "--frobnicate", "tree")
    assert code == 2 and err.startswith("error code=usage")


def test_missing_and_broken_verbs(capsys, monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "COMMANDS", tmp_path)
    monkeypatch.setitem(cli.VERBS, "nosuchverb", "")
    code, _, err = run(capsys, "nosuchverb")
    assert code == 1 and "verb.missing" in err


def test_a_crashing_verb_is_a_row_not_a_traceback(capsys, monkeypatch):
    import types
    mod = types.ModuleType("anyshape.commands.boom")
    mod.run = lambda argv, ctx: 1 / 0
    monkeypatch.setitem(sys.modules, "anyshape.commands.boom", mod)
    monkeypatch.setitem(cli.VERBS, "boom", "")
    code, _, err = run(capsys, "boom")
    assert code == 1 and "code=crash" in err and "ZeroDivisionError" in err


def test_argparse_exit_inside_a_verb_is_an_exit_code(capsys, monkeypatch):
    import types
    mod = types.ModuleType("anyshape.commands.argy")

    def _run(argv, ctx):
        raise SystemExit(2)
    mod.run = _run
    monkeypatch.setitem(sys.modules, "anyshape.commands.argy", mod)
    monkeypatch.setitem(cli.VERBS, "argy", "")
    assert run(capsys, "argy")[0] == 2


def test_no_project_is_a_clear_error(capsys, tmp_path, monkeypatch):
    import types
    mod = types.ModuleType("anyshape.commands.needs")
    mod.run = lambda argv, ctx: ctx.project and 0
    monkeypatch.setitem(sys.modules, "anyshape.commands.needs", mod)
    monkeypatch.setitem(cli.VERBS, "needs", "")
    monkeypatch.delenv("ANYSHAPE_PROJECT", raising=False)
    code, _, err = run(capsys, "-C", str(tmp_path), "needs")
    assert code == 1 and "project.none" in err and "anyshape new NAME" in err


# -- new -----------------------------------------------------------------------------------
def load_defs(d: Path) -> dict:
    """Execute design.py the way the evaluator does (its own namespace); no kernel is touched."""
    ns = {"__name__": "design"}
    exec(compile((d / "design.py").read_text(), str(d / "design.py"), "exec"), ns)
    return ns


@pytest.mark.parametrize("template,root", [("scene", "scene"), ("part", "design:thing"),
                                           ("assembly", "design:thing")])
def test_new_templates(capsys, tmp_path, template, root):
    code, out, err = run(capsys, "-C", str(tmp_path), "new", "thing", "--from", template,
                         "--budget", "400", "--gap", "doors slam shut")
    assert code == 0, err
    d = tmp_path / "thing"
    p = Project.load(d)
    assert (p.name, p.root_ref, p.budget_usd, p.data["gap"]) == ("thing", root, 400.0, "doors slam shut")
    assert ".anyshape/" in (d / ".gitignore").read_text() and "out/" in (d / ".gitignore").read_text()
    assert out.startswith("new ") and f"root={root}" in out
    if template == "scene":
        assert not (d / "design.py").exists()
    else:
        ns = load_defs(d)
        main = ns["thing"]
        assert main.kind == ("made" if template == "part" else "assembly")
        assert main.resolve({})  # every default is in range
        assert main.doc


def test_new_assembly_template_runs_its_assembly_function(tmp_path, capsys):
    run(capsys, "-C", str(tmp_path), "new", "a", "--from", "assembly")
    ns = load_defs(tmp_path / "a")
    asm = ns["a"].fn(height=200.0)
    assert [c.name for c in asm.children] == ["base", "arm"]
    assert asm.children[1].joint.kind == "revolute" and asm.children[1].spec.params == {"length": 200.0}


def test_new_refuses_to_overwrite(capsys, tmp_path):
    assert run(capsys, "-C", str(tmp_path), "new", "x")[0] == 0
    code, _, err = run(capsys, "-C", str(tmp_path), "new", "x", "--from", "part")
    assert code == 1 and "already exists" in err


def test_new_usage_errors(capsys, tmp_path):
    assert run(capsys, "-C", str(tmp_path), "new")[0] == 2
    code, _, err = run(capsys, "-C", str(tmp_path), "new", "x", "--from", "spaceship")
    assert code == 2 and "scene, part, assembly" in err
    assert run(capsys, "-C", str(tmp_path), "new", "x", "--budget", "-5")[0] == 2
    assert not (tmp_path / "x").exists()


def test_python_dash_m(tmp_path):
    r = subprocess.run([sys.executable, "-m", "anyshape", "-C", str(tmp_path), "--json", "new", "p"],
                       capture_output=True, text=True, timeout=60, env={**os.environ, "ANYSHAPE_NO_DAEMON": "1"})
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["_"] == "new"


@pytest.mark.parametrize("folder,func", [("doorstop", "doorstop"), ("Paper-Towel holder", "paper_towel_holder"),
                                         ("3d", "main"), ("class", "main"), ("base", "main"), ("---", "main")])
def test_root_function_is_named_after_the_folder(folder, func):
    from anyshape.commands.new import func_name
    assert func_name(folder) == func


def test_parse_property_json_anywhere_and_rest_kept_in_order():
    """Random lines: --json before a batch's `--` sets the flag and leaves the line; the rest keeps its order."""
    import random
    rng = random.Random(7)
    pool = ["--json", "--depth", "2", "-1,2,3", "x=1", "--", "--csv", "arm/link", "--at", "-0.5,1,2", "-C", "a b"]
    for _ in range(2000):
        rest = [rng.choice(pool) for _ in range(rng.randrange(0, 9))]
        o, verb, got = cli.parse(["tree", *rest])
        end = rest.index("--") if "--" in rest else len(rest)
        assert verb == "tree" and o.json == ("--json" in rest[:end])
        assert got == [x for x in rest[:end] if x != "--json"] + rest[end:]


def test_scene_numbers_property_every_value_is_json_a_browser_parses():
    import json
    import math
    import random
    from anyshape.app.daemon import _finite
    rng = random.Random(11)
    odd = [math.inf, -math.inf, math.nan, 0.0, -0.0, 1e308, 5e-324, 3, "inf", None, True]

    def tree(d):
        if d == 0 or rng.random() < 0.3:
            return rng.choice(odd)
        if rng.random() < 0.5:
            return [tree(d - 1) for _ in range(rng.randrange(4))]
        return {f"k{i}": tree(d - 1) for i in range(rng.randrange(4))}
    for _ in range(500):
        t = tree(5)
        clean = json.loads(json.dumps(_finite(t), allow_nan=False))
        assert json.dumps(clean, allow_nan=False)  # never Infinity or NaN


def test_the_version_says_checkout_or_release(tmp_path):
    from anyshape import __version__
    from anyshape.app import release
    assert release(tmp_path) == __version__ + "-dev"
    (tmp_path / "COMMIT").write_text("0" * 40)
    assert release(tmp_path) == __version__
