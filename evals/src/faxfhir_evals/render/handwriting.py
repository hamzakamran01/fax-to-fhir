"""Handwriting style for filled form fields (the generated half of the handwritten tier).

Form templates mark every filled value with the ``fill`` class. This module
returns CSS that renders those values in one of the vendored OFL handwriting
fonts, with a pen colour, size and a slight baseline tilt chosen per document.
Printed labels stay in the form's own typeface, as on a real hand-filled form.

Fonts live in ``render/fonts/<family>/`` with their OFL licence file.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from pathlib import Path

from faxfhir_evals.render.layouts import Layout

FONT_DIR = Path(__file__).parent / "fonts"


@dataclass(frozen=True)
class HandwritingFont:
    family: str
    path: str
    """Relative to :data:`FONT_DIR`."""
    size_pt: float
    """Size that gives a similar x-height across fonts."""


HANDWRITING_FONTS: tuple[HandwritingFont, ...] = (
    HandwritingFont("Caveat", "caveat/Caveat.ttf", 18.0),
    HandwritingFont("Indie Flower", "indieflower/IndieFlower-Regular.ttf", 15.0),
    HandwritingFont("Reenie Beanie", "reeniebeanie/ReenieBeanie.ttf", 20.0),
    HandwritingFont("Nothing You Could Do", "nothingyoucoulddo/NothingYouCouldDo.ttf", 14.5),
    HandwritingFont("Shadows Into Light", "shadowsintolight/ShadowsIntoLight.ttf", 16.5),
)

HANDWRITTEN_LAYOUTS: tuple[Layout, ...] = (
    Layout.BOXED_FORM,
    Layout.CHECKBOX_FORM,
    Layout.TWO_COLUMN,
    Layout.COVER_FORM_NOTES,
)
"""Layouts with fill-in fields. Letters and EHR printouts are typed, never handwritten."""

PEN_COLOURS = ("#101c4f", "#0a0a0a", "#0b2a66", "#151530")
"""Dark blue and black ballpoint, dark enough to survive the fax threshold."""


@dataclass(frozen=True)
class HandwritingStyle:
    font: HandwritingFont
    colour: str
    tilt_deg: float
    scale: float


def pick_handwriting(rng: random.Random) -> HandwritingStyle:
    return HandwritingStyle(
        font=rng.choice(HANDWRITING_FONTS),
        colour=rng.choice(PEN_COLOURS),
        tilt_deg=round(rng.uniform(-1.2, 1.2), 2),
        scale=round(rng.uniform(0.92, 1.08), 2),
    )


def font_uri(font: HandwritingFont) -> str:
    return (FONT_DIR / font.path).as_uri()


def handwriting_css(style: HandwritingStyle) -> str:
    """CSS appended to the document; only ``.fill`` elements change."""
    font = style.font
    size = round(font.size_pt * style.scale, 1)
    return (
        f'@font-face {{ font-family: "{font.family}"; src: url("{font_uri(font)}"); }}\n'
        f'.fill {{ font-family: "{font.family}", cursive; font-size: {size}pt; '
        f"color: {style.colour}; transform: rotate({style.tilt_deg}deg); "
        "transform-origin: left center; }\n"
    )
