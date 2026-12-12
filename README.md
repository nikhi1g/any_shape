# Any Shape

Any Shape turns a prompt and a budget into hardware a person can make: a parametric model, checks that
say whether it works, a bill of materials with real offers, drawings, and files to print or send to a shop.
An agent drives it from any terminal with the `anyshape` command, one short record per line.
A person sees the same design in a window and changes it by hand. Both edit one folder on your own Mac.
Nothing is hosted, and nothing is bought: it prepares the order, you place it.

![The window on the parking drone example](docs/img/window.png)

## Install

A Mac with Apple silicon and macOS 14 or later. Nothing else: the app carries all it runs.

1. Download `AnyShape-0.8.0-macos-arm64.zip` from the [releases](https://github.com/nikhi1g/any_shape/releases) and double-click it.
2. Move `AnyShape.app` to Applications.
3. Open it, and choose Any Shape > Install Command Line Tool. It puts `anyshape` in `~/.local/bin` and says
   what to add if that folder is not on your PATH.

Version 0.8.0 is signed by its developer and not yet notarized by Apple, so the first opening takes one step
more. macOS says "AnyShape" Not Opened, and that Apple could not verify it is free of malware. Choose Done (not
Move to Trash), then System Settings > Privacy & Security > Open Anyway, and Open. It asks once.

Or, before opening it, in Terminal:

```
xattr -dr com.apple.quarantine /Applications/AnyShape.app
```

## A first design

```
anyshape new wedge --from part --budget 20 --gap 'a door blows shut; hold it open'
anyshape -C wedge check
anyshape -C wedge open
```

It is a doorstop with its price and its checks, open in the window. Drag its sizes, or
`anyshape -C wedge set width=80`. Then `anyshape -C wedge make --package` writes the files to make it.

Next: [a tour](docs/tour.md) from one sentence to a drone's parts, [the first ten minutes by hand](docs/tutorial_hand.md),
[the guide](docs/guide.md), and [complete designs](examples/README.md).

## For agents

[AGENTS.md](AGENTS.md) installs the app without a person and gives the working loop. `anyshape guide` is the
whole manual in under 120 lines. [skill/SKILL.md](skill/SKILL.md) tells a coding agent that the command exists.

## Develop

`tools/setup` prepares a checkout in one command; [CONTRIBUTING.md](CONTRIBUTING.md) has the rest.

## Limits

- Prices are as old as the date beside them. Many numbers are estimates and say so.
- A design is shown to work only by the checks that ran on it. The report lists what was not verified.
- The app has no stress mesher, so it computes no finite element stress; a development checkout does.
- A design is a Python program: read one from someone else before you open it ([security](docs/security.md)).

Apache License 2.0: [LICENSE](LICENSE), [NOTICE](NOTICE), and [the licences of what the app carries](docs/licences.md).
Versions: [CHANGELOG.md](CHANGELOG.md).
