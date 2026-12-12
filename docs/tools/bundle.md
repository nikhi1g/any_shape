# Tools: bundle

Nothing installed. `tools/bundle` copies what the project's `.venv` already runs on and uses macOS and
its command line developer tools:

| Tool | From | Licence |
|---|---|---|
| CPython 3.12.13, the standalone build behind `.venv` (copied into the app) | https://github.com/astral-sh/python-build-standalone | PSF-2.0, and those of the libraries linked into it |
| `clang`, `swiftc`, `otool` | Xcode command line tools | Apple SDK licence; LLVM and Swift are Apache-2.0 |
| `plutil`, `iconutil`, `pgrep`; `sandbox-exec` and `lsof` in the tests | macOS | Apple |

No freezer was needed: that interpreter links only to macOS and finds its files relative to itself.
What the app carries and the licences that bind a copy: [distribution.md](../distribution.md).
