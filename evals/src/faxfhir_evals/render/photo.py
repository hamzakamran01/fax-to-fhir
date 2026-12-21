"""Phone captures: a page as a photograph of a real sheet of paper.

UVDoc (https://github.com/tanguymagne/UVDoc-Dataset, MIT) has photographs of blank
sheets that people folded, curled, crumpled or held at an angle, and the measured
position of a grid on every sheet. A page is laid onto that grid and multiplied with
the photograph, so its lines bend where the paper bends and darken in its shadows.

What is real: the paper, its shape, the light, the shadows and the perspective.
What is not: the print, the focus blur and the sensor noise, which are added here.

Two profiles, as people send them: ``photo`` keeps the table around the sheet, and
``photo_scan`` is what a phone scanning app makes of it (cut out, straightened by its
four corners, light evened out). Folds stay in both.

``uvdoc_index.json`` pins the source bytes and their sha256 (built by
``infra/scripts/build_uvdoc_index.py``). No photograph is in the repository. Scipy,
OpenCV and h5py come with the ``render`` extra and run in the generator image.
"""

from __future__ import annotations

import functools
import io
import json
import random
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray
from PIL import Image

from faxfhir_evals.render.pinned import Pin, ensure_pinned
from faxfhir_evals.render.specs import CaptureStyle, Profile

INDEX_PATH = Path(__file__).parent / "uvdoc_index.json"
SHEETS_DIR = "uvdoc"
"""Folder under the data directory that holds the downloaded ranges."""
KINDS = ("photo", "grid")

SHEET_PIXELS = (1654, 2339)
"""The sheets are A4: 210 x 297 mm at 200 dpi. A letter page is fitted to its width."""
SCALE = 2
"""The photographs show a sheet at about 100 dpi. Paper and light are smooth enough to
enlarge; the page is laid on afterwards, at about 200 dpi, as a phone would see it."""
INK_LIGHT = 0.12
"""Light that black print still reflects, relative to the paper."""
PAPER_LEVEL = 225
"""Brightness a phone's automatic exposure gives the paper."""

Gray = NDArray[np.float32]


@dataclass(frozen=True)
class Sheet:
    """One photographed sheet."""

    photo: Gray
    grid: NDArray[np.float32]
    """``(rows, columns, 2)``: x and y in the photograph, from the top left of the sheet."""


def load_index() -> dict[str, Any]:
    index: dict[str, Any] = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    return index


def _path(sheets_dir: Path, sheet: str, kind: str) -> Path:
    return sheets_dir / f"{sheet}.{kind}"


def ensure_sheets(sheets_dir: Path) -> int:
    """Download the pinned sheets that are missing. Returns how many files were fetched."""
    index = load_index()
    pins: dict[Path, Pin] = {
        _path(sheets_dir, name, kind): sheet[kind]
        for name, sheet in index["sheets"].items()
        for kind in KINDS
    }
    return ensure_pinned(index["url"], pins, connections=2)  # the server refuses more


def page_grid(stored: NDArray[np.float32]) -> NDArray[np.float32]:
    """UVDoc stores ``(x or y, column, row)``; here it is ``(row, column, x and y)``."""
    return np.transpose(stored, (2, 1, 0))


@functools.lru_cache(maxsize=4)
def load_sheet(sheets_dir: Path, name: str) -> Sheet:
    import h5py

    raw = [zlib.decompress(_path(sheets_dir, name, kind).read_bytes(), -15) for kind in KINDS]
    photo = np.asarray(Image.open(io.BytesIO(raw[0])).convert("L"), dtype=np.float32)
    with h5py.File(io.BytesIO(raw[1])) as file:
        grid = page_grid(np.asarray(file["grid2d"], dtype=np.float32))
    return Sheet(photo, grid)


def fit_to_sheet(page: Image.Image) -> Gray:
    """The page centred on a white sheet, scaled to the width, as a printer does it."""
    width, height = SHEET_PIXELS
    scaled = page.convert("L").resize(
        (width, round(page.height * width / page.width)), Image.Resampling.LANCZOS
    )
    sheet = Image.new("L", (width, height), 255)
    sheet.paste(scaled, (0, (height - scaled.height) // 2))
    return np.asarray(sheet, dtype=np.float32) / np.float32(255)


def _crop(sheet: Sheet, margin: float) -> Sheet:
    """The photograph around the sheet, with ``margin`` of its size left on every side."""
    low, high = sheet.grid.min(axis=(0, 1)), sheet.grid.max(axis=(0, 1))
    room = margin * (high - low).max()
    limit = np.array(sheet.photo.shape[::-1])
    left, top = np.maximum(np.floor(low - room), 0).astype(int)
    right, bottom = np.minimum(np.ceil(high + room), limit).astype(int)
    return Sheet(
        photo=sheet.photo[top:bottom, left:right],
        grid=sheet.grid - np.array([left, top], dtype=np.float32),
    )


def _lay_on(page: Gray, sheet: Sheet) -> Gray:
    """The photograph, enlarged, with the page printed on its sheet."""
    import cv2
    from scipy.interpolate import LinearNDInterpolator

    rows, columns = sheet.grid.shape[:2]
    down, across = np.mgrid[0:rows, 0:columns]
    on_page = np.stack(
        [across / (columns - 1) * (page.shape[1] - 1), down / (rows - 1) * (page.shape[0] - 1)],
        axis=-1,
    )
    where = LinearNDInterpolator(sheet.grid.reshape(-1, 2), on_page.reshape(-1, 2), fill_value=0)
    y, x = np.mgrid[0 : sheet.photo.shape[0], 0 : sheet.photo.shape[1]]
    size = (sheet.photo.shape[1] * SCALE, sheet.photo.shape[0] * SCALE)
    source = cv2.resize(where(x, y).astype(np.float32), size, interpolation=cv2.INTER_LINEAR)
    printed = cv2.remap(page, source[..., 0], source[..., 1], cv2.INTER_CUBIC)

    grid = (sheet.grid + 0.5) * SCALE - 0.5
    edge = np.concatenate([grid[0], grid[1:, -1], grid[-1, -2::-1], grid[-2:0:-1, 0]])
    on_paper = np.zeros(size[::-1], dtype=np.float32)
    cv2.fillPoly(on_paper, [np.round(edge).astype(np.int32)], 1.0)
    printed = np.clip(printed, 0, 1) * on_paper + (1 - on_paper)

    light = cv2.resize(sheet.photo, size, interpolation=cv2.INTER_CUBIC)
    light *= min(PAPER_LEVEL / float(np.percentile(light[on_paper > 0], 90)), 2.5)
    result: Gray = light * (INK_LIGHT + (1 - INK_LIGHT) * printed)
    return result


def _camera(picture: Gray, rng: random.Random) -> Gray:
    """Focus blur and sensor noise."""
    import cv2

    noise = np.random.default_rng(rng.randrange(2**32))
    blurred = cv2.GaussianBlur(picture, (0, 0), rng.uniform(0.6, 1.1))
    result: Gray = blurred + noise.normal(0, rng.uniform(1.5, 4.0), picture.shape)
    return np.clip(result, 0, 255).astype(np.float32)


def _scan_app(picture: Gray, sheet: Sheet) -> Gray:
    """Cut out by the four corners, straightened, light evened out."""
    import cv2

    width, height = SHEET_PIXELS
    grid = (sheet.grid + 0.5) * SCALE - 0.5
    corners = np.stack([grid[0, 0], grid[0, -1], grid[-1, -1], grid[-1, 0]]).astype(np.float32)
    target = np.array(
        [[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], dtype=np.float32
    )
    turn = cv2.getPerspectiveTransform(corners, target)
    flat = cv2.warpPerspective(picture, turn, (width, height), flags=cv2.INTER_CUBIC)
    paper = cv2.morphologyEx(flat, cv2.MORPH_CLOSE, np.ones((25, 25), np.uint8))
    paper = cv2.GaussianBlur(paper, (0, 0), 20)
    even: Gray = flat / np.maximum(paper, 1) * 245
    return even


def photograph(page: Image.Image, sheet: Sheet, profile: Profile, seed: int) -> Image.Image:
    """``page`` printed on ``sheet`` and captured with a phone. Same inputs, same output."""
    rng = random.Random(seed)
    cropped = _crop(sheet, rng.uniform(0.02, 0.07))
    picture = _camera(_lay_on(fit_to_sheet(page), cropped), rng)
    if profile is Profile.PHOTO_SCAN:
        picture = _scan_app(picture, cropped)
    return Image.fromarray(np.clip(np.rint(picture), 0, 255).astype(np.uint8))


def photograph_pages(
    pages: Sequence[Image.Image], style: CaptureStyle, profile: Profile, seeds: Sequence[int]
) -> list[Image.Image]:
    folder = Path(style.sheets_dir)
    return [
        photograph(page, load_sheet(folder, name), profile, seed)
        for page, name, seed in zip(pages, style.sheets, seeds, strict=True)
    ]
