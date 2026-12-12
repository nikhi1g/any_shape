"""Publish a full green run to local refs in one transaction."""
from __future__ import annotations

import fcntl
import subprocess
import time

from ci_rules import git


def checkpoints(commit=None):
    args = [f"--merged={commit}"] if commit else []
    refs = git("for-each-ref", "--sort=-version:refname", "--format=%(refname:short) %(objecttype)",
               *args, "refs/tags/checkpoint/")
    return [name for line in refs.splitlines() for name, kind in [line.split()]
            if kind == "tag" and name.split("/")[-1].isdigit()]


def latest(commit):
    return next(iter(checkpoints(commit)), "")


def versions(tree):
    commands = (["tools/py", "-V"], ["tools/py", "-m", "pytest", "--version"], ["node", "--version"],
                ["git", "--version"], ["tools/py", "-c",
                 "from importlib.metadata import version;print('build123d', version('build123d'))"])
    return [subprocess.check_output(cmd, text=True, cwd=tree).strip() for cmd in commands]


def mark(run, directory):
    sha = run["commit"]
    if run["verdict"] != "green":
        return
    with (directory / "checkpoint.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        main = git("branch", "--list", "main", "--contains", sha, "--format=%(refname)")
        if not main:
            return  # a branch or a detached hosted checkout outside local main
        tags = checkpoints()
        stable = git("branch", "--list", "stable", "--format=%(objectname)")
        if stable:
            if not tags or stable != git("rev-parse", tags[0] + "^{commit}"):
                raise ValueError("stable does not match the latest checkpoint")
            if stable == sha or subprocess.call(["git", "merge-base", "--is-ancestor", stable, sha]):
                return  # another run already marked this commit or a newer one
            if git("branch", "--list", "stable", "--format=%(worktreepath)"):
                raise ValueError("stable is checked out, use a detached checkpoint instead")
        name = "checkpoint/" + str(int(tags[0].split("/")[1]) + 1 if tags else 1)
        tagger = git("show", "-s", "--format=%an <%ae>", sha)
        details = [f"Any Shape {sha[:10]} green in {run['seconds']}s", "", f"Run {run['id']}"]
        for stage, data in run["stages"].items():
            details.append(f"{stage} {data['status']} {data['seconds']}s" +
                           (f" {data['tests']} tests, {data['skipped']} skipped" if "tests" in data else ""))
        details.extend(run["versions"])
        header = f"object {sha}\ntype commit\ntag {name}\ntagger {tagger} {int(time.time())} +0000\n\n"
        obj = subprocess.check_output(["git", "mktag"], input=header + "\n".join(details) + "\n", text=True).strip()
        update = f"update refs/heads/stable {sha} {stable}" if stable else f"create refs/heads/stable {sha}"
        subprocess.run(["git", "update-ref", "--stdin"], check=True, text=True,
                       input=f"create refs/tags/{name} {obj}\n{update}\n")
        run["checkpoint"] = name
        print(f"{name} {sha[:10]}")
