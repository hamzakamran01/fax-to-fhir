from __future__ import annotations

import pytest
from PIL import Image

from faxfhir_worker.imaging import (
    BRIGHT_PAPER,
    TooManyPagesError,
    UnreadableDocumentError,
    brighten,
    detect_rotation,
    detect_skew,
    load_pages,
    measure_quality,
    paper_brightness,
    prepare_page,
    square_pixels,
    thumbnail,
    to_png,
)

from .pages import as_pdf, as_tiff, blurred, faded, text_page

PAGE = text_page()


def test_pdf_pages_render_to_grayscale_at_200_dpi() -> None:
    pages = load_pages(as_pdf(PAGE, text_page(seed=2)), "application/pdf")
    assert len(pages) == 2
    assert all(p.mode == "L" for p in pages)
    assert abs(pages[0].height - 2200) <= 2


def test_tiff_frames_are_loaded() -> None:
    pages = load_pages(as_tiff(PAGE, PAGE, PAGE), "image/tiff")
    assert len(pages) == 3


def test_standard_mode_fax_tiff_gets_square_pixels() -> None:
    """204 x 98 dpi G4 frames (fax standard mode) are stretched back to full height."""
    import io

    squashed = PAGE.resize((PAGE.width, PAGE.height // 2)).convert("1")
    buffer = io.BytesIO()
    squashed.save(buffer, format="TIFF", compression="group4", dpi=(204, 98))
    (page,) = load_pages(buffer.getvalue(), "image/tiff")
    assert page.mode == "L"
    assert page.width == squashed.width
    assert abs(page.height - squashed.height * 204 / 98) <= 1


@pytest.mark.parametrize("dpi", [None, (200, 200), (204, 196), "bad", (0, 98), (300, 10), ("x", 1)])
def test_square_pixels_leaves_square_or_suspect_metadata_alone(dpi: object) -> None:
    image = Image.new("L", (100, 50))
    assert square_pixels(image, dpi).size == (100, 50)


def test_square_pixels_stretches_the_shorter_axis() -> None:
    image = Image.new("L", (100, 50))
    assert square_pixels(image, (100, 200)).size == (200, 50)


def test_page_limit_is_enforced_for_both_formats() -> None:
    small = text_page(200, 260)
    with pytest.raises(TooManyPagesError):
        load_pages(as_tiff(*[small] * 4), "image/tiff", max_pages=3)
    with pytest.raises(TooManyPagesError):
        load_pages(as_pdf(*[small] * 4), "application/pdf", max_pages=3)


@pytest.mark.parametrize(
    ("data", "content_type"),
    [
        (b"%PDF-1.7 truncated garbage", "application/pdf"),
        (b"II*\x00garbage", "image/tiff"),
        (b"anything", "text/plain"),
    ],
)
def test_garbage_is_unreadable(data: bytes, content_type: str) -> None:
    with pytest.raises(UnreadableDocumentError):
        load_pages(data, content_type)


@pytest.mark.parametrize("angle", [-3.0, -1.2, 0.8, 2.5, 4.0])
def test_skew_is_recovered(angle: float) -> None:
    skewed = PAGE.rotate(angle, expand=True, fillcolor=255)
    assert detect_skew(skewed) == pytest.approx(-angle, abs=0.35)


def test_straight_page_has_no_skew() -> None:
    assert detect_skew(PAGE) == 0.0


def test_sideways_page_is_detected() -> None:
    assert detect_rotation(PAGE) == 0
    assert detect_rotation(PAGE.rotate(90, expand=True)) == 90


def test_prepare_straightens_a_sideways_skewed_page() -> None:
    crooked = PAGE.rotate(2.0, expand=True, fillcolor=255).rotate(90, expand=True)
    prepared = prepare_page(1, crooked)
    assert prepared.metrics.rotation_degrees == 90
    assert prepared.metrics.skew_degrees == pytest.approx(-2.0, abs=0.35)
    assert prepared.image.height > prepared.image.width
    assert detect_skew(prepared.image) == pytest.approx(0.0, abs=0.35)


def test_quality_ranks_clean_above_degraded() -> None:
    clean = measure_quality(PAGE, source_height_px=2200)
    blurry = measure_quality(blurred(PAGE), source_height_px=2200)
    washed = measure_quality(faded(blurred(PAGE, 3)), source_height_px=2200)
    tiny = measure_quality(PAGE.resize((340, 440)), source_height_px=440)
    assert clean.quality_score > 0.7
    assert not clean.needs_refax
    assert clean.quality_score > blurry.quality_score
    assert clean.quality_score > washed.quality_score
    assert clean.quality_score > tiny.quality_score
    assert blurry.needs_refax


def test_a_dark_photo_is_brightened_and_other_pages_are_untouched() -> None:
    dark = PAGE.point([round(level * 0.5) for level in range(256)])
    assert paper_brightness(dark) == pytest.approx(128, abs=2)
    assert paper_brightness(brighten(dark)) == pytest.approx(BRIGHT_PAPER, abs=2)
    before = measure_quality(dark, source_height_px=2200).quality_score
    assert prepare_page(1, dark).metrics.quality_score > before

    dim = PAGE.point([round(level * 0.8) for level in range(256)])
    black = Image.new("L", (1700, 2200), 10)
    for page in (PAGE, dim, black):
        assert brighten(page) is page


def test_blank_page_is_blank_not_refax() -> None:
    metrics = measure_quality(Image.new("L", (1700, 2200), 255), source_height_px=2200)
    assert metrics.blank
    assert not metrics.needs_refax
    assert metrics.quality_score == 0.0


def test_png_output_is_deterministic_and_thumbnail_sized() -> None:
    assert to_png(PAGE) == to_png(PAGE.copy())
    thumb = thumbnail(PAGE)
    assert thumb.width == 200
    assert thumb.height == round(2200 * 200 / 1700)


def test_refax_threshold_matches_versioned_config() -> None:
    from faxfhir_core.config import load_thresholds
    from faxfhir_worker.imaging import REFAX_THRESHOLD

    assert load_thresholds().page_quality.refax_below == REFAX_THRESHOLD
