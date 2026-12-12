# Tools: macos

Nothing installed. `macos/build.sh` uses what macOS and its command line developer tools already
ship:

| Tool | From | Licence |
|---|---|---|
| `swiftc`, AppKit, WebKit | Xcode command line tools | Apple SDK licence; Swift is Apache-2.0 |
| `iconutil`, `codesign` (ad hoc), `screencapture` | macOS | Apple |

`screencapture -l` needs the screen recording permission for the process that runs it. Agents may
not change that setting, so `tests/test_macos.py` skips that one check without it and relies on
the app's own snapshot (`ANYSHAPE_MACOS_SHOT=FILE`).

The tests read snapshots with Pillow (MIT-CMU licence), a dependency of the project already. `macos/drive.py EXAMPLE "verb;verb"` copies an example into `out/macos/`, opens it in
the built app on the real daemon and saves a snapshot of the window after each verb, for a check by
eye.
