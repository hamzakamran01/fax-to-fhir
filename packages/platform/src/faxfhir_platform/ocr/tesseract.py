"""Local OCR with Tesseract 5 (docs/adr/0009-local-ocr-tesseract.md).

The adapter runs the ``tesseract`` binary in a subprocess and parses its TSV
output, so there is no Python wrapper dependency. The page image goes in on
stdin and words come back on stdout; nothing touches the disk and nothing is
logged except counts and durations.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass

from faxfhir_core.providers import OCRPage, OCRWord

ENGINE = "tesseract"
_WORD_LEVEL = "5"
_PAGE_LEVEL = "1"
_VERSION = re.compile(r"tesseract\s+v?(\d+(?:\.\d+)*)", re.IGNORECASE)


class TesseractError(RuntimeError):
    """The binary is missing, failed, or produced output we cannot parse."""


@dataclass(frozen=True, slots=True)
class TesseractSettings:
    binary: str = "tesseract"
    language: str = "eng"
    page_segmentation_mode: int = 3
    """3 is fully automatic layout analysis, right for mixed fax layouts."""
    timeout_seconds: float = 60.0
    threads: int = 1
    """OpenMP threads per run (``OMP_THREAD_LIMIT``). Tesseract's default uses every
    core per page; with several pages in flight the threads oversubscribe the CPU
    and a 1-second page can take over a minute. One thread per run, with
    parallelism across pages, is the engine's documented recommendation."""


def parse_tsv(tsv: str) -> list[OCRWord]:
    """Turn Tesseract TSV into words with confidence in [0, 1] and normalized boxes.

    The level-1 row gives the page size used to normalize word boxes. Rows with
    empty text or a negative confidence (layout rows, not words) are skipped.
    """
    lines = [line for line in tsv.splitlines() if line.strip()]
    if not lines:
        raise TesseractError("empty TSV output")
    header = lines[0].split("\t")
    try:
        col = {
            name: header.index(name)
            for name in (
                "level",
                "left",
                "top",
                "width",
                "height",
                "conf",
                "text",
            )
        }
    except ValueError as exc:
        raise TesseractError("unexpected TSV header") from exc

    page_w = page_h = 0
    words: list[OCRWord] = []
    for line in lines[1:]:
        cells = line.split("\t")
        if len(cells) < len(header):
            cells += [""] * (len(header) - len(cells))
        level = cells[col["level"]]
        left, top = int(cells[col["left"]]), int(cells[col["top"]])
        width, height = int(cells[col["width"]]), int(cells[col["height"]])
        if level == _PAGE_LEVEL:
            page_w, page_h = width, height
            continue
        if level != _WORD_LEVEL:
            continue
        text = cells[col["text"]].strip()
        conf = float(cells[col["conf"]])
        if not text or conf < 0:
            continue
        if page_w <= 0 or page_h <= 0:
            raise TesseractError("word row before page size")
        words.append(
            OCRWord(
                text=text,
                confidence=round(min(conf, 100.0) / 100.0, 4),
                bbox=(
                    _clamp(left / page_w),
                    _clamp(top / page_h),
                    _clamp((left + width) / page_w),
                    _clamp((top + height) / page_h),
                ),
            )
        )
    return words


def _clamp(value: float) -> float:
    return round(min(max(value, 0.0), 1.0), 6)


def parse_version(output: str) -> str:
    """Extract ``5.3.4`` from ``tesseract --version`` output."""
    match = _VERSION.search(output)
    if match is None:
        raise TesseractError("cannot read tesseract version")
    return match.group(1)


class TesseractOCR:
    """:class:`faxfhir_core.providers.OCRProvider` backed by the local binary."""

    name = ENGINE

    def __init__(self, settings: TesseractSettings | None = None) -> None:
        self._settings = settings or TesseractSettings()
        self._version: str | None = None

    @staticmethod
    def available(binary: str = "tesseract") -> bool:
        return shutil.which(binary) is not None

    @property
    def version(self) -> str:
        if self._version is None:
            out = self._run(["--version"], stdin=b"")
            self._version = parse_version(out)
        return self._version

    def recognize(self, *, page: int, png: bytes) -> OCRPage:
        s = self._settings
        tsv = self._run(
            ["stdin", "stdout", "-l", s.language, "--psm", str(s.page_segmentation_mode), "tsv"],
            stdin=png,
        )
        return OCRPage(page=page, words=parse_tsv(tsv), engine=ENGINE, engine_version=self.version)

    def _env(self) -> dict[str, str]:
        return {**os.environ, "OMP_THREAD_LIMIT": str(max(1, self._settings.threads))}

    def _run(self, args: Sequence[str], *, stdin: bytes) -> str:
        binary = shutil.which(self._settings.binary)
        if binary is None:
            raise TesseractError("tesseract binary not found")
        try:
            proc = subprocess.run(  # noqa: S603 - argv list, resolved binary, no shell
                [binary, *args],
                input=stdin,
                capture_output=True,
                env=self._env(),
                timeout=self._settings.timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise TesseractError("tesseract timed out") from exc
        if proc.returncode != 0:
            # stderr can echo recognized text in rare cases; report the code only.
            raise TesseractError(f"tesseract exited with code {proc.returncode}")
        # --version prints to stdout on 5.x and stderr on older builds.
        return (proc.stdout or proc.stderr).decode("utf-8", errors="replace")
