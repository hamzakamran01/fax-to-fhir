"""Legibility from OCR words: noise is sharp, so the image score alone misses it."""

from __future__ import annotations

from faxfhir_core.legibility import is_legible, legible_share
from faxfhir_core.providers import OCRPage, OCRWord


def page(*words: tuple[str, float]) -> OCRPage:
    return OCRPage(1, [OCRWord(t, c, (0.1, 0.1, 0.2, 0.2)) for t, c in words], "fake", "1")


def test_share_counts_confident_words_only() -> None:
    assert legible_share(page(("Referral", 0.95), ("Form", 0.8), ("xq~", 0.3), ("rn", 0.79))) == 0.5


def test_speckle_does_not_count_as_text() -> None:
    noisy = page(("i", 0.99), ("l", 0.97), ("ae", 0.2), ("oo.", 0.4), ("ry", 0.5), ("|", 0.9))
    assert legible_share(noisy) == 0.0
    assert not is_legible(noisy)


def test_a_page_with_no_words_is_not_legible() -> None:
    assert legible_share(page()) == 0.0
    assert not is_legible(page())


def test_degraded_but_readable_pages_pass() -> None:
    worn = page(*[("word", 0.9)] * 11, *[("wrd", 0.5)] * 9)
    assert legible_share(worn) == 0.55
    assert is_legible(worn)


def test_a_page_with_more_guesses_than_words_is_flagged() -> None:
    assert not is_legible(page(*[("word", 0.9)] * 9, *[("wrd", 0.5)] * 11))
