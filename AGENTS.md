# For the agent of a person who wants something made

Any Shape is a CAD application you drive with one command, `anyshape`. Its output is one record per line.
To change Any Shape itself, read [CONTRIBUTING.md](CONTRIBUTING.md) instead.

## Install

Needs a Mac with Apple silicon, macOS 14 or later and 1.5 GB of disk. No administrator, no Python, no person:

```
cd "$(mktemp -d)"
url=https://github.com/nikhi1g/any_shape/releases/download/v0.8.0
curl -fLO "$url/AnyShape-0.8.0-macos-arm64.zip" -O "$url/AnyShape-0.8.0-macos-arm64.zip.sha256"
shasum -a 256 -c AnyShape-0.8.0-macos-arm64.zip.sha256
mkdir -p ~/Applications ~/.local/bin
ditto -x -k AnyShape-0.8.0-macos-arm64.zip ~/Applications
~/Applications/AnyShape.app/Contents/MacOS/AnyShapeWindow --install-cli ~/.local/bin
export PATH="$HOME/.local/bin:$PATH"
anyshape --version
```

Stop if the checksum does not say OK. If `AnyShape.app` is already there, ask the person before replacing it.

Version 0.8.0 is signed and not yet notarized by Apple. A copy fetched by `curl`, as above, opens without a question.
One that a browser downloaded is refused ("AnyShape" Not Opened) until
`xattr -dr com.apple.quarantine PATH/AnyShape.app`: run that only on a zip whose checksum said OK.


## Work

Run `anyshape guide` once, before the first design. Then the loop:

```
anyshape new NAME --prompt "the request, in their words" --budget USD
cd NAME                  read its AGENTS.md; write design.py, or build with shape, add and place
anyshape build           errors name the part and the line
anyshape render          then look at the picture it names
anyshape check           exit 1 means an error; follow each hint, then check again
anyshape bom             cost against the budget
anyshape export --all    models for other programs
anyshape report          the document to hand over
```

`anyshape VERB --help` has each verb's arguments. `--json` before the verb gives one JSON object per line.

## Where files land

The project is the folder `new` made: `design.py` and `anyshape.json`. Everything written from it is in `out/`:
`out/renders/`, `out/step/`, `out/stl/`, `out/print/`, `out/drawings/`, `out/orders/`, `out/report.html`, `.md` and `.pdf`.

## The person

`anyshape open` shows them the window; what they pick and ask there is in `anyshape selection` and `anyshape note list`.
Any Shape buys nothing: give them the bill and its links. Say which numbers are estimates; the records mark them.
