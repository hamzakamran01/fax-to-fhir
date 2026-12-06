"""Synthetic page images for tests: rows of dark bars that look like lines of text."""

from __future__ import annotations

import io
import random

from PIL import Image, ImageDraw, ImageFilter


def text_page(width: int = 1700, height: int = 2200, *, seed: int = 1) -> Image.Image:
    rng = random.Random(seed)
    page = Image.new("L", (width, height), 255)
    draw = ImageDraw.Draw(page)
    y = 150
    while y < height - 150:
        x = 120
        while x < width - 200:
            word = rng.randint(30, 140)
            draw.rectangle([x, y, x + word, y + 22], fill=20)
            x += word + rng.randint(15, 30)
        y += rng.choice((50, 55, 60))
    return page


def blurred(image: Image.Image, radius: float = 6) -> Image.Image:
    return image.filter(ImageFilter.GaussianBlur(radius))


def faded(image: Image.Image) -> Image.Image:
    return image.point(lambda v: 150 + v * 105 // 255)


def as_pdf(*pages: Image.Image) -> bytes:
    buffer = io.BytesIO()
    first, *rest = [p.convert("RGB") for p in pages]
    first.save(buffer, format="PDF", save_all=True, append_images=rest, resolution=200)
    return buffer.getvalue()


def as_tiff(*pages: Image.Image) -> bytes:
    buffer = io.BytesIO()
    first, *rest = pages
    first.save(buffer, format="TIFF", save_all=True, append_images=rest, compression="tiff_lzw")
    return buffer.getvalue()
