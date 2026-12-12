# Tools used by `report`

| Tool | Version | Licence | Use | Installed by |
|---|---|---|---|---|
| reportlab | in `pyproject.toml` | BSD (package metadata) | the PDF twin of the report | `pyproject.toml` |
| pypdf | 7.3.1 | BSD-3-Clause (package metadata) | appends the drawing PDFs after the report, so a shop prints one file | `pyproject.toml` (first installed with `uv pip install --python .venv/bin/python pypdf`) |
| Google Chrome, headless | system app | proprietary, already installed | prints `report.html` to PDF once, to review the paper layout by eye; not used by the code | already on this Mac |
