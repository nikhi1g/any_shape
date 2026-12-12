# Security

Review of 2026-12-12. Each finding has a test in `tests/test_security.py` or in
`tests/test_app_daemon.py` (the live daemon: Host, Origin, token).

## Threat model

What is protected: the user's files and the right to run commands on their machine.

Who is trusted: the person at the keyboard, and the agents they start in a terminal under their own
account. Both can already run any program, so the application does not defend against them.

What is not trusted:

- **A web page in the user's browser.** It can send requests to `127.0.0.1` and can point a DNS
  name it controls at `127.0.0.1` (DNS rebinding). It must not be able to run a command, read a
  file, or read the token.
- **A project from someone else** (downloaded, cloned, mailed). Its `anyshape.json`, notes, part
  names and imported files are data and must not reach outside the project or into the report as
  markup.
- **Large or malformed input files** (STEP, STL, DXF, pictures): they may fail, never crash the
  application or fill the machine.

**`design.py` is a program.** A design is Python, and `open`, `build`, `check` and every command
that builds the design run it with the user's rights. Opening a project from someone else is
running their code: read `design.py` (and any `.py` beside it) first, as you would any script.
What the application guarantees is narrower: it runs only the project's own files, never code
from outside the project folder that the project did not name: the application process takes
the working directory and the project folder off the import path, and project modules are
loaded from the text of the project's files, not from cached bytecode.

## Surfaces

1. **The application process** (`anyshape/app/daemon.py`): HTTP on `127.0.0.1` only, on a free
   port. Every request needs `Host` to be `127.0.0.1:PORT` or `localhost:PORT` (refuses DNS
   rebinding). Every API request needs the token, a random 24-byte value made at start and written
   to `.anyshape/daemon.json` with mode 0600; the command line reads it there and the window gets
   it in its page. A request with an `Origin` that is not the process's own is refused. The page
   needs the token in its address and carries it; its scripts need none. A page of another site
   cannot read a reply, since the process sends no CORS header.
   Files are served from `out/` only, after resolving `..`, absolute paths and links.
2. **The window** (`macos/AnyShape.swift`): `--url` is taken only when its scheme is `http` and its
   host is `127.0.0.1` or `localhost`, with a port. Links to other hosts open in the browser, not
   in the window.
3. **Child processes** (slicer, renderer, `open`, `ps`): argument lists, never a shell string.
4. **Imports**: paths relative to the project, inside it; size bounded.
5. **Names that become files or markup**: config names and shape names are letters, digits, `_`
   and `-`; report and spec HTML escape every text and drop any link that is not `http`, `https`
   or `mailto`.

## Findings

| # | Finding | Fate |
|---|---|---|
| 1 | Daemon listens on loopback only; Host, Origin and token checked before any API call | Holds (was already so). Tested |
| 2 | `/api/file` and `/ui/` path traversal: `..`, absolute paths, links out, NUL | Holds (`safe_join`). Tested |
| 3 | Window `--url` accepts only `http` on `127.0.0.1` or `localhost` | Holds. Tested |
| 4 | No `shell=True`, `os.system` or `os.popen` anywhere in `anyshape/` | Holds. Tested by a scan of the source |
| 5 | Import op: a link inside the project that leads out of it was followed | **Fixed**: refused with a clear error. Tested |
| 6 | Import op: no size bound on STEP; a huge file could hang or exhaust memory | **Fixed**: over 200 MB refused before the kernel reads it (bound is an estimate). STL was already bounded at 20 000 triangles. Tested |
| 7 | Report links with a `javascript:` address | Holds (`safe_links` turns them to text). Tested |
| 8 | Text from a design in report and spec HTML | Holds (escaped). Tested |
| 9 | `config save NAME`, `shape new NAME` | Holds: names are `[A-Za-z0-9_-]+` and stored in `anyshape.json`, not as file names. Notes go to one fixed file |
| 10 | `export --out DIR` and `report --out DIR` write where the person names, also outside the project | Accepted: the person asked for that folder. File names inside it come from part paths and fixed extensions, so `design.py` cannot be written |
| 11 | Another account on the same Mac shares loopback: it could ask for the page (`GET /` needed no token), read the token in it, then run commands, and so `design.py`, as this user | **Fixed**: the page needs the token too (`/?token=`), as every API call does; `open` hands it to the window and the browser, and `open --url` prints the address with it. Its scripts and icon stay tokenless, they hold no secret. Tested in `tests/test_app_daemon.py`. Still open, low risk: the token is in the window's command line, visible through `ps` to other accounts while the window starts; upgrade: hand it over on standard input |
| 12 | DXF and picture input | Holds: there is no DXF or picture import. DXF and PNG are read back only from files the application wrote itself; Pillow keeps its default decompression-bomb limit |
| 13 | A big file is still read in the application process; a kernel crash on a malformed STEP ends it | Open. Upgrade: read imports in a child process with a memory limit |
