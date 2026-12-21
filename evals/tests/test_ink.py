"""Real handwriting: pinned source, one writer per document, nothing written wrongly."""

from __future__ import annotations

import hashlib
import io
import random
import zipfile
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from faxfhir_evals.render import ink, pinned
from faxfhir_evals.render.ink import (
    Hand,
    InkError,
    InkStyle,
    characters_needed,
    clean,
    ink_html,
    load_index,
    make_hand,
    pick_ink,
    read_characters,
    write_word,
)
from faxfhir_evals.render.pinned import PinnedDownloadError

ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
STYLE = InkStyle(writer="hsf_0/f0000_00", colour="#101c4f", cap_height_mm=3.5, ink_dir="unused")


def box(width: int, height: int) -> Image.Image:
    """A character the way NIST stores it: black ink centred on a white 128 px square."""
    image = Image.new("L", (128, 128), 255)
    left, top = (128 - width) // 2, (128 - height) // 2
    ImageDraw.Draw(image).rectangle((left, top, left + width - 1, top + height - 1), fill=0)
    return image


@pytest.fixture(scope="module")
def hand() -> Hand:
    images: dict[str, Image.Image] = {}
    characters: dict[str, str] = {}
    for number, character in enumerate(ALPHABET):
        kind = "d" if character.isdigit() else "u" if character.isupper() else "l"
        height = 24 if character in ink.X_HEIGHT_LETTERS else 40
        images[f"{kind}{number}"] = box(10 + number % 5, height)
        characters[character] = f"{kind}{number}"
    return make_hand(images, characters)


def test_index_pins_every_writer_and_character() -> None:
    writers = load_index()["writers"]
    assert len(writers) >= ink_documents_need()
    for pin in writers.values():
        assert len(pin["sha256"]) == 64
        assert pin["characters"].keys() == set(ALPHABET)
        assert 0 < pin["length"] < 1_000_000


def ink_documents_need() -> int:
    from faxfhir_evals.render.tiers import INK_COUNT

    return INK_COUNT


def test_characters_are_read_from_a_run_of_zip_members() -> None:
    png = io.BytesIO()
    box(8, 40).save(png, "PNG")
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as target:
        target.writestr("by_write/hsf_0/f0000_00/", b"")
        target.writestr("by_write/hsf_0/f0000_00/d0000_00/d0000_00_00107.png", png.getvalue())
    images = read_characters(archive.getvalue())
    assert list(images) == ["d107"]
    assert images["d107"].size == (128, 128)


def test_clean_drops_specks_and_empty_images() -> None:
    image = box(12, 40)
    image.putpixel((3, 3), 0)
    cleaned = clean(image)
    assert cleaned is not None
    assert cleaned.size == (12, 40)
    assert clean(Image.new("L", (128, 128), 255)) is None


def test_small_capitals_are_not_used_as_capitals() -> None:
    images = {"u1": box(20, 40), "c1": box(12, 20), "l1": box(10, 22), "d1": box(5, 38)}
    hand = make_hand(images, {"N": "c1 u1", "n": "l1", "1": "d1"})
    assert [g.height for g in hand.glyphs["N"]] == [40]


def test_a_short_stroke_is_never_an_l() -> None:
    images = {"u1": box(20, 40), "l1": box(6, 22), "l2": box(6, 38), "l3": box(10, 22)}
    images["d1"] = box(5, 38)
    hand = make_hand(images, {"N": "u1", "l": "l1 l2", "n": "l3", "1": "d1"})
    assert [g.height for g in hand.glyphs["l"]] == [38]


def test_a_missing_dot_is_put_back_once() -> None:
    stem = clean(box(6, 22))
    assert stem is not None
    with_dot = ink.dotted(stem, 5, 22)
    assert (ink.pieces(stem), ink.pieces(with_dot)) == (1, 2)
    assert ink.dotted(with_dot, 5, 22) is with_dot


def test_words_share_one_height_and_letters_hang_below_the_line(hand: Hand) -> None:
    rng = random.Random(1)
    short, tall = write_word("no", hand, rng), write_word("pH7,", hand, rng)
    assert short.height == tall.height
    assert tall.getbbox()[3] > short.getbbox()[3] + 5  # type: ignore[index]


def test_accents_and_punctuation_are_drawn(hand: Hand) -> None:
    plain = write_word("Maria", hand, random.Random(2))
    accented = write_word("Mar\u00eda", hand, random.Random(2))
    assert accented.tobytes() != plain.tobytes()
    for mark in ink.DRAWN:
        assert write_word(mark, hand, random.Random(3)).getbbox() is not None


def test_unknown_characters_are_refused_not_skipped(hand: Hand) -> None:
    assert characters_needed("Mar\u00eda, 7-B") == {"M", "a", "r", "i", "7", "B"}
    with pytest.raises(InkError, match="U\\+20AC"):
        characters_needed("5 \u20ac")
    with pytest.raises(InkError):
        write_word("\u20ac", hand, random.Random(1))


def test_only_filled_values_become_handwriting(hand: Hand) -> None:
    page = (
        '<div class="label">Member ID</div><div class="value fill">A1 &amp; B2</div>'
        '<td class="v fill"></td><p>printed</p>'
    )
    written = ink_html(page, STYLE, hand, random.Random(4))
    assert written.count("<img") == 3  # one image per word
    assert ">A1" not in written
    assert "&amp;" not in written
    assert "Member ID" in written
    assert "printed" in written
    assert written == ink_html(page, STYLE, hand, random.Random(4))


def test_a_writer_is_used_once() -> None:
    first = pick_ink("Ann 12", random.Random(5), "d")
    assert first == pick_ink("Ann 12", random.Random(5), "d")
    assert pick_ink("Ann 12", random.Random(5), "d", [first.writer]).writer != first.writer
    with pytest.raises(InkError, match="no unused writer"):
        pick_ink("Ann 12", random.Random(5), "d", load_index()["writers"])


def test_a_damaged_download_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pin = {"offset": 0, "length": 4, "sha256": hashlib.sha256(b"good").hexdigest()}
    index = {"url": "https://example.test/x.zip", "writers": {"hsf_0/f1": pin}}
    monkeypatch.setattr(ink, "load_index", lambda: index)
    monkeypatch.setattr(pinned, "fetch_range", lambda *_: b"evil")
    with pytest.raises(PinnedDownloadError, match="sha256"):
        ink.ensure_ink(tmp_path)
    monkeypatch.setattr(pinned, "fetch_range", lambda *_: b"good")
    assert ink.ensure_ink(tmp_path) == 1
    assert ink.ensure_ink(tmp_path) == 0  # already there
