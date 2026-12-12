"""`anyshape place PATH at=|pos=|rot= | flush=FACE,OTHER:FACE | concentric=HOLE,OTHER:HOLE | --clear`:
move any node, or hold it to another part by a mate kept in anyshape.json."""
from __future__ import annotations

from . import record

HELP = ("put a node in its parent: place PATH at=x,y,z [rot=..] | pos=x,y,z [rot=..] on top of the code's | "
        "flush=FACE,OTHER:FACE | concentric=HOLE,OTHER:HOLE [offset=MM] [flip=true] | --clear")
USAGE = ("place PATH at=x,y,z [rot=rx,ry,rz] | pos=x,y,z [rot=rx,ry,rz] | flush=FACE,OTHER:FACE [offset=MM] "
         "[flip=true] | concentric=HOLE,OTHER:HOLE [offset=MM] [flip=true] | --clear")
FACE = "top, bottom, +x, -x, +y, -y, or a point x,y,z on it in the part's own frame"


def _absolute(node, at, rot) -> tuple[list, list]:
    """The move (pos, rot) that puts the node at `at` in its parent, turned `rot` (or as the code turns it)."""
    from anyshape.core import frames as F
    base = F.mul(F.inverse(F.from_place(node.meta.get("place"))), node.local)
    turn = (F.from_place({"rot": rot}) if rot is not None
            else [*base[0:3], 0.0, *base[4:7], 0.0, *base[8:11], 0.0, 0, 0, 0, 1])
    rot = F.to_euler(F.mul(turn, F.inverse(base)))
    by = F.apply(F.from_place({"rot": rot}), F.origin(base))  # with the turn as it is kept, so `at` holds far from the origin
    return [round(a - b, 6) + 0.0 for a, b in zip(at, by)], rot


def _local(node, new: dict | None) -> list:
    """The node's origin in its parent once `new` replaces the move it has now. A move is applied on
    top of where the code (or `add`) puts the node, so the answer is not always `pos`."""
    from anyshape.core import frames as F
    base = F.mul(F.inverse(F.from_place(node.meta.get("place"))), node.local)
    m = F.mul(F.from_place(new), base) if new else base
    return [round(x, 3) + 0.0 for x in F.origin(m)]


def _selector(text: str, key: str):
    """`top` or `20,10,0` as the selector the mates and the direct ops share."""
    import math
    from anyshape.core import mates
    from anyshape.direct import edit
    t = str(text).strip()
    if t in mates.DIRS:
        return t
    try:
        pt = [float(x) for x in t.split(",")]
    except ValueError:
        pt = []
    if len(pt) != 3 or not all(math.isfinite(x) for x in pt):
        raise edit.EditError(key, FACE, text)
    return {"near": pt}


class _Built:
    """What a mate's solve() reads of the evaluator: the shapes of the design as built."""

    def __init__(self, design):
        self.provider = design.provider


def _mate(ctx, node, path: str, kv: dict) -> dict:
    """The mate `kv` asks for, checked on the design as built: both faces exist and the mate holds."""
    import re
    from anyshape.core import mates
    from anyshape.direct import edit
    d = ctx.design()
    kinds = [k for k in mates.KINDS if k in kv]
    old = (ctx.project.data.get("place") or {}).get(path) or {}
    old = dict(old.get("mate") or {}) if isinstance(old, dict) else {}
    if len(kinds) > 1:
        raise edit.EditError("concentric", "flush= or concentric=, one mate for a part")
    if kinds:
        kind = kinds[0]
        m = re.match(r"^(?P<b>.+?),(?P<on>[^,:=\s]+):(?P<a>.+)$", str(kv[kind] or ""))
        if not m:
            raise edit.EditError(kind, f"FACE,OTHER:FACE, as in {kind}=bottom,base:top (this part's face, then the "
                                       f"other part and its face); a face is {FACE}", kv[kind])
        mt = {"kind": kind, "on": m["on"].strip("/"), "a": _selector(m["a"], kind), "b": _selector(m["b"], kind)}
    elif old.get("kind") in mates.KINDS:
        mt = {k: v for k, v in old.items() if k != "broken"}  # offset= or flip= alone change the mate that holds
    else:
        raise edit.EditError("offset" if "offset" in kv else "flip", f"a mate to change: {path} has none; "
                             "give flush=FACE,OTHER:FACE or concentric=HOLE,OTHER:HOLE")
    for k in ("offset", "flip"):
        if k in kv:
            mt[k] = kv[k]  # `offset=` with nothing takes it away
    if not isinstance(mt.get("offset") or 0, (int, float)) or isinstance(mt.get("offset"), bool):
        raise edit.EditError("offset", "a distance in mm along the face normal or the axis", mt.get("offset"))
    if not isinstance(mt.get("flip") or False, bool):
        raise edit.EditError("flip", "true or false", mt.get("flip"))
    mt = {k: v for k, v in mt.items() if v not in (None, False, 0, 0.0) or k in ("a", "b")}
    on = mt["on"]
    try:
        other = d.node(on)
    except KeyError as e:
        raise edit.EditError(mt["kind"], f"OTHER as a path of the design ({e.args[0]})", on) from None
    up = path.rpartition("/")[0]
    pre = f"{up}/" if up else ""
    names = [c.name for c in d.node(up).children]
    top = on[len(pre):].split("/")[0] if on.startswith(pre) else ""
    if on == path or on.startswith(path + "/") or top not in names:
        raise edit.EditError(mt["kind"], f"OTHER as another part of {up or 'the design'}, the assembly {path} is in", on)
    if names.index(top) > names.index(node.name):
        raise edit.EditError(mt["kind"], f"OTHER as a part added before {path}; {on} comes after it, so hold "
                                         f"{top} to {node.name} instead: place {pre}{top} {mt['kind']}=FACE,{path}:FACE", on)
    if node.joint:
        raise edit.EditError(mt["kind"], f"a part that does not move on a joint; {path} is a {node.joint.get('kind')} "
                                         "joint, which a mate would hold still")
    try:
        if kinds:  # a clicked point becomes the face's name where it has one, so the mate follows a change of size
            mt["a"] = mates.steady(mates._node_shape(_Built(d), other), mt["kind"], mt["a"])
            mt["b"] = mates.steady(mates._node_shape(_Built(d), node), mt["kind"], mt["b"])
        mates.from_data(mt).solve(_Built(d), other, node)
    except ValueError as e:
        msg = str(e).replace(": parent:", f": {on}:").replace(": child:", f": {path}:")
        raise edit.EditError(mt["kind"], f"a face or hole of each part that the mate can hold ({msg})") from None
    return mt


def run(argv: list[str], ctx) -> int:
    from anyshape.core import mates
    from anyshape.direct import edit
    from anyshape.project import ProjectError
    if len(argv) < 2:
        return ctx.fail("usage", USAGE,
                        hint="at puts the node there in its parent; pos and rot move it on top of where the code "
                             "puts it; rot is degrees, R = Rx * Ry * Rz; flush and concentric hold it to another "
                             "part by a face or a hole, and it follows when either changes", status=2)
    mate = replaced = None
    try:
        p = ctx.project
        path = argv[0].strip("/")
        try:
            node = ctx.design().node(argv[0])
        except KeyError as e:
            node = None
            if argv[1:] != ["--clear"]:
                raise edit.EditError("PATH", f"a path of the design ({e.args[0]})", argv[0]) from None
        edit.unlocked(p, path)
        held = (p.data.get("place") or {}).get(path) if isinstance(p.data.get("place"), dict) else None
        held = held.get("mate") if isinstance(held, dict) else None
        if argv[1:] == ["--clear"]:
            if not edit.unplace(p, argv[0]):
                return ctx.fail("bad_value", f"{argv[0]} has no move or mate to clear", status=1)
            said = {}
        else:
            kv = edit.parse_kv(argv[1:])
            extra = set(kv) - {"pos", "rot", "at", "offset", "flip", *mates.KINDS}
            if extra:
                raise edit.EditError(sorted(extra)[0], "at, pos, rot, flush, concentric, offset or flip")
            if not node.path and set(kv) & {"at", "offset", "flip", *mates.KINDS}:
                raise edit.EditError("PATH", "a part or assembly inside the design; the root has no parent", argv[0])
            if set(kv) & {"offset", "flip", *mates.KINDS}:
                moves = sorted(set(kv) & {"pos", "rot", "at"})
                if moves:
                    raise edit.EditError(moves[0], "a mate or a move, not both: the mate says where the part is")
                mate = _mate(ctx, node, path, kv)
                if isinstance(held, dict) and held.get("kind") in mates.KINDS and set(kv) & set(mates.KINDS) and \
                        any(held.get(k) != mate.get(k) for k in ("kind", "on", "a", "b")):
                    replaced = mates.says(held)  # one mate per part: say which one the new one takes the place of
                p.data.setdefault("place", {})[path] = {"mate": mate}  # the mate replaces any move
                said = {}
            else:
                if isinstance(held, dict):
                    return ctx.fail("bad_value", f"{path} is held by a mate ({mates.says(held)}), so it does not move "
                                    "by hand", hint=f"place {path} offset=MM slides it along the mate; "
                                                    f"place {path} --clear frees it", status=1)
                if "at" in kv:
                    if "pos" in kv:
                        raise edit.EditError("pos", "at= or pos=, not both: at puts the node there, pos moves it by that")
                    at = edit._vec3(kv["at"], "at")
                    rot = edit._vec3(kv["rot"], "rot") if kv.get("rot") is not None else None
                    kv["pos"], kv["rot"] = _absolute(node, at, rot)
                said = edit.place(p, argv[0], kv.get("pos"), kv.get("rot"))
    except ProjectError as e:
        return ctx.fail(e.code, str(e), hint=e.hint)
    except edit.OpError as e:
        return ctx.fail("bad_value", str(e), hint=getattr(e, "hint", ""), status=2)
    p.save(**record(ctx))
    ctx.emit("scene", {})
    if mate is not None:
        ctx.row("mated", path=path, kind=mate["kind"], on=mate["on"], face=_shown(mate["b"]), other_face=_shown(mate["a"]),
                offset=mate.get("offset"), flip=mate.get("flip"), replaced=replaced)
        return 0
    if node is not None and node.path and not isinstance(held, dict):  # the root has no parent to sit in; a freed
        # part goes back to where the code puts it, which the design as built (mated) does not say
        try:
            said = {**said, "local": _local(node, said)}
        except Exception:  # noqa: BLE001 - the answer is a courtesy; the move is saved
            pass
    ctx.row("placed" if "pos" in said or "rot" in said else "cleared", path=argv[0].strip("/"), **said)
    return 0


def _shown(sel) -> str:
    """A stored selector as it is typed: `top`, or `20,10,0`."""
    if isinstance(sel, dict) and "near" in sel:
        return ",".join(f"{x:g}" for x in sel["near"])
    return str(sel)
