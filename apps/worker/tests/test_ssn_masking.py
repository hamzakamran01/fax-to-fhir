"""An SSN on a fax reaches neither storage nor the model (docs/SECURITY.md, section 1)."""

from __future__ import annotations

import io
from typing import Any

import pytest
from PIL import Image

from faxfhir_core.providers import LLMUsage, OCRPage, OCRWord, PageImage
from faxfhir_core.schemas import DocType
from faxfhir_platform.ocr.cache import CachedOCR, page_from_json, page_to_json
from faxfhir_platform.storage import InMemoryObjectStore
from faxfhir_worker.imaging import to_png
from faxfhir_worker.steps import classify_packet, extract_segment

SSN = "900-45-6789"  # invented: numbers from 900 on are never issued
BOX = (0.4, 0.4, 0.6, 0.45)


class SSNPage:
    name, version = "fake", "1"

    def __init__(self, number: str = SSN) -> None:
        self.number = number

    def recognize(self, *, page: int, png: bytes) -> OCRPage:
        words = [
            OCRWord("Referral", 0.9, (0.1, 0.1, 0.3, 0.15)),
            OCRWord("SSN:", 0.9, (0.3, 0.4, 0.38, 0.45)),
            OCRWord(self.number, 0.9, BOX),
        ]
        return OCRPage(page, words, self.name, self.version)


class StopHereError(Exception):
    """Raised once the request was seen; the answer does not matter here."""


class SeesEverything:
    name = "spy"

    def __init__(self) -> None:
        self.text = ""
        self.images: list[bytes] = []

    def extract(self, **request: Any) -> tuple[Any, LLMUsage]:
        self.text += request["ocr_text"]
        self.images += [p.png for p in request["pages"]]
        raise StopHereError


def white_page() -> bytes:
    return to_png(Image.new("L", (400, 500), 255))


def shade(png: bytes, x: float, y: float) -> int:
    with Image.open(io.BytesIO(png)) as image:
        value = image.getpixel((int(x * image.width), int(y * image.height)))
    assert isinstance(value, int)
    return value


@pytest.mark.parametrize("number", [SSN, "900456789"])
def test_the_store_and_the_model_never_get_the_number(number: str) -> None:
    store, model, png = InMemoryObjectStore(), SeesEverything(), white_page()
    ocr = CachedOCR(SSNPage(number), store)
    page = ocr.recognize(page=1, png=png)
    image = PageImage(page=1, png=png)

    assert number.encode() not in store.get(key=ocr.key_for(png))
    with pytest.raises(StopHereError):
        classify_packet(model, [image], [page])
    with pytest.raises(StopHereError):
        extract_segment(model, [image], {1: page}, {1: DocType.REFERRAL_FORM})

    assert "Referral" in model.text
    assert number not in model.text
    assert len(model.images) == 2
    for sent in model.images:
        assert shade(sent, 0.5, 0.425) == 0  # the number is blacked out
        assert shade(sent, 0.2, 0.125) == 255  # the rest of the page is not


def test_text_stored_before_masking_existed_is_masked_when_read() -> None:
    old = page_to_json(SSNPage().recognize(page=1, png=b""))
    assert SSN.encode() in old
    assert all(SSN not in w.text for w in page_from_json(old, page=1).words)


def test_a_page_without_an_ssn_is_sent_unchanged() -> None:
    model, png = SeesEverything(), white_page()
    page = OCRPage(1, [OCRWord("613906048", 0.9, BOX)], "fake", "1")
    with pytest.raises(StopHereError):
        classify_packet(model, [PageImage(page=1, png=png)], [page])
    assert model.images == [png]
