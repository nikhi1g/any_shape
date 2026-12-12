"""Opinions that no longer land (`params`), and everything else the evaluator raised (`build`)."""
from __future__ import annotations

from ..model import Finding

_OWN = ("params.", "joint.")  # params.* here; joint.* is reported by the joints check


def build(design) -> list[Finding]:
    """The evaluator's own findings (build.error, direct.op, ...), so `check` exits 1 on them."""
    return [f for f in design.findings if not f.code.startswith(_OWN)]


def _has_param(node, name: str) -> bool:
    if node.param_spec:
        return any(p.get("name") == name for p in node.param_spec)
    return name in node.params


def params(design) -> list[Finding]:
    """`params.stale`: a `set`, `swap` or `pose` entry in the project file that names nothing.

    The evaluator reports stale `set` entries; this adds the ones it did not and the same test for
    `swap` and `pose`, which would otherwise be ignored without a word.
    """
    out = [f for f in design.findings if f.code.startswith("params.")]
    seen = {(f.path, f.msg.split(" ", 1)[0]) for f in out}
    seen |= {(f.path, "") for f in out}
    # the evaluator's own swap.*, pose.* findings already said it: say nothing twice
    seen |= {(f.path.strip("/"), f.code.split(".")[0]) for f in design.findings if f.code.startswith(("swap.", "pose."))}
    data = getattr(design.project, "data", None) or {}
    index = design._index

    def stale(path: str, what: str, msg: str, hint: str) -> None:
        if (path, what) in seen or (path, "") in seen:
            return
        seen.add((path, what))
        out.append(Finding("warn", "params.stale", path, msg, hint=hint))

    from ..project import split_target
    for target in data.get("set", {}) or {}:
        path, name = split_target(target)
        node = index.get(path)
        if node is None:
            stale(path, name, f"{target}: no node at {path!r}", f"`anyshape unset {target}`, or set it on a node that exists")
        elif not _has_param(node, name):
            have = ", ".join(p.get("name", "") for p in node.param_spec) or ", ".join(node.params) or "none"
            stale(path, name, f"{target}: {node.definition or path} has no parameter {name!r} (it has {have})",
                  f"`anyshape unset {target}`")
    for path in data.get("swap", {}) or {}:
        if path.strip("/") not in index and (path.strip("/"), "swap") not in seen:
            stale(path, "swap", f"swap {path}: no node there", f"`anyshape swap {path} --clear`")
    for path in data.get("pose", {}) or {}:
        node = index.get(path.strip("/"))
        if (path.strip("/"), "pose") in seen:
            continue
        if node is None:
            stale(path, "pose", f"pose {path}: no node there", "`anyshape pose --reset`, or pose a joint that exists")
        elif not node.joint or node.joint.get("kind", "fixed") == "fixed":
            stale(path, "pose", f"pose {path}: {path} has no moving joint, so the pose does nothing",
                  f"`anyshape pose --reset {path}`; `anyshape pose` lists the joints that move")
    return out
