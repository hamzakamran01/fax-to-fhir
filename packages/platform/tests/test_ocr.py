"""OCR adapters and cache. Textract runs through botocore's Stubber (no network);
the Tesseract binary test runs only where the binary is installed (worker image).
All text below is synthetic."""

from __future__ import annotations

import io
import json
import subprocess

import boto3
import pytest
from botocore.stub import Stubber

from faxfhir_core.providers import OCRPage, OCRProvider, OCRWord
from faxfhir_platform.ocr import CachedOCR, TesseractOCR, TextractOCR, build_ocr_provider
from faxfhir_platform.ocr import tesseract as tesseract_module
from faxfhir_platform.ocr.cache import page_from_json, page_to_json
from faxfhir_platform.ocr.tesseract import (
    TesseractError,
    TesseractSettings,
    parse_tsv,
    parse_version,
)
from faxfhir_platform.ocr.textract import API_VERSION, words_from_blocks
from faxfhir_platform.storage import InMemoryObjectStore

TSV_HEADER = (
    "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"
)
TSV = "\n".join(
    [
        TSV_HEADER,
        "1\t1\t0\t0\t0\t0\t0\t0\t1000\t2000\t-1\t",
        "2\t1\t1\t0\t0\t0\t100\t200\t500\t50\t-1\t",
        "5\t1\t1\t1\t1\t1\t100\t200\t200\t40\t96.5\tReferral",
        "5\t1\t1\t1\t1\t2\t350\t200\t150\t40\t61\tTESTPATIENT",
        "5\t1\t1\t1\t1\t3\t520\t200\t10\t40\t95\t ",
        "5\t1\t1\t1\t1\t4\t990\t1990\t50\t50\t-1\tnoise",
    ]
)


# ------------------------------------------------------------------ tesseract parsing


def test_parse_tsv_keeps_words_and_normalizes_boxes() -> None:
    words = parse_tsv(TSV)
    assert [w.text for w in words] == ["Referral", "TESTPATIENT"]
    assert words[0].confidence == 0.965
    assert words[0].bbox == (0.1, 0.1, 0.3, 0.12)
    assert words[1].confidence == 0.61


def test_parse_tsv_clamps_boxes_inside_the_page() -> None:
    tsv = (
        TSV_HEADER
        + "\n1\t1\t0\t0\t0\t0\t0\t0\t100\t100\t-1\t\n5\t1\t1\t1\t1\t1\t90\t90\t20\t20\t80\tEdge"
    )
    (word,) = parse_tsv(tsv)
    assert word.bbox == (0.9, 0.9, 1.0, 1.0)


@pytest.mark.parametrize("bad", ["", "nonsense\theader\n1\t2"])
def test_parse_tsv_rejects_unusable_output(bad: str) -> None:
    with pytest.raises(TesseractError):
        parse_tsv(bad)


def test_parse_version() -> None:
    assert parse_version("tesseract 5.3.4\n leptonica-1.84.1\n") == "5.3.4"
    assert parse_version("tesseract v5.5.0.20241111") == "5.5.0.20241111"
    with pytest.raises(TesseractError):
        parse_version("something else")


def test_missing_binary_raises_clear_error() -> None:
    from faxfhir_platform.ocr.tesseract import TesseractSettings

    ocr = TesseractOCR(TesseractSettings(binary="definitely-not-tesseract-binary"))
    with pytest.raises(TesseractError, match="not found"):
        ocr.recognize(page=1, png=b"\x89PNG")


@pytest.mark.skipif(not TesseractOCR.available(), reason="tesseract binary not installed")
def test_tesseract_reads_a_rendered_page() -> None:
    pil = pytest.importorskip("PIL.Image")
    draw_mod = pytest.importorskip("PIL.ImageDraw")
    font_mod = pytest.importorskip("PIL.ImageFont")
    image = pil.new("L", (1200, 400), 255)
    font = font_mod.load_default(size=64)
    draw_mod.Draw(image).text((60, 150), "REFERRAL ORDER", fill=0, font=font)
    buf = io.BytesIO()
    image.save(buf, format="PNG")

    page = TesseractOCR().recognize(page=3, png=buf.getvalue())
    assert page.page == 3
    assert page.engine == "tesseract"
    assert "REFERRAL" in {w.text.upper() for w in page.words}
    assert all(0.0 <= v <= 1.0 for w in page.words for v in w.bbox)


# ------------------------------------------------------------------ textract

BLOCKS = [
    {
        "BlockType": "PAGE",
        "Geometry": {"BoundingBox": {"Left": 0, "Top": 0, "Width": 1, "Height": 1}},
    },
    {
        "BlockType": "LINE",
        "Text": "Referral TESTPATIENT",
        "Confidence": 99.0,
        "Geometry": {"BoundingBox": {"Left": 0.1, "Top": 0.1, "Width": 0.4, "Height": 0.02}},
    },
    {
        "BlockType": "WORD",
        "Text": "Referral",
        "TextType": "PRINTED",
        "Confidence": 99.25,
        "Geometry": {"BoundingBox": {"Left": 0.1, "Top": 0.1, "Width": 0.2, "Height": 0.02}},
    },
    {
        "BlockType": "WORD",
        "Text": "TESTPATIENT",
        "TextType": "HANDWRITING",
        "Confidence": 72.5,
        "Geometry": {"BoundingBox": {"Left": 0.35, "Top": 0.1, "Width": 0.7, "Height": 0.02}},
    },
]


def test_words_from_blocks_maps_only_words() -> None:
    words = words_from_blocks(BLOCKS)
    assert [w.text for w in words] == ["Referral", "TESTPATIENT"]
    assert words[0].confidence == 0.9925
    assert words[0].bbox == (0.1, 0.1, 0.3, 0.12)
    assert words[1].bbox[2] == 1.0  # clamped


def test_textract_adapter_with_stubbed_client() -> None:
    client = boto3.client(
        "textract", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="x"
    )
    png = b"\x89PNG synthetic"
    with Stubber(client) as stub:
        stub.add_response(
            "detect_document_text",
            {"Blocks": BLOCKS, "DocumentMetadata": {"Pages": 1}},
            {"Document": {"Bytes": png}},
        )
        page = TextractOCR(client=client).recognize(page=2, png=png)
        stub.assert_no_pending_responses()
    assert page.page == 2
    assert page.engine == "textract"
    assert page.engine_version == API_VERSION
    assert len(page.words) == 2


# ------------------------------------------------------------------ cache


class FakeOCR:
    name = "fake"
    version = "1.0"

    def __init__(self) -> None:
        self.calls = 0

    def recognize(self, *, page: int, png: bytes) -> OCRPage:
        self.calls += 1
        return OCRPage(
            page=page,
            words=[OCRWord(text="Hello", confidence=0.9, bbox=(0.1, 0.2, 0.3, 0.4))],
            engine="fake",
            engine_version="1.0",
        )


def test_cache_runs_the_engine_once_per_page_hash() -> None:
    inner, store = FakeOCR(), InMemoryObjectStore()
    ocr = CachedOCR(inner, store)
    assert isinstance(ocr, OCRProvider)

    first = ocr.recognize(page=1, png=b"page-a")
    again = ocr.recognize(page=4, png=b"page-a")
    other = ocr.recognize(page=1, png=b"page-b")

    assert inner.calls == 2
    assert (ocr.hits, ocr.misses) == (1, 2)
    assert again.page == 4  # page number comes from the caller, not the cache
    assert again.words == first.words
    assert other.words == first.words


def test_cache_keys_include_engine_version() -> None:
    store = InMemoryObjectStore()
    v1 = FakeOCR()
    CachedOCR(v1, store).recognize(page=1, png=b"page-a")
    v2 = FakeOCR()
    v2.version = "2.0"
    CachedOCR(v2, store).recognize(page=1, png=b"page-a")
    assert v2.calls == 1


def test_cache_json_roundtrip_and_schema_guard() -> None:
    page = FakeOCR().recognize(page=1, png=b"x")
    assert page_from_json(page_to_json(page), page=1) == OCRPage(
        page=1, words=list(page.words), engine="fake", engine_version="1.0"
    )
    with pytest.raises(ValueError, match="schema"):
        page_from_json(json.dumps({"schema": 99}).encode(), page=1)


# ------------------------------------------------------------------ factory


def test_factory_defaults_to_local_and_rejects_unknown() -> None:
    store = InMemoryObjectStore()
    assert build_ocr_provider({}, store).name == "tesseract"
    assert (
        build_ocr_provider(
            {"FAXFHIR_OCR_PROVIDER": "textract", "AWS_REGION": "us-east-1"}, store
        ).name
        == "textract"
    )
    with pytest.raises(ValueError, match="FAXFHIR_OCR_PROVIDER"):
        build_ocr_provider({"FAXFHIR_OCR_PROVIDER": "magic"}, store)


def test_tesseract_runs_single_threaded_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """OpenMP oversubscription turned 1-second pages into timeouts; one thread per run."""
    seen: dict[str, object] = {}

    def fake_run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        seen.update(kwargs)
        return subprocess.CompletedProcess(argv, 0, stdout=b"tesseract 5.3.4", stderr=b"")

    monkeypatch.setattr(tesseract_module.shutil, "which", lambda _: "/usr/bin/tesseract")
    monkeypatch.setattr(tesseract_module.subprocess, "run", fake_run)
    assert TesseractOCR().version == "5.3.4"
    env = seen["env"]
    assert isinstance(env, dict)
    assert env["OMP_THREAD_LIMIT"] == "1"
    assert TesseractOCR(TesseractSettings(threads=2))._env()["OMP_THREAD_LIMIT"] == "2"
