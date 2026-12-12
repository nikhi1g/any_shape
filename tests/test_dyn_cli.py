"""`sim` answers bad input with what it wants, and per-verb help, without running anything."""
import json

from test_dyn_reach import two_link


def call(tmp_path, *argv):
    from anyshape.commands import sim
    from anyshape.context import Ctx, Host
    (tmp_path / "anyshape.json").write_text(json.dumps({"name": "two"}))
    d = two_link()

    class H(Host):
        def design(self, project):
            return d

    out = []
    code = sim.run(list(argv), Ctx(H(), str(tmp_path), json_mode=True, out=out.append, err=out.append))
    return code, " ".join(out)


def test_bad_input_says_what_is_wanted(tmp_path):
    for argv, said in ((("drop", "--axis", "0,0,0"), "not a direction"), (("drop", "--height", "-5"), "0 or more"),
                       (("drop", "--height", "abc"), "needs a number"), (("sweep", "--steps", "2.5"), "whole number"),
                       (("drive", "--seconds"), "needs a value"), (("fly",), "unknown sim verb")):
        code, text = call(tmp_path, *argv)
        assert code == 2 and said in text, (argv, text)
    code, text = call(tmp_path, "sweep", "nope")
    assert code == 1 and "no movable joint at 'nope'" in text  # the quote closes
    code, text = call(tmp_path, "drive", "--help")
    assert code == 0 and "--decel" in text and "continuous(effort" in text
