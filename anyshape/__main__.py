import os
import sys

# `python -m` puts the current folder first on sys.path; in a project folder that would make
# design.py importable as `design` and shadow the project's own module of that name.
if sys.path and sys.path[0] in ("", os.getcwd()):
    del sys.path[0]

from .cli import main  # noqa: E402

raise SystemExit(main())
