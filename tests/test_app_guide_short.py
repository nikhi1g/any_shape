"""anyshape guide --short and guide VERBGROUP: short, generated from the verb table, never stale."""
from anyshape import cli
from anyshape.commands import guide


def run(capsys, *argv):
    code = cli.main(["--no-daemon", "guide", *argv])
    out, err = capsys.readouterr()
    return code, out, err


def test_short_fits_and_names_every_verb(capsys):
    code, out, _ = run(capsys, "--short")
    assert code == 0
    lines = out.rstrip("\n").splitlines()
    assert len(lines) <= 60, len(lines)
    assert max(map(len, lines)) <= 100
    words = {w for line in lines for w in line.replace("|", " ").split()}
    assert set(cli.VERBS) - words == set()
    for verb, args in cli.VERBS.items():  # each verb with its arguments, as in the table
        if args:
            assert f"  {verb} {args.split()[0]}" in out, verb


def test_a_verb_added_to_the_table_shows_up(monkeypatch):
    monkeypatch.setitem(cli.VERBS, "zzz_new_verb", "[--x]")
    assert "  zzz_new_verb [--x]" in guide.short()


def test_group_prints_only_its_section(capsys):
    for name, head in guide.SECTIONS.items():
        code, out, _ = run(capsys, name)
        assert code == 0 and out.startswith(head), name
        assert out.rstrip("\n") in guide.GUIDE
        others = set(guide.SECTIONS.values()) - {head}
        assert not any(line.startswith(h) for line in out.splitlines() for h in others), name
        assert len(out.splitlines()) < len(guide.GUIDE.splitlines()) // 4
    code, out, _ = run(capsys, "look")
    assert "anyshape render" in out and "anyshape set" not in out


def test_bad_argument_is_usage(capsys):
    code, _, err = run(capsys, "nope")
    assert code == 2 and "code=usage" in err
