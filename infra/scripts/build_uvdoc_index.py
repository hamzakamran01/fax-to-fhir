"""Build ``uvdoc_index.json``: which bytes of the UVDoc archive are which sheet of paper.

UVDoc (https://github.com/tanguymagne/UVDoc-Dataset, MIT) has 1,008 photographs of
blank sheets that were folded, curled, crumpled or held at an angle, with the measured
position of a 89 x 61 grid on every sheet. This script reads the directory of the
24.5 GB archive and the tags of every sheet with HTTP range requests (under 5 MB),
draws a seeded sample and pins two files of each sheet: the photograph and the grid.

Only the maintainer runs it (about 80 MB). Building the dataset needs only the index;
``faxfhir-eval dataset`` downloads the pinned ranges.

Usage: uv run python infra/scripts/build_uvdoc_index.py <cache dir> <out.json>
"""

from __future__ import annotations

import hashlib
import io
import json
import random
import struct
import sys
import urllib.request
import zipfile
import zlib
from collections import defaultdict
from pathlib import Path

from faxfhir_evals.render.pinned import fetch_range

URL = "https://igl.ethz.ch/projects/uvdoc/UVDoc_raw.zip"
SEED = "uvdoc:1"
ROOT = "UVDoc_raw/samples/"
FILES = {"photo": ("rgb", "png"), "grid": ("grid2d", "mat")}
MIX = {
    "Curved": 14,
    "Folded": 16,
    "Perspective": 8,
    "Perspective+Curved": 6,
    "Perspective+Folded": 6,
    "Curved+Folded": 3,
    "Folded+Crumpled": 5,
    "Crumpled": 2,
}
"""60 sheets. Mostly what happens to a letter; crumpled paper is kept rare."""


class Remote(io.RawIOBase):
    """The archive as a seekable file, so ``zipfile`` can read its directory."""

    def __init__(self, url: str) -> None:
        head = urllib.request.Request(url, method="HEAD")  # noqa: S310 - fixed https URL
        with urllib.request.urlopen(head, timeout=60) as response:  # noqa: S310
            self.size = int(response.headers["Content-Length"])
        self.at = 0

    def seekable(self) -> bool:
        return True

    def readable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.at

    def seek(self, offset: int, whence: int = 0) -> int:
        self.at = offset + (0, self.at, self.size)[whence]
        return self.at

    def read(self, count: int = -1) -> bytes:
        left = self.size - self.at
        count = left if count < 0 else min(count, left)
        if count == 0:
            return b""
        body = fetch_range(URL, self.at, count)
        self.at += count
        return body


def data_start(entry: zipfile.ZipInfo, header: bytes) -> int:
    name, extra = struct.unpack("<HH", header[26:30])
    return entry.header_offset + 30 + int(name) + int(extra)


def read_tags(entries: dict[str, zipfile.ZipInfo]) -> dict[str, str]:
    """Sheet name to its tags. The tag files are neighbours: one request reads them all."""
    found = [e for n, e in entries.items() if n.startswith(f"{ROOT}sample_metadata/")]
    start = min(e.header_offset for e in found)
    end = max(e.header_offset + e.compress_size for e in found) + 500
    block = fetch_range(URL, start, end - start)
    tags: dict[str, str] = {}
    for entry in found:
        header = block[entry.header_offset - start :][:30]
        at = data_start(entry, header) - start
        body = zlib.decompress(block[at : at + entry.compress_size], -15)
        info = json.loads(body)["sample_info"]
        name = entry.filename.rsplit("/", 1)[1].removesuffix(".json")
        tags[name] = "+".join(tag for tag, present in info.items() if present)
    return tags


def main(cache: Path, out: Path) -> None:
    cache.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(Remote(URL)) as archive:  # type: ignore[arg-type]
        entries = {e.filename: e for e in archive.infolist() if e.compress_size}
    tags = read_tags(entries)
    by_tag: dict[str, list[str]] = defaultdict(list)
    for name in sorted(tags):
        by_tag[tags[name]].append(name)
    rng = random.Random(SEED)  # noqa: S311 - a sample
    chosen = [name for tag, count in MIX.items() for name in rng.sample(by_tag[tag], count)]

    sheets: dict[str, dict[str, object]] = {}
    for name in sorted(chosen):
        sheet: dict[str, object] = {"tags": tags[name]}
        for kind, (folder, suffix) in FILES.items():
            entry = entries[f"{ROOT}{folder}/{name}.{suffix}"]
            if entry.compress_type != zipfile.ZIP_DEFLATED:
                raise SystemExit(f"{entry.filename} is not deflated")
            kept = cache / f"{name}.{kind}.range"
            if not kept.is_file():
                kept.write_bytes(
                    fetch_range(URL, entry.header_offset, 30 + 400 + entry.compress_size)
                )
            block = kept.read_bytes()
            offset = data_start(entry, block[:30])
            body = block[offset - entry.header_offset :][: entry.compress_size]
            if zlib.crc32(zlib.decompress(body, -15)) != entry.CRC:
                raise SystemExit(f"{entry.filename} is damaged")
            sheet[kind] = {
                "offset": offset,
                "length": entry.compress_size,
                "sha256": hashlib.sha256(body).hexdigest(),
            }
        sheets[name] = sheet
        sys.stdout.write(f"{len(sheets)} {name} {tags[name]}\n")
    index = {
        "source": "UVDoc dataset, ETH Zurich, https://github.com/tanguymagne/UVDoc-Dataset",
        "notice": "MIT License, Copyright (c) 2023 Tanguy Magne. Sheets sampled; used as paper.",
        "url": URL,
        "seed": SEED,
        "sheets": sheets,
    }
    out.write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
