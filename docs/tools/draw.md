# Tools used by `draw`

| Tool | Version | Licence | Use | Installed by |
|---|---|---|---|---|
| ezdxf | 1.4.5 | MIT (package classifier) | DXF writer: one layer per line type | already in the project `.venv`; not yet in `pyproject.toml` (asked of `core`) |
| reportlab | in `pyproject.toml` | BSD (package metadata) | PDF writer, text widths | `pyproject.toml` |
| build123d | 0.14.0 | Apache-2.0 | hidden-line projection (`drawing_view`) | `pyproject.toml` |
| qlmanage | macOS | system tool | renders a PDF to PNG to review a sheet by eye | macOS |
