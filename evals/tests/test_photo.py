"""Phone captures: pinned paper, the page lands where the sheet is, nothing is mirrored."""

from __future__ import annotations

import hashlib
import io
import urllib.error
from email.message import Message
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image, ImageDraw

from faxfhir_evals.render import photo, pinned
from faxfhir_evals.render.photo import Sheet, fit_to_sheet, load_index, page_grid, photograph
from faxfhir_evals.render.pinned import Pin, PinnedDownloadError, ensure_pinned
from faxfhir_evals.render.specs import Profile


def test_index_pins_both_files_of_every_sheet() -> None:
    index = load_index()
    assert "MIT" in index["notice"]
    assert len(index["sheets"]) == 60
    for sheet in index["sheets"].values():
        for kind in photo.KINDS:
            assert len(sheet[kind]["sha256"]) == 64
            assert 0 < sheet[kind]["length"] < 3_000_000


def flat_sheet() -> Sheet:
    """An upright sheet, brighter than the table, with its grid stored as UVDoc does."""
    picture = np.full((700, 540), 40, dtype=np.float32)
    picture[50:644, 60:480] = 180
    x, y = np.meshgrid(np.linspace(60, 479, 61), np.linspace(50, 643, 89), indexing="ij")
    return Sheet(picture, page_grid(np.stack([x, y]).astype(np.float32)))


def test_the_grid_starts_top_left_and_runs_along_the_rows() -> None:
    grid = flat_sheet().grid
    assert grid.shape == (89, 61, 2)
    assert grid[0, 0].tolist() == [60, 50]
    assert grid[0, -1].tolist() == [479, 50]
    assert grid[-1, 0].tolist() == [60, 643]


def test_a_letter_page_is_fitted_to_the_sheet_width() -> None:
    fitted = fit_to_sheet(Image.new("L", (1700, 2200), 0))
    assert fitted.shape == photo.SHEET_PIXELS[::-1]
    assert fitted[0].min() == 1.0  # blank strip above, as A4 is longer than letter
    assert fitted[fitted.shape[0] // 2].max() == 0.0


@pytest.mark.parametrize("profile", [Profile.PHOTO, Profile.PHOTO_SCAN])
def test_print_lands_on_the_right_corner_of_the_sheet(profile: Profile) -> None:
    pytest.importorskip("cv2", reason="OpenCV comes with the render extra (generator image)")
    pytest.importorskip("scipy", reason="scipy comes with the render extra (generator image)")
    page = Image.new("L", (1700, 2200), 255)
    for y in range(200, 500, 20):  # lines of print, upper left only
        ImageDraw.Draw(page).rectangle((200, y, 600, y + 8), fill=0)
    result = np.asarray(photograph(page, flat_sheet(), profile, seed=1), dtype=np.float32)
    height, width = result.shape
    dark = [
        float(result[a : a + height // 5, b : b + width // 4].mean())
        for a in (height // 10, height * 6 // 10)
        for b in (width // 8, width * 6 // 10)
    ]
    assert dark[0] < min(dark[1:]) - 40
    again = np.asarray(photograph(page, flat_sheet(), profile, seed=1), dtype=np.float32)
    assert (result == again).all()


# ------------------------------------------------------------------ pinned downloads


def pin(body: bytes) -> Pin:
    return Pin(offset=0, length=len(body), sha256=hashlib.sha256(body).hexdigest())


def test_only_missing_or_damaged_files_are_fetched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pinned, "fetch_range", lambda *_: b"paper")
    (tmp_path / "good").write_bytes(b"paper")
    (tmp_path / "damaged").write_bytes(b"pap")
    pins = {tmp_path / name: pin(b"paper") for name in ("good", "damaged", "missing")}
    assert ensure_pinned("https://example.org/a.zip", pins, connections=1) == 2
    assert all(path.read_bytes() == b"paper" for path in pins)


def test_other_bytes_than_the_pinned_ones_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pinned, "fetch_range", lambda *_: b"other")
    with pytest.raises(PinnedDownloadError, match="sha256"):
        ensure_pinned("https://example.org/a.zip", {tmp_path / "x": pin(b"paper")}, connections=1)
    assert not (tmp_path / "x").exists()


def test_a_busy_server_is_waited_for_and_a_refusal_is_not(monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []
    headers = Message()
    headers["Retry-After"] = "7"
    answers: list[Any] = [
        urllib.error.HTTPError("u", 429, "busy", headers, None),
        io.BytesIO(b"paper"),
        urllib.error.HTTPError("u", 404, "gone", Message(), None),
    ]

    def answer(*_: Any, **__: Any) -> Any:
        first = answers.pop(0)
        if isinstance(first, Exception):
            raise first
        return first

    monkeypatch.setattr(pinned.urllib.request, "urlopen", answer)
    monkeypatch.setattr(pinned.time, "sleep", waits.append)
    assert pinned.fetch_range("https://example.org/a.zip", 0, 5) == b"paper"
    assert waits == [7.0]
    with pytest.raises(PinnedDownloadError, match="404"):
        pinned.fetch_range("https://example.org/a.zip", 0, 5)
