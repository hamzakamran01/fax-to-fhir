"""Turn a :class:`DocumentSpec` into file bytes.

* Profile ``none`` (clean tier): the single part's vector PDF, as rendered.
* Capture profiles: every page is rasterized at 200 dpi, laid onto a photographed
  sheet of paper (``photo``) and written as an image PDF.
* Any other profile: every part is rendered, rasterized at 200 dpi, degraded
  page by page with a per-page seed, then written as an image PDF (scan) or a
  bilevel Group 4 TIFF at fax resolution (fine 204 x 196, standard 204 x 98).

Rendering, rasterizing and degrading are injectable so the orchestration is
unit-tested without WeasyPrint or Augraphy.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from PIL import Image

from faxfhir_evals.render.photo import photograph_pages
from faxfhir_evals.render.raster import (
    FAX_FINE_DPI,
    FAX_STANDARD_DPI,
    SCAN_DPI,
    images_to_fax_tiff,
    images_to_pdf,
    pdf_to_images,
)
from faxfhir_evals.render.specs import CAPTURE_PROFILES, DocumentSpec, Profile

HtmlToPdf = Callable[[str, int], bytes]
"""``(html, expected_pages) -> pdf``; raises if the page count differs."""
Degrade = Callable[[Image.Image, Profile, int], Image.Image]
"""``(page, profile, seed) -> page``."""


@dataclass(frozen=True)
class BuiltDocument:
    body: bytes
    extension: str


def page_seed(spec: DocumentSpec, page_index: int) -> int:
    return spec.rng(f"page-{page_index}").randrange(2**31)


def to_fax_resolution(image: Image.Image, profile: Profile) -> Image.Image:
    """Resample a 200 dpi page to the fax grid: 204 dpi across, 196 or 98 down."""
    x_dpi, y_dpi = FAX_STANDARD_DPI if profile is Profile.FAX_STANDARD else FAX_FINE_DPI
    size = (round(image.width * x_dpi / SCAN_DPI), round(image.height * y_dpi / SCAN_DPI))
    return image.resize(size, Image.Resampling.LANCZOS)


def build_document(spec: DocumentSpec, *, to_pdf: HtmlToPdf, degrade: Degrade) -> BuiltDocument:
    parts = spec.html_parts()
    if spec.profile is Profile.NONE:
        if len(parts) != 1:
            raise ValueError("clean documents are a single part")
        html, pages = parts[0]
        return BuiltDocument(to_pdf(html, pages), "pdf")
    images: list[Image.Image] = []
    for html, pages in parts:
        images.extend(pdf_to_images(to_pdf(html, pages), SCAN_DPI))
    if len(images) != spec.page_count:
        raise ValueError(f"rasterized {len(images)} pages, spec declares {spec.page_count}")
    if spec.capture is not None:
        seeds = [page_seed(spec, index) for index in range(len(images))]
        return finish(photograph_pages(images, spec.capture, spec.profile, seeds), spec.profile)
    finished = [
        degrade(image, spec.profile, page_seed(spec, index)) for index, image in enumerate(images)
    ]
    return finish(finished, spec.profile)


def finish(images: Sequence[Image.Image], profile: Profile) -> BuiltDocument:
    if profile is Profile.SCAN or profile in CAPTURE_PROFILES:
        return BuiltDocument(images_to_pdf(images, SCAN_DPI), "pdf")
    dpi = FAX_STANDARD_DPI if profile is Profile.FAX_STANDARD else FAX_FINE_DPI
    pages = [to_fax_resolution(image, profile) for image in images]
    return BuiltDocument(images_to_fax_tiff(pages, dpi), "tiff")
