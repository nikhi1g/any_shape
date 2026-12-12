"""Repository rules shared by the pipeline and optional local hooks."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

TRAILER = re.compile(r"(?im)^\s*(?:ai[- ])?(?:(?:co[- ]?author(?:ed)?(?:[- ]by)?|(?:generated|assisted|"
                     r"written|created|powered|suggested|reviewed|signed[- ]off)[- ](?:by|with)|tool|assistant|"
                     r"model|agent|provider|generator|ai)\s*[:=]|(?:🤖\s*)?generated with\s+)")
BRAND = re.compile(r"\u2014|\b(?:claude|anthropic|openai|chatgpt|gpt(?:-?\d+)?|codex|gemini|copilot|"
                   r"llama|mistral|iterm2?|tmux|vs ?code|omp)\b", re.I)


def git(*args):
    return subprocess.check_output(["git", *args], text=True).rstrip("\n")


def identity():
    """A full checkout carries the author's identity in its first commit, including on a runner."""
    if git("rev-parse", "--is-shallow-repository") != "false":
        raise ValueError("full history required")
    root, = git("rev-list", "--max-parents=0", "HEAD").splitlines()
    return git("show", "-s", "--format=%an <%ae>", root)


def wrong(who, author):
    """Whether a commit's author is not this repository's. The public one, whose first commit carries a
    no-reply address, takes anyone's."""
    return not author.endswith("@users.noreply.github.com>") and who != author


def files():
    return [Path(p) for p in git("ls-files", "-z").split("\0") if p and "vendor" not in Path(p).parts]


def pre_commit():
    if wrong(git("var", "GIT_AUTHOR_IDENT").rsplit(" ", 2)[0], identity()):
        raise SystemExit("Use the repository author's name and email.")
    paths = git("diff", "--cached", "--name-only", "--diff-filter=ACMRT", "-z").split("\0")
    if not paths[0]:
        return
    # Query the index, even if a file has changed again since it was staged.
    for path in paths[:-1]:
        if int(git("cat-file", "-s", ":" + path)) > 5_000_000:
            raise SystemExit(f"{path} exceeds 5 MB. Keep generated files in out/.")


def rules(base):
    author = identity()
    commits = git("log", "-z", "--format=%h%x00%an <%ae>%x00%B", base + "..HEAD" if base else "HEAD")
    fields = iter(commits.split("\0"))
    errors = []
    count = 0
    for sha, who, body in zip(fields, fields, fields):
        count += 1
        if wrong(who, author):
            errors.append(f"{sha}: wrong author")
        if TRAILER.search(body):
            errors.append(f"{sha}: attribution trailer")
    for path in files():
        # The directive and internal handoffs quote original instructions. Check the product and its docs.
        if path.parts[0] not in {"README.md", "CHANGELOG.md", "anyshape", "docs", "examples", "skill", "macos", "public"}:
            continue
        if path.suffix not in {".md", ".py", ".js", ".html", ".swift", ".json", ".txt"}:
            continue
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if BRAND.search(line):
                errors.append(f"{path}:{n}: prohibited name or punctuation")
    print(f"{count} commits checked")
    if errors:
        raise SystemExit("\n".join(errors))


def static():
    counts = {"python": 0, "javascript": 0}
    for path in files():
        if path.suffix == ".py" or (not path.suffix and path.read_bytes().startswith(b"#!/usr/bin/env python")):
            compile(path.read_bytes(), str(path), "exec")
            counts["python"] += 1
        elif path.suffix in (".js", ".mjs") and path.is_relative_to("anyshape/app/ui"):
            if not shutil.which("node"):
                counts["javascript"] = "not parsed: no node on this computer"
                continue
            checked = subprocess.run(["node", "--input-type=module", "--check"], input=path.read_bytes())
            if checked.returncode:
                raise SystemExit(f"{path}: invalid JavaScript")
            counts["javascript"] += 1
    if not all(counts.values()):
        raise SystemExit("missing source files")
    print(counts)


if __name__ == "__main__":
    import sys
    if sys.argv[1] == "rules":
        rules(sys.argv[2])
    elif sys.argv[1] == "static":
        static()
    elif sys.argv[1] == "pre-commit":
        pre_commit()
    elif sys.argv[1] == "commit-msg":
        if TRAILER.search(Path(sys.argv[2]).read_text()):
            raise SystemExit("Remove attribution trailers from the commit message.")
    else:
        raise SystemExit("unknown stage")
