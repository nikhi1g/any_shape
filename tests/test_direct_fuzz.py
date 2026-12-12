"""Direct modeling, property test: for random op sequences, the interpreter never raises with a
findings list, and the promoted `@part` code builds the same volume."""
import random

import pytest

from anyshape.direct import ops
from anyshape.direct.code import code


def _op(R: random.Random, i: int) -> dict:
    def v(lo, hi):
        return round(R.uniform(lo, hi), 1)

    def p3():
        return [v(-20, 20), v(-20, 20), v(-5, 15)]
    k = R.choice(["box", "cylinder", "sphere", "cone", "wedge", "prism", "torus", "extrude", "revolve", "fillet",
                  "chamfer", "shell", "mirror", "pattern", "hole", "draft", "rib", "sweep", "loft", "sheet"])
    o = {"id": f"a{i}", "op": k}
    if k == "box":
        o.update(size=[v(1, 40), v(1, 40), v(1, 20)], pos=p3())
    elif k == "cylinder":
        o.update(d=v(1, 20), h=v(1, 20), pos=p3())
    elif k == "sphere":
        o.update(d=v(1, 20), pos=p3())
    elif k == "cone":
        o.update(d1=v(0, 20), d2=v(0, 20), h=v(1, 20), pos=p3())
    elif k == "wedge":
        o.update(size=[v(1, 30), v(1, 30), v(1, 20)], pos=p3())
    elif k == "prism":
        o.update(n=R.randint(3, 8), d=v(2, 20), h=v(1, 20), pos=p3())
    elif k == "torus":
        o.update(d1=v(5, 30), d2=v(1, 4), pos=p3())
    elif k == "extrude":
        o.update(plane=R.choice(["XY", "XZ", "YZ"]), h=v(1, 20),
                 profile=[{"shape": "rect", "w": v(2, 30), "h": v(2, 30)}, {"shape": "circle", "d": 1}])
    elif k == "revolve":
        o.update(plane="XZ", angle=v(30, 360), profile=[{"shape": "circle", "d": v(1, 4), "x": v(5, 15)}])
    elif k in ("fillet", "chamfer"):
        o.update(**({"r": v(0.2, 3)} if k == "fillet" else {"d": v(0.2, 2)}), edges=R.choice(ops.SELECTORS))
    elif k == "shell":
        o.update(t=v(0.5, 2), open=R.choice(["top", "bottom", "+x"]))
    elif k == "mirror":
        o.update(plane=R.choice(["XY", "XZ", "YZ"]), **({"of": [f"a{max(1, i - 1)}"]} if R.random() < 0.5 else {}))
    elif k == "pattern":
        o.update(count=R.randint(2, 3), step=[v(-20, 20), 0, 0], count2=R.randint(1, 2), step2=[0, v(5, 15), 0],
                 **({"of": [f"a{max(1, i - 1)}"]} if R.random() < 0.5 else {}))
    elif k == "hole":
        o.update(size=R.choice(["M3", "M4", 5]), kind=R.choice(["clearance", "counterbore", "countersink", "tap"]), pos=p3())
    elif k == "draft":
        o.update(angle=v(1, 5))
    elif k == "rib":
        o.update(points=[[0, 0], [10, 0], [0, 10]], t=v(1, 4))
    elif k == "sweep":
        o.update(path=[[0, 0, 0], [0, 0, 10], [10, 0, 20]], profile={"shape": "circle", "d": v(1, 4)})
    elif k == "loft":
        o.update(sections=[{"offset": 0, "profile": [{"shape": "rect", "w": v(5, 20), "h": v(5, 20)}]},
                           {"offset": v(5, 20), "profile": [{"shape": "circle", "d": v(2, 10)}]}])
    elif k == "sheet":
        o.update(profile=[{"shape": "rect", "w": v(20, 60), "h": v(20, 60)}], t=v(1, 3),
                 flanges=[{"side": "+y", "length": v(5, 20)}])
    if k in ops.SITTING + ("sphere", "torus", "extrude") and R.random() < 0.3:
        o["hole"] = True
    return o


@pytest.mark.parametrize("seed", range(12))
def test_random_ops_build_and_promote_alike(seed):
    R = random.Random(seed)
    seq = [_op(R, i + 1) for i in range(R.randint(2, 6))]
    f = []
    body = ops.build(seq, ".", f)  # never raises
    ns = {}
    exec(compile(code("z", {"ops": seq}), "z.py", "exec"), ns)  # noqa: S102
    promoted = ns["z"].fn(**ns["z"].resolve({}))
    if body is None:
        assert promoted is None
    else:
        assert promoted.volume == pytest.approx(body.volume, rel=1e-6, abs=1e-6), seq
