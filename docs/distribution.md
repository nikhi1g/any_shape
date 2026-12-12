# Distributing the app

`tools/bundle` builds `dist/AnyShape.app`: one folder that opens and runs projects on a Mac with no
Python, no `.venv` and no checkout. It needs an Apple silicon Mac with macOS 14 or later, the oldest
system every library inside accepts (read from the libraries at each build). `macos/build.sh` still
builds the small window that runs this checkout's code.

## Release

1. Let the pipeline mark a checkpoint (`tools/ci`), and start from it in a checkout of its own:
   `git worktree add -b wt/release .worktrees/release checkpoint/N && cd .worktrees/release`.
2. `tools/release X.Y.Z --dry-run` does everything below except the branch and the tag.
3. `tools/release X.Y.Z --identity HASH --xcode-notary`, with HASH from `security find-identity -v -p codesigning`.

It sets the version in `anyshape/__init__.py`, the only place it is written, and dates the changelog's unreleased
lines, in one commit. It builds the app from that commit (`tools/bundle`), signs it, has it notarized, zips it and
tries the zip. Then it moves the branch and makes the tag `vX.Y.Z`. All of it lands in `dist/release/X.Y.Z/`,
with the zip's SHA-256 beside the zip. Bring the version to main with `tools/sync`; the tag stays on the commit the app was built from.

Without `--identity` the signature is ad-hoc. `--notary-profile NAME` takes credentials stored with
`xcrun notarytool store-credentials` in place of Xcode's account.

`ANYSHAPE_BUNDLE=dist/release/X.Y.Z/AnyShape.app tools/slot tools/py -m pytest tests/test_bundle.py` runs a copy from
another folder with an empty environment, the checkout unreadable and the app unwritable.

The version, the build number (the commit count) and the commit are in `Info.plist` and About Any Shape.
A checkout says `X.Y.Z-dev`.

## Publish

`tools/publish` takes an allow-list of files from the release tag and reads every one, and the app, for this
computer's and its user's names and addresses. It commits only what passes, as one commit per release, in a
repository of its own. It pushes nothing. The history of this repository is never published. Run it where the release was made.

```
tools/publish .scratch/public vX.Y.Z --email ID+nikhi1g@users.noreply.github.com
gh repo create nikhi1g/any_shape --public --source .scratch/public     # the first time
git -C .scratch/public push origin main vX.Y.Z
gh release create vX.Y.Z dist/release/X.Y.Z/AnyShape-X.Y.Z-macos-arm64.zip* --repo nikhi1g/any_shape --title "Any Shape X.Y.Z" --notes-file NOTES
```

ID is the account's number at the hosting service (Settings > Emails shows the whole address); use the same address
every time. NOTES holds the version's lines of the changelog.

## What is inside

| In `Contents/` | What | MB |
|---|---|---|
| `MacOS/AnyShapeWindow` | the window; it starts the command line beside it for each project | 1 |
| `MacOS/anyshape` | the command line: runs the interpreter below with no `PYTHON*` setting of the caller | 0.1 |
| `Resources/python/` | CPython 3.12, a standalone build that runs from any folder, and 67 packages | 920 |
| `Resources/app/` | `anyshape/` with the window's page, `examples/`, `COMMIT` | 9 |

929 MB in all, 268 MB as a zip (measured 2026-12-12). The five largest things:

| | MB |
|---|---|
| `vtkmodules`, the renderer | 340 |
| `OCP`, the geometry kernel | 233 |
| `scipy` | 67 |
| `mujoco`, the simulator | 49 |
| `matplotlib`, the stress picture | 27 |

Left out: gmsh (below), a browser viewer and a shell's completion engine that nothing calls, the Tk
toolkit, package tests, picture textures of a materials library, Windows libraries and a GPL font.

**Without the mesher** `sim fea` and the strength check of `check` compute nothing and say why. Every
other command tried gave the same answer as the checkout (measured 2026-12-12 on three examples:
`export --all`, `check`, `sim motors`, `wire list`, `render`, `make`, `shape list`).

The Python source ships readable: the commands read their own help and version from it.

## Licences that bind a copy

Facts, not legal advice. [licences.md](licences.md) has the evidence and every package.

| Licence | What in the app | What a copy must do |
|---|---|---|
| GPL-2.0-or-later | gmsh: **not inside** | nothing while it stays out; `tools/bundle` drops it by name |
| LGPL-2.1 with exception | Open CASCADE (`OCP/.dylibs/libTK*`) | carry the text and the source or a written offer of it; let the user replace the libraries |
| LGPL-2.1 or CDDL-1.0; GPL or FreeImage Public License | LibRaw; FreeImage (both in `OCP/.dylibs`) | choose CDDL and the FreeImage licence; carry text and source pointer |
| LGPL-2.1-or-later; GPL-3.0 with runtime exception | `libquadmath`; `libgfortran`, `libgcc_s` (all in `scipy/.dylibs`) | carry the texts, which scipy ships |
| MPL-2.0 | certifi; Eigen inside the simulator | carry the notice and a pointer to the source |
| GPL with a font exception | URW fonts inside the renderer's FreeType | decide: keep with notice, or give `render` another font |
| Apache-2.0, BSD, MIT, ISC, Zlib, PSF, MIT-CMU, CC0 | the interpreter, the other packages, `three.js` | carry texts and notices: they are in each `*.dist-info`, `python3.12/LICENSE.txt` and `vendor/three/` |

The texts that `cadquery-ocp-novtk` and `PyOpenGL` do not ship are in `macos/licences/`, and in the app under
`Resources/licences/` with the list above. Gaps to close:

- The interpreter links OpenSSL 3.5.7, SQLite 3.53.1 and other libraries into itself; `LICENSE.txt`
  covers Python alone.
- No window shows the notices.

## Signing

Every program and library is signed, the innermost first and the app last, with the hardened runtime and, for a
named identity, a secure timestamp. One entitlement is needed, on the interpreter alone:
`com.apple.security.cs.disable-library-validation` (`macos/entitlements.plist`). Without it an ad-hoc app cannot load
the geometry kernel ("different Team IDs"), and a user could not put in an Open CASCADE of their own, as the LGPL
allows. Build, check, export, draw, render, the simulator, the report and the window ran with it and no
other (measured 2026-12-12, ad-hoc with the runtime flag).

A Developer ID signature carries the certificate holder's name in every copy. The gate of `tools/publish` allows
the user's full name in that case only.

| The app in the zip | What a browser's download does on macOS 15 and later |
|---|---|
| ad-hoc, or signed and not notarized | says "AnyShape" Not Opened, "Apple could not verify ... is free of malware", with Done and Move to Trash (the words are those in macOS 26.5's own alert); Privacy & Security > Open Anyway or `xattr -dr com.apple.quarantine` on the app lets it run ([support page](https://support.apple.com/en-us/102445)) |
| notarized and stapled | opens after the usual question about a download |

`README.md` and `public/AGENTS.md` tell the first case between `<!-- until notarized -->` marks, and `tools/publish`
leaves that out when the release's app carries a notary's ticket. So a notarized build goes out as the next PATCH: one
line under Unreleased, then the same commands with `--xcode-notary`.

A download by `curl` carries no quarantine mark and runs at once in every case.

## Not proven yet

- Notarization. `--xcode-notary` stopped at "No Accounts" on 2026-12-12: someone must sign in to Xcode first
  (Settings > Accounts). `--notary-profile` has not been run.
- Another computer. The tests stand in for one on this Mac, and they open no window; a trial by hand of
  a copy opened one on a project (2026-12-12).
