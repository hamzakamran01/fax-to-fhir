"""Real handwriting: form values written with characters real people printed by hand.

The characters come from NIST Special Database 19 (https://doi.org/10.18434/T4H01C),
scanned at 300 dpi from forms filled in by about 3,600 people. Each document uses
one person's characters for every value, and picks among that person's samples of a
character, so repeated letters differ as they do on paper.

What is real: the shape, slant, stroke and relative size of every letter and digit.
What is not: spacing, punctuation and accents, which NIST does not have, and the dots
NIST cut off the letter i. Those are laid out and drawn here. Joined (cursive) writing
is not covered.

``nist_ink_index.json`` pins the source bytes, their sha256 and the label of every
character (built by ``infra/scripts/build_nist_ink_index.py``). No NIST image is in
the repository: :func:`ensure_ink` downloads the pinned ranges once.
"""

from __future__ import annotations

import base64
import functools
import hashlib
import html
import io
import json
import random
import re
import statistics
import struct
import unicodedata
import urllib.request
import zlib
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter

from faxfhir_evals.render.handwriting import PEN_COLOURS

INDEX_PATH = Path(__file__).parent / "nist_ink_index.json"
INK_DIR = "nist_sd19"
"""Folder under the data directory that holds the downloaded ranges."""
SCAN_DPI = 300

X_HEIGHT_LETTERS = "acemnorsuvwxz"
HANGING = {"g": 1.0, "p": 1.0, "q": 1.0, "y": 1.0, "j": 1.35}
"""Letters that go below the line: their top sits at this many x-heights above it."""
ASCENDERS = "bdfhkl"
DOTTED = "ij"
DRAWN = "-.,/():;#&'?+"
"""Punctuation NIST does not have; drawn with the writer's own stroke width."""
SPECK, DOT = 0.125, 0.02
"""Smallest separate piece that is part of a character, as a share of its ink. In the
pinned samples real strokes (the bar of a 5) start at 0.13 and stray commas end at 0.12."""
ABOVE, BELOW = 1.9, 0.8
"""Room for a word above and below its line, in capital heights. Tall letters need it."""
OVERLAP = 0.4
"""How much of that room may overlap the lines above and below on the page."""
ACCENTS = {"\u0300", "\u0301", "\u0303", "\u0308", "\u0327"}

_FILL = re.compile(
    r'(<(?P<tag>td|div|dd|span)\b[^>]*class="[^"]*\bfill\b[^"]*"[^>]*>)(?P<text>[^<]*)(</(?P=tag)>)'
)


class InkError(RuntimeError):
    """The handwriting source is missing, damaged or lacks a character."""


# ------------------------------------------------------------------ source


@functools.cache
def load_index() -> dict[str, Any]:
    index: dict[str, Any] = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    return index


def _range_path(ink_dir: Path, writer: str) -> Path:
    return ink_dir / f"{writer.replace('/', '_')}.bin"


def ensure_ink(ink_dir: Path) -> int:
    """Download the pinned writers that are missing. Returns how many were fetched."""
    index = load_index()
    ink_dir.mkdir(parents=True, exist_ok=True)

    def present(writer: str) -> bool:
        path = _range_path(ink_dir, writer)
        sha256 = index["writers"][writer]["sha256"]
        return path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == sha256

    def fetch(writer: str) -> None:
        pin = index["writers"][writer]
        span = {"Range": f"bytes={pin['offset']}-{pin['offset'] + pin['length'] - 1}"}
        request = urllib.request.Request(index["url"], headers=span)  # noqa: S310 - pinned https URL
        with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310
            body = response.read(pin["length"] + 1)
        if hashlib.sha256(body).hexdigest() != pin["sha256"]:
            raise InkError(f"{writer}: the download does not match the pinned sha256")
        _range_path(ink_dir, writer).write_bytes(body)

    missing = [writer for writer in index["writers"] if not present(writer)]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(fetch, missing))
    return len(missing)


def character_key(name: str) -> str:
    """``.../d3600_46_00107.png`` to ``d107``, the short form the index uses."""
    stem = name.rsplit("/", 1)[-1].removesuffix(".png")
    return f"{stem[0]}{int(stem.rsplit('_', 1)[-1])}"


def read_characters(body: bytes) -> dict[str, Image.Image]:
    """The images in a run of zip members (local headers only, no central directory)."""
    images: dict[str, Image.Image] = {}
    at = 0
    while body[at : at + 4] == b"PK\x03\x04":
        method = struct.unpack("<H", body[at + 8 : at + 10])[0]
        size = struct.unpack("<I", body[at + 18 : at + 22])[0]
        name_len, extra_len = struct.unpack("<HH", body[at + 26 : at + 30])
        name = body[at + 30 : at + 30 + name_len].decode()
        start = at + 30 + name_len + extra_len
        if name.endswith(".png"):
            data = body[start : start + size]
            png = zlib.decompress(data, -15) if method else data
            images[character_key(name)] = Image.open(io.BytesIO(png)).convert("L")
        at = start + size
    return images


# ------------------------------------------------------------------ one person's hand


def clean(image: Image.Image, speck: float = SPECK) -> Image.Image | None:
    """Ink as white on black, cut to its bounds, without specks from the neighbours.

    A speck is a separate piece with less than ``speck`` of the ink. Left in, it reads
    as a comma or a full stop.
    """
    width, height = image.size
    ink = {i for i, value in enumerate(image.tobytes()) if value < 128}
    total = len(ink)
    kept: list[int] = []
    while ink:
        stack = [ink.pop()]
        blob = []
        while stack:
            at = stack.pop()
            blob.append(at)
            row, column = divmod(at, width)
            for y in (row - 1, row, row + 1):
                for x in (column - 1, column, column + 1):
                    near = y * width + x
                    if 0 <= x < width and 0 <= y < height and near in ink:
                        ink.remove(near)
                        stack.append(near)
        if len(blob) >= speck * total:
            kept += blob
    if len(kept) < 20:
        return None
    canvas = bytearray(width * height)
    for at in kept:
        canvas[at] = 255
    mask = Image.frombytes("L", image.size, bytes(canvas))
    return mask.crop(mask.getbbox())


def stroke_width(glyphs: Iterable[Image.Image]) -> int:
    """Typical pen width in pixels: the median horizontal run of ink."""
    runs: list[int] = []
    for glyph in glyphs:
        data, width = glyph.tobytes(), glyph.width
        for row in range(glyph.height):
            line = data[row * width : (row + 1) * width]
            runs += [len(run) for run in line.replace(b"\xff", b"1").split(b"\0") if run]
    return max(2, round(statistics.median(runs)))


@dataclass(frozen=True)
class Hand:
    """One person's characters."""

    glyphs: Mapping[str, Sequence[Image.Image]]
    cap_height: float
    x_height: float
    stroke: int


def pieces(glyph: Image.Image) -> int:
    """Rows of ink separated by empty rows: 2 for a dotted i."""
    data, width = glyph.tobytes(), glyph.width
    inked = [any(data[y * width : (y + 1) * width]) for y in range(glyph.height)]
    return sum(now and not before for before, now in zip([False, *inked], inked, strict=False))


def dotted(glyph: Image.Image, stroke: int, x_height: float) -> Image.Image:
    """``glyph`` with its dot. NIST stored most dots apart from their letter."""
    if pieces(glyph) > 1:
        return glyph
    gap = max(3, round(0.3 * x_height))
    width = max(glyph.width, stroke + 2)
    image = Image.new("L", (width, glyph.height + gap + stroke))
    image.paste(glyph, (width - glyph.width, gap + stroke))
    data = glyph.tobytes()
    first = [x for x in range(glyph.width) if data[x]]
    left = min(width - stroke, width - glyph.width + max(0, sum(first) // len(first) - stroke // 2))
    ImageDraw.Draw(image).ellipse((left, 0, left + stroke - 1, stroke - 1), fill=255)
    return image


def make_hand(images: Mapping[str, Image.Image], characters: Mapping[str, str]) -> Hand:
    glyphs: dict[str, list[Image.Image]] = defaultdict(list)
    capitals: list[int] = []
    for character, keys in characters.items():
        for name in keys.split():
            if name not in images:
                continue
            glyph = clean(images[name], DOT if character in DOTTED else SPECK)
            if glyph is None:
                continue
            glyphs[character].append(glyph)
            if name[0] == "u":  # the form's capital alphabet, never small capitals
                capitals.append(glyph.height)
    cap_height = statistics.median(capitals)
    small = [g.height for c in X_HEIGHT_LETTERS for g in glyphs.get(c, ())]
    usable: dict[str, tuple[Image.Image, ...]] = {}
    for character, found in glyphs.items():
        # An isolated short stroke was labelled "l" as often as "i". Next to other letters
        # only a tall one is an "l", so letters with a stem must be tall.
        tall = character.isupper() or character in ASCENDERS
        typical = cap_height if tall else statistics.median(g.height for g in found)
        least = 0.8 if character in ASCENDERS else 0.65
        close = [g for g in found if least * typical <= g.height <= 1.6 * typical]
        usable[character] = tuple(close or [max(found, key=lambda g: g.height)])
    x_height = statistics.median(small)
    stroke = stroke_width(g for d in "0123456789" for g in usable.get(d, ()))
    for character in DOTTED:
        usable[character] = tuple(dotted(g, stroke, x_height) for g in usable.get(character, ()))
    return Hand(glyphs=usable, cap_height=cap_height, x_height=x_height, stroke=stroke)


@functools.lru_cache(maxsize=4)
def load_hand(ink_dir: Path, writer: str) -> Hand:
    path = _range_path(ink_dir, writer)
    if not path.is_file():
        raise InkError(f"{path} is missing: run `faxfhir-eval dataset`, which downloads it")
    pin = load_index()["writers"][writer]
    body = path.read_bytes()
    if hashlib.sha256(body).hexdigest() != pin["sha256"]:
        raise InkError(f"{path} does not match the pinned sha256: delete it and run again")
    return make_hand(read_characters(body), pin["characters"])


# ------------------------------------------------------------------ writing


def _draw(character: str, hand: Hand, rng: random.Random) -> tuple[Image.Image, float]:
    """A punctuation mark and how far its bottom is above the line."""
    cap, small, pen = hand.cap_height, hand.x_height, hand.stroke

    def strokes(width: float, height: float, lines: Sequence[Sequence[float]]) -> Image.Image:
        size = (max(pen, round(width)) + pen, max(pen, round(height)) + pen)
        image = Image.new("L", size)
        pencil = ImageDraw.Draw(image)
        for line in lines:
            points = [
                (
                    pen / 2 + x * width + rng.uniform(-1, 1),
                    pen / 2 + y * height + rng.uniform(-1, 1),
                )
                for x, y in zip(line[::2], line[1::2], strict=True)
            ]
            pencil.line(points, fill=255, width=pen, joint="curve")
            for x, y in (points[0], points[-1]):
                half = pen / 2
                pencil.ellipse((x - half, y - half, x + half, y + half), fill=255)
        return image

    match character:
        case "-":
            return strokes(0.55 * small, 0, [(0, 0, 1, 0)]), 0.45 * small
        case ".":
            return strokes(0, 0, [(0, 0, 0, 0)]), 0
        case "," | ";":
            return strokes(0.15 * small, 0.45 * small, [(1, 0, 0, 1)]), -0.35 * small
        case "'":
            return strokes(0.1 * small, 0.3 * cap, [(1, 0, 0, 1)]), 0.75 * cap
        case "/":
            return strokes(0.4 * cap, 1.1 * cap, [(1, 0, 0, 1)]), -0.05 * cap
        case "(":
            return strokes(0.25 * cap, 1.15 * cap, [(1, 0, 0.2, 0.25, 0.1, 0.65, 1, 1)]), -0.1 * cap
        case ")":
            return strokes(0.25 * cap, 1.15 * cap, [(0, 0, 0.8, 0.25, 0.9, 0.65, 0, 1)]), -0.1 * cap
        case ":":
            return strokes(0, 0.6 * small, [(0, 0, 0, 0), (0, 1, 0, 1)]), 0.1 * small
        case "+":
            return strokes(0.6 * small, 0.6 * small, [(0, 0.5, 1, 0.5), (0.5, 0, 0.5, 1)]), 0
        case "#":
            bars = [(0.35, 0, 0.2, 1), (0.8, 0, 0.65, 1), (0, 0.33, 1, 0.33), (0, 0.67, 1, 0.67)]
            return strokes(0.6 * cap, 0.9 * cap, bars), 0
        case "&":
            loop = (1, 1, 0.2, 0.25, 0.4, 0, 0.6, 0.2, 0, 0.75, 0.3, 1, 0.9, 0.6)
            return strokes(0.6 * cap, 0.9 * cap, [loop]), 0
        case "?":
            hook = (0, 0.15, 0.5, 0, 1, 0.25, 0.5, 0.55, 0.5, 0.7)
            return strokes(0.4 * cap, 0.95 * cap, [hook, (0.5, 1, 0.5, 1)]), 0
    raise InkError(f"no handwriting for character U+{ord(character):04X}")


def _accent(mark: str, glyph: Image.Image, hand: Hand) -> Image.Image:
    """``glyph`` with an accent drawn above it (a cedilla below)."""
    pen, size = hand.stroke, max(6, round(0.35 * hand.x_height))
    room = size + pen
    width = max(glyph.width, size + 2 * pen)
    left = (width - glyph.width) // 2
    image = Image.new("L", (width, glyph.height + room))
    middle = width // 2
    pencil = ImageDraw.Draw(image)
    below = mark == "\u0327"
    image.paste(glyph, (left, 0 if below else room))
    half = size // 2
    if mark == "\u0301":
        pencil.line((middle - half, size, middle + half, pen // 2), fill=255, width=pen)
    elif mark == "\u0300":
        pencil.line((middle + half, size, middle - half, pen // 2), fill=255, width=pen)
    elif mark == "\u0303":
        wave = [
            (middle - size, size),
            (middle - half, pen),
            (middle + half, size),
            (middle + size, pen),
        ]
        pencil.line(wave, fill=255, width=pen, joint="curve")
    elif mark == "\u0308":
        for x in (middle - half, middle + half):
            pencil.ellipse((x - pen // 2, pen, x + pen // 2, 2 * pen), fill=255)
    else:
        pencil.line((middle, glyph.height, middle - half, glyph.height + size), fill=255, width=pen)
    return image


def characters_needed(text: str) -> set[str]:
    """Letters and digits the text needs from the writer. Raises on anything unwritable."""
    needed = set()
    for character in unicodedata.normalize("NFD", text):
        if character.isascii() and character.isalnum():
            needed.add(character)
        elif not (character.isspace() or character in DRAWN or character in ACCENTS):
            raise InkError(f"no handwriting for character U+{ord(character):04X}")
    return needed


def write_word(word: str, hand: Hand, rng: random.Random) -> Image.Image:
    """One word on a canvas of fixed height, so words line up on a line of text."""
    above, below = round(ABOVE * hand.cap_height), round(BELOW * hand.cap_height)
    placed: list[tuple[Image.Image, float]] = []
    for character in unicodedata.normalize("NFD", word):
        if character in ACCENTS:
            glyph, bottom = placed.pop()
            marked = _accent(character, glyph, hand)
            drop = marked.height - glyph.height if character == "\u0327" else 0
            placed.append((marked, bottom - drop))
            continue
        if character in hand.glyphs:
            glyph = rng.choice(hand.glyphs[character])
            top = HANGING.get(character, 0) * hand.x_height
            bottom = min(0.0, top - glyph.height) if top else 0.0
        else:
            glyph, bottom = _draw(character, hand, rng)
        placed.append((glyph, bottom + rng.uniform(-0.04, 0.04) * hand.x_height))
    gaps = [rng.uniform(0.16, 0.34) * hand.x_height for _ in placed]
    width = round(sum(g.width for g, _ in placed) + sum(gaps)) + 2
    canvas = Image.new("L", (width, above + below))
    x = 1.0
    for (glyph, bottom), gap in zip(placed, gaps, strict=True):
        y = above - round(bottom) - glyph.height
        canvas.paste(255, (round(x), y), glyph)
        x += glyph.width + gap
    return canvas.filter(ImageFilter.GaussianBlur(0.6))


# ------------------------------------------------------------------ documents


@dataclass(frozen=True)
class InkStyle:
    """Who fills in a document, with which pen and how large."""

    writer: str
    colour: str
    cap_height_mm: float
    ink_dir: str


def pick_ink(text: str, rng: random.Random, ink_dir: str, skip: Iterable[str] = ()) -> InkStyle:
    """A random writer, not in ``skip``, whose samples cover every character of ``text``."""
    needed = characters_needed(text)
    writers = sorted(load_index()["writers"].items())
    rng.shuffle(writers)
    used = set(skip)
    for writer, pin in writers:
        if writer not in used and needed <= pin["characters"].keys():
            return InkStyle(
                writer=writer,
                colour=rng.choice(PEN_COLOURS),
                cap_height_mm=round(rng.uniform(3.2, 3.9), 2),
                ink_dir=ink_dir,
            )
    raise InkError("no unused writer has every character of this document")


def fill_text(page: str) -> str:
    """Everything written by hand on a page."""
    return " ".join(html.unescape(match["text"]) for match in _FILL.finditer(page))


def ink_html(page: str, style: InkStyle, hand: Hand, rng: random.Random) -> str:
    """Replace the text of every ``fill`` element with that person's handwriting."""
    scale = style.cap_height_mm / hand.cap_height
    red, green, blue = (int(style.colour[i : i + 2], 16) for i in (1, 3, 5))

    def image(word: str) -> str:
        mask = write_word(word, hand, rng)
        room = round(OVERLAP * style.cap_height_mm, 2)
        gap = rng.uniform(0.45, 0.8) * style.cap_height_mm
        pen = Image.new("RGBA", mask.size, (red, green, blue, 0))
        pen.putalpha(mask)
        out = io.BytesIO()
        pen.save(out, "PNG")
        data = base64.b64encode(out.getvalue()).decode()
        return (
            f'<img alt="" src="data:image/png;base64,{data}" '
            f'style="height: {mask.height * scale:.2f}mm; vertical-align: middle; '
            f'margin: -{room}mm {gap:.2f}mm -{room}mm 0">'
        )

    def replace(match: re.Match[str]) -> str:
        words = html.unescape(match["text"]).split()
        return match[1] + " ".join(image(word) for word in words) + match[4]

    return _FILL.sub(replace, page)
