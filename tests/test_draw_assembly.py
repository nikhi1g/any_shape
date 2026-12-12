"""Assembly sheets of the examples: an exploded isometric with one balloon and leader per distinct
part, keyed to one parts list row each (examples/paper_towel_holder, examples/parking_drone quad)."""
from __future__ import annotations

import math
import shutil
from pathlib import Path

import pytest

pytest.importorskip("build123d")

from anyshape.context import Ctx, HeadlessHost  # noqa: E402
from anyshape.draw import sheet_for  # noqa: E402
from anyshape.draw.assembly import BALLOON_R, assembly_sheet, explode_offsets  # noqa: E402
from anyshape.draw.dl import text_collisions  # noqa: E402

EX = Path(__file__).resolve().parents[1] / "examples"
CASES = [("paper_towel_holder", ""), ("parking_drone", "quad")]


@pytest.fixture(scope="module")
def designs(tmp_path_factory):
    got = {}
    for name, _ in CASES:
        dst = tmp_path_factory.mktemp("ex") / name
        shutil.copytree(EX / name, dst, ignore=shutil.ignore_patterns("out", ".anyshape", "__pycache__"))
        got[name] = Ctx(HeadlessHost(), str(dst), False, [].append, [].append).design()
    return got


def balloons(sh) -> list[tuple[float, float, int]]:
    """(x, y, number) of each balloon: a circle of the balloon radius with its number inside."""
    out = []
    for it in sh.items:
        if it[0] == "arc" and it[1] == "dim" and abs(it[4] - BALLOON_R) < 1e-9:
            nums = [t[4] for t in sh.texts() if math.dist((t[2], t[3]), (it[2], it[3])) < BALLOON_R]
            assert len(nums) == 1, nums
            out.append((it[2], it[3], int(nums[0])))
    return out


def on_sheet(v: str, texts: set) -> bool:
    """`v` is drawn whole, or shortened to fit its cell (it then ends in an ellipsis)."""
    return v in texts or any(t.endswith("…") and v.startswith(t[:-1]) for t in texts)


@pytest.mark.parametrize("name,path", CASES)
def test_every_distinct_part_has_one_balloon_one_leader_and_one_row(designs, name, path):
    d = designs[name]
    leaves = [n for n in d.leaves(("made", "bought"), start=path) if n.shape_key is not None]
    distinct = {n.shape_key for n in leaves}
    sh = sheet_for(d, path)
    rows = sh.info["items"]
    assert len(rows) == len(distinct) >= 4
    assert [r["item"] for r in rows] == list(range(1, len(rows) + 1))
    assert sum(r["qty"] for r in rows) == sum(n.qty for n in leaves)
    b = balloons(sh)
    assert sorted(n for _, _, n in b) == [r["item"] for r in rows]  # one balloon per row, no more
    texts = {t[4] for t in sh.texts()}
    for r in rows:  # each row is on the sheet: its name, its number and its material or supplier
        assert all(on_sheet(str(r[k]), texts) for k in ("name", "number", "material")), r
    leaders = [it for it in sh.items if it[0] == "line" and it[1] == "dim"]
    for x, y, n in b:  # each balloon's leader starts on its circle
        assert any(abs(math.dist((x, y), (ln[2], ln[3])) - BALLOON_R) < 1e-6 for ln in leaders), n
    assert len(leaders) == len(b)
    assert text_collisions(sh) == []
    assert sh.info["exploded"] == 1.0


@pytest.mark.parametrize("name,path", CASES)
def test_the_view_is_exploded(designs, name, path):
    d = designs[name]
    nodes = [n for n in d.leaves(("made", "bought"), start=path) if n.shape_key is not None]
    off = explode_offsets(d, d.node(path), nodes)
    moved = [n.path for n in nodes if math.hypot(*off.get(id(n), (0, 0, 0))) > 1.0]
    assert len(moved) >= len(nodes) // 2, moved  # parts come apart; the base of each assembly stays
    # exploded, the same parts need more room than assembled: the sheet's scale is no larger
    assert sheet_for(d, path).info["scale"] <= assembly_sheet(d, d.node(path), explode=0.0).info["scale"]


def test_bought_rows_name_the_bills_supplier_part_number(designs):
    from anyshape.bom import rollup
    d = designs["parking_drone"]
    bill = {p: ln for ln in rollup(d, "quad")["lines"] if ln.get("kind") == "bought" and ln.get("pn")
            for p in ln["paths"]}
    rows = sheet_for(d, "quad").info["items"]
    bought = [r for r in rows if r["kind"] == "bought"]
    assert bought
    for r in bought:
        ln = bill.get(f"quad/{r['name']}")
        if ln:
            assert (r["number"], r["material"]) == (ln["pn"], ln["supplier"])
    made = [r for r in rows if r["kind"] == "made"]
    assert all(r["material"] not in ("", "-") for r in made)


def _cross(p, q, r, s) -> bool:
    """Segments pq and rs cross at a point inside both."""
    o = lambda a, b, c: (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])  # noqa: E731
    return o(p, q, r) * o(p, q, s) < -1e-9 and o(r, s, p) * o(r, s, q) < -1e-9


@pytest.mark.parametrize("name,path", CASES)
def test_p_drawholes_no_two_balloon_leaders_cross(designs, name, path):
    """The leaders run from balloons round the view to their parts; on the parking drone's quad
    they crossed near the middle. Least total length places them so none cross."""
    sh = sheet_for(designs[name], path)
    bs = sh.info["balloons"]
    assert len(bs) == len(sh.info["items"]) >= 4
    crossing = [(a["item"], b["item"]) for k, a in enumerate(bs) for b in bs[k + 1:]
                if _cross(a["at"], a["to"], b["at"], b["to"])]
    assert crossing == []
    for k, a in enumerate(bs):  # a balloon apart: none overlaps another
        assert all(math.dist(a["at"], b["at"]) >= 2 * BALLOON_R for b in bs[k + 1:])


def test_p_drawholes_balloon_places_follow_the_targets_order():
    from anyshape.draw.assembly import balloon_places
    # four targets bunched at the centre in an order a ray from the centre would scramble
    at = [(1.0, 0.0), (-1.0, 0.2), (0.0, 1.0), (0.3, -1.0), (0.0, 0.0)]
    got = balloon_places(at, (0.0, 0.0, 60.0, 40.0))
    assert len(set(got)) == len(at)
    assert not any(_cross(got[i], at[i], got[j], at[j]) for i in range(len(at)) for j in range(i + 1, len(at)))
