"""Shared loading and key matching for the library's JSON tables. No kernel import."""
from __future__ import annotations

import difflib
import json
import re
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).parent


@lru_cache(maxsize=8)
def load(name: str) -> dict:
    """One JSON table beside this file, read once per process."""
    return json.loads((HERE / name).read_text())


def norm(key: str) -> str:
    """Case, spaces and punctuation do not matter: "TPU 95A" == "tpu95a", "6061-T6" == "6061t6"."""
    return re.sub(r"[^a-z0-9]", "", str(key).lower())


def missing(what: str, key: str, keys: list[str], see: str = "") -> KeyError:
    near = difflib.get_close_matches(str(key), keys, n=3, cutoff=0.5)
    return KeyError(f"no {what} {key!r}" + (f"; did you mean {', '.join(near)}?" if near else
                                            f"; see `anyshape lib {see or '--kind ' + what + 's'}`"))
