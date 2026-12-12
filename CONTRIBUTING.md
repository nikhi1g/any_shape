# Develop Any Shape

You need a Mac with Apple silicon, macOS 14 or later, and Apple's Command Line Tools (`xcode-select --install`).
Nothing else: one command fetches Python 3.12 and every package into the checkout, 1.5 GB in all.

```
git clone https://github.com/nikhi1g/any_shape && cd any_shape
tools/setup
```

## Run your copy

`.venv/bin/anyshape` runs the code you edit; `tools/install` links it into `~/.local/bin`.
`.venv/bin/anyshape -C examples/doorstop open` builds the window from `macos/` the first time and opens it.

## Test

```
tools/py -m pytest tests/test_bom.py     the file of what you changed
tools/ci --through fast                  rules, static and fast: what a pull request must pass
tools/ci                                 everything, about 20 minutes
```

`tools/ci` checks the commit, not your working files: commit first. Optional tools (Node.js, a slicer, KiCad,
Chrome) add checks and tests; `anyshape doctor` lists what it finds.

## Rules

- One logical change per commit, with a test for behaviour that would otherwise break silently.
- [docs/design.md](docs/design.md) is the contract between modules. A project file or a verb that stops working
  as it did is a breaking change: say so in [CHANGELOG.md](CHANGELOG.md), under Unreleased.
- A number from the world (price, strength, density, a standard) carries its source, its date and its kind:
  measured, computed, datasheet or estimate.
- A claim about a design is true only when a check that ran says so.
- The application process lives long: every cache has a bound, every child process an owner that ends it.
- No vendor or tool names, no attribution trailers and no em dashes in commits, documents or the window.
- A new dependency goes in `pyproject.toml`, `tools/constraints.txt` and [docs/tools/](docs/tools/README.md) with its licence.

## Where things are

`anyshape/cli.py` and `anyshape/commands/` hold the verbs, one file each; `anyshape/app/` the process and the window's
page; `macos/` the native window. [The tour](docs/tour.md) ends with the whole map.
`tools/bundle` builds the app that carries its own Python; [docs/distribution.md](docs/distribution.md) has the release.
