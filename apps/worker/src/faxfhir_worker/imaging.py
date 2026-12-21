"""Page preparation algorithms (PRD F2). Pure functions: bytes in, images and numbers out.

* **Load**: PDF pages rendered with pdfium at 200 dpi (capped by pixel size),
  TIFF frames read with Pillow. Both are untrusted input, so page count and
  pixel count are bounded before any heavy work. Fax TIFFs in standard mode
  have non-square pixels (204 x 98 dpi); those frames are stretched to square
  pixels so text is not squashed to half height.
* **Orientation (coarse)**: text lines on an upright page make the horizontal
  projection profile far "spikier" than the vertical one. When the vertical
  profile wins clearly, the page is lying on its side and is turned 90 degrees.
  Upside-down pages (180) cannot be told apart this way; the OCR stage (2.1)
  reads the engine's orientation output and corrects those.
* **Deskew**: projection-profile search. The angle that maximizes the variance of
  row ink sums is the angle at which text lines are horizontal. Coarse search
  over +/-5 degrees, then a fine pass.
* **Quality** in [0, 1]: blends sharpness (variance of a Laplacian), contrast and
  effective resolution. A page below :data:`REFAX_THRESHOLD` is flagged
  "needs re-fax". Blank pages (almost no ink) are reported separately and never
  flagged. The threshold is a starting point, tuned on the dev split later.
"""

from __future__ import annotations

import io
import warnings
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import pypdfium2 as pdfium
from PIL import Image, ImageDraw, ImageOps

from faxfhir_core.ingest import MAX_PAGES

RENDER_DPI = 200
MAX_SIDE_PX = 4000
"""Longest page side after rendering. Letter at 200 dpi is 1700 x 2200."""
MAX_PIXELS = 40_000_000
"""Per-frame bound for TIFF input (decompression-bomb guard)."""
THUMB_WIDTH = 200
REFAX_THRESHOLD = 0.35
BLANK_INK_RATIO = 0.002
DARK_PAPER = 180
"""A page whose paper is darker than this (0 to 255) is an underexposed photo. Of 78
development pages the only dark one measures 127 and the next 225."""
BLACK_PAPER = 40
"""Below this there is nothing to recover: brightening would only show noise."""
BRIGHT_PAPER = 230
ANALYSIS_WIDTH = 800
"""Analysis runs on a downscaled copy: fast and stable across input resolutions."""

FloatArray = npt.NDArray[np.float64]


class UnreadableDocumentError(ValueError):
    """The file could not be decoded."""


class TooManyPagesError(ValueError):
    """More pages than :data:`faxfhir_core.ingest.MAX_PAGES`."""


@dataclass(frozen=True, slots=True)
class PageMetrics:
    rotation_degrees: int
    """Clockwise turn applied to make text lines horizontal (0 or 90)."""
    skew_degrees: float
    """Counter-clockwise correction applied after rotation."""
    quality_score: float
    sharpness: float
    contrast: float
    resolution: float
    ink_ratio: float
    blank: bool
    needs_refax: bool


@dataclass(frozen=True, slots=True)
class PreparedPage:
    page_no: int
    image: Image.Image
    """Grayscale, rotated and deskewed page."""
    metrics: PageMetrics


# --------------------------------------------------------------------------- loading


def load_pages(data: bytes, content_type: str, *, max_pages: int = MAX_PAGES) -> list[Image.Image]:
    """Decode every page as a grayscale image. Raises on unreadable or oversized input.

    Decoders fed hostile bytes fail in many ways (OSError, ValueError, struct
    errors, warnings about corrupt metadata). All of them mean "unreadable".
    """
    loaders = {"application/pdf": _load_pdf, "image/tiff": _load_tiff}
    loader = loaders.get(content_type)
    if loader is None:
        raise UnreadableDocumentError("unsupported content type")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            return loader(data, max_pages)
    except (TooManyPagesError, UnreadableDocumentError):
        raise
    except Exception:  # untrusted input: any decoder failure is "unreadable"
        raise UnreadableDocumentError(content_type) from None


def _load_pdf(data: bytes, max_pages: int) -> list[Image.Image]:
    pdf = pdfium.PdfDocument(data)
    try:
        count = len(pdf)
        if count == 0:
            raise UnreadableDocumentError("pdf has no pages")
        if count > max_pages:
            raise TooManyPagesError(str(count))
        pages: list[Image.Image] = []
        for index in range(count):
            page = pdf[index]
            try:
                width_pt, height_pt = page.get_size()
                scale = RENDER_DPI / 72
                longest = max(width_pt, height_pt) * scale
                if longest > MAX_SIDE_PX:
                    scale *= MAX_SIDE_PX / longest
                bitmap = page.render(scale=scale, grayscale=True)
                pages.append(bitmap.to_pil().convert("L"))
            finally:
                page.close()
        return pages
    finally:
        pdf.close()


def _load_tiff(data: bytes, max_pages: int) -> list[Image.Image]:
    image = Image.open(io.BytesIO(data))
    frames = getattr(image, "n_frames", 1)
    if frames > max_pages:
        raise TooManyPagesError(str(frames))
    pages: list[Image.Image] = []
    for index in range(frames):
        image.seek(index)
        if image.width * image.height > MAX_PIXELS:
            raise UnreadableDocumentError("tiff frame too large")
        dpi = image.info.get("dpi")
        frame = ImageOps.exif_transpose(image) or image
        pages.append(_fit(square_pixels(frame.convert("L"), dpi)))
    return pages


MAX_ASPECT_CORRECTION = 4.0
"""Largest x/y resolution ratio corrected; anything beyond is treated as bad metadata."""


def square_pixels(image: Image.Image, dpi: object) -> Image.Image:
    """Resample so horizontal and vertical resolution match (fax standard mode).

    ``dpi`` is Pillow's ``(x, y)`` resolution tuple, or None. Only the shorter
    axis is stretched, so no detail is thrown away.
    """
    if not (isinstance(dpi, tuple) and len(dpi) == 2):
        return image
    try:
        x_dpi, y_dpi = float(dpi[0]), float(dpi[1])
    except (TypeError, ValueError):
        return image
    if x_dpi <= 0 or y_dpi <= 0:
        return image
    ratio = x_dpi / y_dpi
    if abs(ratio - 1.0) < 0.1 or not (1 / MAX_ASPECT_CORRECTION <= ratio <= MAX_ASPECT_CORRECTION):
        return image
    if ratio > 1:
        return image.resize((image.width, round(image.height * ratio)), Image.Resampling.BILINEAR)
    return image.resize((round(image.width / ratio), image.height), Image.Resampling.BILINEAR)


def _fit(image: Image.Image) -> Image.Image:
    longest = max(image.size)
    if longest <= MAX_SIDE_PX:
        return image
    ratio = MAX_SIDE_PX / longest
    return image.resize((round(image.width * ratio), round(image.height * ratio)))


# --------------------------------------------------------------------------- analysis


def _analysis_copy(image: Image.Image) -> Image.Image:
    if image.width <= ANALYSIS_WIDTH:
        return image
    ratio = ANALYSIS_WIDTH / image.width
    return image.resize((ANALYSIS_WIDTH, max(1, round(image.height * ratio))))


def ink_mask(image: Image.Image) -> FloatArray:
    """1.0 where a pixel is ink (darker than a global Otsu threshold), else 0.0."""
    pixels = np.asarray(image, dtype=np.float64)
    threshold = otsu_threshold(pixels)
    return (pixels < threshold).astype(np.float64)


def otsu_threshold(pixels: FloatArray) -> float:
    histogram, _ = np.histogram(pixels, bins=256, range=(0, 256))
    total = pixels.size
    if total == 0:
        return 128.0
    levels = np.arange(256, dtype=np.float64)
    weight_bg = np.cumsum(histogram)
    weight_fg = total - weight_bg
    cumulative = np.cumsum(histogram * levels)
    mean_total = cumulative[-1] / total
    with np.errstate(divide="ignore", invalid="ignore"):
        mean_bg = cumulative / weight_bg
        mean_fg = (cumulative[-1] - cumulative) / weight_fg
        between = weight_bg * weight_fg * (mean_bg - mean_fg) ** 2
    between = np.nan_to_num(between)
    if not between.any():
        return float(mean_total)
    return float(np.argmax(between)) + 0.5


def profile_score(mask: FloatArray, axis: int) -> float:
    """Variance of ink sums along ``axis`` (1 = per row). High when lines are aligned."""
    sums = mask.sum(axis=axis)
    return float(np.var(sums))


def _best_line_score(mask_image: Image.Image, limit: float = 5.0, step: float = 1.0) -> float:
    """Highest row-profile variance over small rotations, normalized by line length.

    Searching a few angles keeps a skewed page from looking "line-less".
    """
    best = 0.0
    for angle in np.arange(-limit, limit + 0.01, step):
        rotated = mask_image.rotate(float(angle), resample=Image.Resampling.NEAREST, fillcolor=0)
        mask = np.asarray(rotated, dtype=np.float64) / 255.0
        best = max(best, profile_score(mask, axis=1) / max(mask.shape[1], 1) ** 2)
    return best


def detect_rotation(image: Image.Image) -> int:
    """0 if text lines run horizontally, 90 if the page lies on its side."""
    small = _analysis_copy(image)
    mask = ink_mask(small)
    if mask.mean() < BLANK_INK_RATIO:
        return 0
    mask_image = Image.fromarray((mask * 255).astype(np.uint8))
    upright = _best_line_score(mask_image)
    sideways = _best_line_score(mask_image.rotate(-90, expand=True))
    return 90 if sideways > upright * 1.5 else 0


def detect_skew(image: Image.Image, *, limit: float = 5.0) -> float:
    """Counter-clockwise rotation in degrees that makes text lines horizontal."""
    small = _analysis_copy(image)
    mask_image = Image.fromarray((ink_mask(small) * 255).astype(np.uint8))
    if np.asarray(mask_image).mean() < 255 * BLANK_INK_RATIO:
        return 0.0

    def score(angle: float) -> float:
        rotated = mask_image.rotate(angle, resample=Image.Resampling.NEAREST, fillcolor=0)
        return profile_score(np.asarray(rotated, dtype=np.float64) / 255.0, axis=1)

    coarse = max(np.arange(-limit, limit + 0.01, 0.5), key=score)
    fine = max(np.arange(coarse - 0.5, coarse + 0.51, 0.1), key=score)
    angle = round(float(fine), 2)
    return 0.0 if abs(angle) < 0.05 else angle


def laplacian_variance(pixels: FloatArray) -> float:
    if pixels.shape[0] < 3 or pixels.shape[1] < 3:
        return 0.0
    center = pixels[1:-1, 1:-1]
    lap = pixels[:-2, 1:-1] + pixels[2:, 1:-1] + pixels[1:-1, :-2] + pixels[1:-1, 2:] - 4 * center
    return float(np.var(lap))


def measure_quality(image: Image.Image, *, source_height_px: int) -> PageMetrics:
    """Quality metrics for an already rotated and deskewed page."""
    small = _analysis_copy(image)
    pixels = np.asarray(small, dtype=np.float64)
    mask = ink_mask(small)
    ink_ratio = float(mask.mean())
    blank = ink_ratio < BLANK_INK_RATIO

    # Each component is mapped to [0, 1] with a soft knee; constants were set on
    # clean vs degraded synthetic samples and are revisited on the dev split.
    sharpness = min(1.0, laplacian_variance(pixels) / 1500.0)
    ink = pixels[mask > 0]
    paper = pixels[mask == 0]
    contrast = 0.0 if ink.size == 0 or paper.size == 0 else (paper.mean() - ink.mean()) / 255.0
    contrast = float(min(1.0, max(0.0, contrast) / 0.6))
    resolution = float(min(1.0, source_height_px / 2000.0))

    # Multiplicative on sharpness: a blurred page is unreadable however good its contrast.
    score = 0.0 if blank else (sharpness**0.35) * (0.65 * contrast + 0.35 * resolution)
    score = round(min(1.0, max(0.0, score)), 4)
    return PageMetrics(
        rotation_degrees=0,
        skew_degrees=0.0,
        quality_score=score,
        sharpness=round(sharpness, 4),
        contrast=round(contrast, 4),
        resolution=round(resolution, 4),
        ink_ratio=round(ink_ratio, 5),
        blank=blank,
        needs_refax=(not blank) and score < REFAX_THRESHOLD,
    )


# --------------------------------------------------------------------------- pipeline


def paper_brightness(image: Image.Image) -> float:
    """Gray level of the paper: 95 percent of the pixels are darker or equal."""
    small = _analysis_copy(image)
    return float(np.percentile(np.asarray(small), 95))


def brighten(image: Image.Image) -> Image.Image:
    """Lift an underexposed photo to normal paper brightness. Other pages are returned as is."""
    paper = paper_brightness(image)
    if not BLACK_PAPER <= paper < DARK_PAPER:
        return image
    gain = BRIGHT_PAPER / paper
    return image.point([min(255, round(level * gain)) for level in range(256)])


def prepare_page(page_no: int, image: Image.Image) -> PreparedPage:
    """Brighten if too dark, rotate, deskew and score one page."""
    image = brighten(image)
    source_height = max(image.size)
    rotation = detect_rotation(image)
    upright = image.rotate(-rotation, expand=True) if rotation else image
    skew = detect_skew(upright)
    straight = (
        upright.rotate(skew, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255)
        if skew
        else upright
    )
    metrics = measure_quality(straight, source_height_px=source_height)
    metrics = PageMetrics(
        rotation_degrees=rotation,
        skew_degrees=skew,
        quality_score=metrics.quality_score,
        sharpness=metrics.sharpness,
        contrast=metrics.contrast,
        resolution=metrics.resolution,
        ink_ratio=metrics.ink_ratio,
        blank=metrics.blank,
        needs_refax=metrics.needs_refax,
    )
    return PreparedPage(page_no=page_no, image=straight, metrics=metrics)


def to_png(image: Image.Image) -> bytes:
    """Deterministic PNG bytes (no timestamps or text chunks), so keys stay content-addressed."""
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=False, compress_level=6)
    return buffer.getvalue()


def thumbnail(image: Image.Image, width: int = THUMB_WIDTH) -> Image.Image:
    ratio = width / image.width
    return image.resize((width, max(1, round(image.height * ratio))), Image.Resampling.LANCZOS)


def black_out(png: bytes, boxes: Sequence[tuple[float, float, float, float]]) -> bytes:
    """The page with each box (normalized 0 to 1, origin top left) painted black."""
    with Image.open(io.BytesIO(png)) as image:
        page = image.convert("L")
    draw = ImageDraw.Draw(page)
    for x0, y0, x1, y1 in boxes:
        draw.rectangle(
            (x0 * page.width - 2, y0 * page.height - 2, x1 * page.width + 2, y1 * page.height + 2),
            fill=0,
        )
    return to_png(page)
