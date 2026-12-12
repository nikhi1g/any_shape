"""`motion`: each joint moved through its whole range, every pair that moves relative to another
tested for overlap at each step. `clash` and `clearance` judge the pose as built; this judges the
range. It runs on request (`anyshape check --only motion`), since it costs about a second a joint.

The sweep is the dyn owner's `anyshape.sim.kinematics.sweep`, which judges each pair with
`anyshape.check.clash.judge`, so fasteners in holes and declared fits pass here as they do there.
Followers move with their leader's sweep. `settings.check.motion_steps` (12) sets the steps.
"""
from __future__ import annotations

from ..model import Finding
from .clash import _setting
from .joints import moving


def motion(design) -> list[Finding]:
    """Sweeps every leading joint motion through its range in `settings.check.motion_steps` (12)
    steps and tests each moving pair for overlap at each step, as `clash` does at the built pose."""
    if not moving(design):
        return [Finding("info", "motion.none", "", "no moving joints: nothing to sweep")]
    from ..sim import kinematics

    # A joint with several values (ball, planar, cylindrical) is one motion per value, `arm:rx`.
    # ponytail: each motion is swept with the others at their built values, so a pose reached
    # only by moving two at once (a ball at its corner) is not tested; sweep the corners of the
    # box of limits when a design needs it.
    js = [j["path"] for j in kinematics.joints(design) if not j.get("leader")]
    steps = max(2, int(_setting(design, "check.motion_steps", 12)))
    out: list[Finding] = []
    swept = 0
    for path in js:
        try:
            found = kinematics.sweep(design, path, steps=steps)
        except (Exception, SystemExit) as e:  # one failed sweep must not hide the others
            out.append(Finding("error", "motion.skipped", path.split(":")[0], f"{path} not swept: {type(e).__name__}: {e}",
                               hint=f"reproduce with `anyshape sim sweep {path}`"))
            continue
        swept += 1
        out.extend(f for f in found if f.severity != "info")
    hits = sum(f.severity == "error" and f.code != "motion.skipped" for f in out)
    out.append(Finding("info", "motion.swept", "",
                       f"{swept} of {len(js)} joint motions swept in {steps} steps each; {hits} collide",
                       float(swept), float(len(js)), "motions"))
    return out
