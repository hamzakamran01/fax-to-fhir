"""HTML to PDF with WeasyPrint.

WeasyPrint needs Pango and HarfBuzz system libraries, so it is an optional
extra (``faxfhir-evals[render]``) installed only in the generator Docker image.
Importing this module never fails; calling :func:`html_to_pdf` without the
libraries raises :class:`RendererUnavailableError` with a hint.
"""

from __future__ import annotations

from faxfhir_evals.render.layouts import TEMPLATE_DIR


class RendererUnavailableError(RuntimeError):
    """WeasyPrint or its system libraries are missing (use `just data-build`)."""


class PageCountMismatchError(RuntimeError):
    """The rendered PDF does not have the page count the ground truth declares."""


def html_to_pdf(html: str, *, expected_pages: int) -> bytes:
    """Render ``html`` and fail loudly if content overflowed onto extra pages."""
    try:
        from weasyprint import HTML
    except (ImportError, OSError) as exc:
        raise RendererUnavailableError(
            "WeasyPrint is not available here; run the generator image (`just data-build`)"
        ) from exc
    document = HTML(string=html, base_url=str(TEMPLATE_DIR)).render()
    if len(document.pages) != expected_pages:
        raise PageCountMismatchError(
            f"rendered {len(document.pages)} pages, ground truth declares {expected_pages}"
        )
    pdf: bytes = document.write_pdf()
    return pdf


def render_pdf(html: str, pages: int) -> bytes:
    """Positional form of :func:`html_to_pdf` (module level, so worker processes can use it)."""
    return html_to_pdf(html, expected_pages=pages)
