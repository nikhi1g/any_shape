"""Build and check each example, then deliver the acceptance example through the CLI."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

# Expected errors, including which requirement failed. Changing a design must update its contract.
EXPECTED = {name: [] for name in (
    "arm_chain butter_robot desk_lamp doorstop four_bar glider gripper laundry_arm pan_tilt_camera "
    "paper_towel_holder parking_drone parking_drone_cold rc_car sensor_board"
).split()}
EXPECTED["cart_tug"] = ["budget.over", "hook_holds_a_stalled_actuator", "stability.tips", "within_budget"]
OUTPUTS = ("tree", "measure", "bom", "wire check", "wire diagram", "sim tipping", "render --view iso",
           "draw --all", "export --all", "print --no-slice", "make", "spec --all", "assemble", "make --package", "report")


def verdict(verb, rows, status, expected):
    if status != int(bool(expected)) or not rows:
        return f"exit {status}, {len(rows)} output rows"
    if verb in {"build", "check"}:
        summary = rows[-1]
        errors = sorted(r["msg"].split(":", 1)[0] if r.get("code") == "requirement.fail" else r.get("code", "?")
                        for r in rows if r["_"] == "error")
        if (summary["_"] != ("build" if verb == "build" else "summary") or summary.get("unavailable")
                or (verb == "check" and not summary.get("checks"))
                or summary.get("errors") != len(expected) or errors != expected):
            return f"expected {expected}, got {errors} and {summary}"
    elif any(r["_"] in {"error", "gap"} for r in rows):
        return "output reported an error or gap"


def main():
    projects = {p.parent.name: p.parent for p in Path("examples").glob("*/anyshape.json")}
    if projects.keys() != EXPECTED.keys():
        raise SystemExit(f"missing examples or expectations: {sorted(projects.keys() ^ EXPECTED.keys())}")
    failures = []
    total = 0
    for name, project in sorted(projects.items()):
        for verb in ("build", "check", *(OUTPUTS if name == "parking_drone" else ())):
            total += 1
            print(f"{name} {verb}", flush=True)
            cmd = [sys.executable, "-m", "anyshape", "--json", "--no-daemon", "-C", str(project), *verb.split()]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            try:
                rows = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
                reason = verdict(verb, rows, result.returncode, EXPECTED[name] if verb == "check" else [])
            except (ValueError, KeyError, TypeError) as e:
                reason = f"bad command output: {e}"
            if reason:
                print(result.stdout[-2000:], result.stderr[-1000:])
                failures.append(f"FAILED {name} {verb}: {reason}")
                print(failures[-1], flush=True)
    for name in ("report.html", "report.md", "orders/index.html", "assembly.html"):
        path = projects["parking_drone"] / "out" / name
        if not path.is_file() or not path.stat().st_size:
            failures.append(f"FAILED missing {path}")
            print(failures[-1])
    print(f"{len(projects)} examples, {total} commands, {len(failures)} failures")
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
