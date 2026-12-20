"""Page images in and out: rasterize PDFs, write image PDFs and fax TIFFs.

Needs the ``render`` extra (pypdfium2, Pillow). Output is deterministic: PDF
dates are pinned so the same pages always give the same bytes and sha256.
"""

from __future__ import annotations

import datetime as dt
import io
from collections.abc import Sequence

import pypdfium2 as pdfium
from PIL import Image

from faxfhir_evals.generator.synthea import REFERENCE_DATE

FAX_FINE_DPI = (204, 196)
FAX_STANDARD_DPI = (204, 98)
SCAN_DPI = 200

_PINNED_DATE = dt.datetime.combine(REFERENCE_DATE, dt.time(), dt.UTC).timetuple()
"""PDF creation and modification date (Pillow wants a struct_time)."""


def pdf_to_images(pdf: bytes, dpi: int = SCAN_DPI) -> list[Image.Image]:
    """Every page as an 8-bit grayscale image at ``dpi``."""
    document = pdfium.PdfDocument(pdf)
    try:
        images: list[Image.Image] = []
        for index in range(len(document)):
            page = document[index]
            try:
                bitmap = page.render(scale=dpi / 72, grayscale=True)
                images.append(bitmap.to_pil().convert("L"))
            finally:
                page.close()
        return images
    finally:
        document.close()


def images_to_pdf(images: Sequence[Image.Image], dpi: int = SCAN_DPI) -> bytes:
    """An image-only PDF, as a scanner or an eFax portal produces."""
    first, *rest = [image.convert("L") for image in images]
    buffer = io.BytesIO()
    first.save(
        buffer,
        format="PDF",
        save_all=True,
        append_images=rest,
        resolution=float(dpi),
        creationDate=_PINNED_DATE,
        modDate=_PINNED_DATE,
        producer="faxfhir-eval",
    )
    return buffer.getvalue()


FAX_THRESHOLD = 150
"""Fax machines threshold the scan line; they do not dither paper texture into dots."""


def to_bilevel(image: Image.Image) -> Image.Image:
    if image.mode == "1":
        return image
    gray = image.convert("L").point(lambda value: 255 if value > FAX_THRESHOLD else 0)
    return gray.convert("1", dither=Image.Dither.NONE)


def images_to_fax_tiff(images: Sequence[Image.Image], dpi: tuple[int, int]) -> bytes:
    """A multi-page bilevel CCITT Group 4 TIFF (TIFF-F), the classic fax file.

    For standard mode (``FAX_STANDARD_DPI``) pass images already squashed to
    half height; the resolution tag tells readers to stretch them back.
    """
    first, *rest = [to_bilevel(image) for image in images]
    buffer = io.BytesIO()
    first.save(
        buffer,
        format="TIFF",
        save_all=True,
        append_images=rest,
        compression="group4",
        dpi=dpi,
    )
    return buffer.getvalue()
