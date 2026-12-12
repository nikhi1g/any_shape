"""The materials sheet: `out/report.html`, `out/report.md` and `out/report.pdf`, written as a short
paper from live data (docs/design.md section 12). Every other module is optional: what is missing
is stated in the document, never a crash."""
from __future__ import annotations

from pathlib import Path

__all__ = ["build", "make"]


def build(design, out=None, *, generate: bool = True, pdf: bool = True) -> list[Path]:
    """Write the report for `design` into `out` (default: the project's `out/`).

    `generate` makes pictures, drawings, model and print files now through their modules; `pdf`
    adds a PDF twin. Returns the files written, HTML first.
    """
    return make(design, out, generate=generate, pdf=pdf)[0]


def make(design, out=None, *, generate: bool = True, pdf: bool = True) -> tuple[list[Path], dict]:
    """`build`, also returning the facts the report was written from (gaps, findings, ...)."""
    from .compose import compose
    from .doc import tidy
    from .gather import collect, files
    from .write import html, markdown
    from .write import append_pdfs
    from .write import pdf as write_pdf

    if out is None:
        if design.project is None:
            raise ValueError("report.build: a design without a project needs `out`")
        out = design.project.out
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    data = collect(design, out, generate=generate)
    targets = [out / "report.html", out / "report.md", out / "report.pdf"]
    blocks = tidy(compose(data, files(out, skip=tuple(targets))))
    title = f"{data['name']}: report"
    written = [targets[0], targets[1]]
    _atomic(targets[0], html(blocks, out, title))
    _atomic(targets[1], markdown(blocks, out))
    if pdf:
        try:
            write_pdf(blocks, targets[2], title)
            written.append(targets[2])
        except Exception as e:  # noqa: BLE001: the HTML is the report; the PDF is a convenience
            data["gaps"].add("PDF", f"{type(e).__name__}: {str(e)[:200]}")
        else:
            try:
                append_pdfs(targets[2], data["drawings"])
            except ImportError:
                data["gaps"].add("Drawings in the PDF", "pypdf is not installed; the drawings are separate files")
            except Exception as e:  # noqa: BLE001
                data["gaps"].add("Drawings in the PDF", f"{type(e).__name__}: {str(e)[:200]}")
    return written, data


def _atomic(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text)
    tmp.replace(path)
