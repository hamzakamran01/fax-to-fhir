"""Build ``nist_ink_index.json``: which NIST SD19 bytes hold which handwritten characters.

NIST Special Database 19 (https://doi.org/10.18434/T4H01C) has characters printed by
hand by about 3,600 people. ``by_write.zip`` keeps each writer together but has no
labels. ``by_class.zip`` has the checked label of every character and says which
writer file it came from. This script joins the two and pins a seeded sample of
writers: byte range, sha256 and label of every character.

It reads the zip directories and label files with HTTP range requests (about 280 MB,
resumable), not the 1.6 GB of archives. Only the maintainer runs it. Building the
dataset needs only the index; ``faxfhir-eval dataset`` downloads the pinned ranges.

Usage: python infra/scripts/build_nist_ink_index.py <cache dir> <out.json>
"""

from __future__ import annotations

import hashlib
import json
import random
import struct
import sys
import time
import urllib.request
import zlib
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

BASE = "https://s3.amazonaws.com/nist-srd/SD19/"
PART = 2_000_000
WRITERS = 48
SEED = "nist-ink:1"
CLASSES = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
MIN_PER_DIGIT = 4
WRONG_LABELS = {"hsf_6/f3229_48": {"d77"}}
"""A "2" labelled "3". Found by comparing all 15,230 sampled characters with other writers'
and looking at the 136 odd ones; the other 135 are unusual writing with a correct label."""


class Entry(NamedTuple):
    name: str
    offset: int
    size: int


def fetch(url: str, start: int, length: int) -> bytes:
    span = {"Range": f"bytes={start}-{start + length - 1}"}
    request = urllib.request.Request(url, headers=span)  # noqa: S310 - fixed https URL
    for attempt in range(12):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310
                body: bytes = response.read()
            if len(body) == length:
                return body
        except OSError:
            time.sleep(1 + attempt)
    raise SystemExit(f"cannot read {url} at {start}")


def directory(archive: str, cache: Path) -> list[Entry]:
    """Every file of a remote zip, from its central directory (cached in parts)."""
    url = BASE + archive
    head = urllib.request.Request(url, method="HEAD")  # noqa: S310 - fixed https URL
    with urllib.request.urlopen(head, timeout=60) as response:  # noqa: S310
        total = int(response.headers["Content-Length"])
    tail = fetch(url, total - 70_000, 70_000)
    record = tail.rindex(b"PK\x06\x06")  # zip64 end record: both archives have over 65,535 files
    size, start = struct.unpack("<QQ", tail[record + 40 : record + 56])
    folder = cache / archive
    folder.mkdir(parents=True, exist_ok=True)

    def part(position: int) -> bytes:
        path = folder / f"{position:012d}"
        length = min(PART, start + size - position)
        if not path.is_file() or path.stat().st_size != length:
            path.write_bytes(fetch(url, position, length))
        return path.read_bytes()

    with ThreadPoolExecutor(12) as pool:
        data = b"".join(pool.map(part, range(start, start + size, PART)))
    entries = []
    at = 0
    while data[at : at + 4] == b"PK\x01\x02":
        packed = struct.unpack("<I", data[at + 20 : at + 24])[0]
        name_len, extra_len, comment_len = struct.unpack("<HHH", data[at + 28 : at + 34])
        offset = struct.unpack("<I", data[at + 42 : at + 46])[0]
        entries.append(Entry(data[at + 46 : at + 46 + name_len].decode(), offset, packed))
        at += 46 + name_len + extra_len + comment_len
    return entries


def key(name: str) -> str:
    """``.../d3600_46_000107.png`` to ``d107``: the two archives pad numbers differently."""
    stem = name.rsplit("/", 1)[-1].removesuffix(".png")
    return f"{stem[0]}{int(stem.rsplit('_', 1)[-1])}"


def labels(entries: list[Entry]) -> dict[str, dict[str, str]]:
    """Writer to {character file key: character}, from the ``.mit`` files."""
    indexes = [e for e in entries if e.name.endswith(".mit") and "/hsf_" in e.name]

    def read(entry: Entry) -> tuple[str, str]:
        raw = fetch(BASE + "by_class.zip", entry.offset, 30 + len(entry.name) + 256 + entry.size)
        name_len, extra_len = struct.unpack("<HH", raw[26:30])
        body = raw[30 + name_len + extra_len :][: entry.size]
        return chr(int(entry.name.split("/")[1], 16)), zlib.decompress(body, -15).decode()

    found: dict[str, dict[str, str]] = defaultdict(dict)
    with ThreadPoolExecutor(8) as pool:
        for character, text in pool.map(read, indexes):
            for line in text.splitlines()[1:]:
                if line.strip():
                    source = line.split()[1]
                    found[source.split("/")[0]][key(source)] = character
    return found


def main() -> None:
    cache, out = Path(sys.argv[1]), Path(sys.argv[2])
    by_writer: dict[str, list[Entry]] = defaultdict(list)
    for entry in directory("by_write.zip", cache):
        if entry.name.endswith(".png"):
            by_writer["/".join(entry.name.split("/")[1:3])].append(entry)
    named = labels(directory("by_class.zip", cache))

    def usable(writer: str) -> bool:
        have = Counter(named.get(writer.split("/")[1], {}).values())
        return all(have[c] for c in CLASSES) and all(have[d] >= MIN_PER_DIGIT for d in CLASSES[:10])

    eligible = sorted(w for w in by_writer if usable(w))
    chosen = sorted(random.Random(SEED).sample(eligible, WRITERS))  # noqa: S311 - a sample
    sys.stdout.write(f"{len(eligible)} of {len(by_writer)} writers have every character\n")

    writers = {}
    for writer in chosen:
        files = by_writer[writer]
        start = min(f.offset for f in files)
        last = max(files, key=lambda f: f.offset)
        length = last.offset - start + 30 + len(last.name) + 28 + last.size
        body = fetch(BASE + "by_write.zip", start, length)
        known = {key(f.name) for f in files}
        by_character: dict[str, list[str]] = defaultdict(list)
        for name, character in named[writer.split("/")[1]].items():
            if name in known and name not in WRONG_LABELS.get(writer, ()):
                by_character[character].append(name)
        writers[writer] = {
            "offset": start,
            "length": length,
            "sha256": hashlib.sha256(body).hexdigest(),
            "characters": {c: " ".join(sorted(v)) for c, v in sorted(by_character.items())},
        }
    index = {
        "source": "NIST Special Database 19, 2nd edition, https://doi.org/10.18434/T4H01C",
        "notice": "Derived from NIST data: writers sampled, file names shortened, labels joined.",
        "url": BASE + "by_write.zip",
        "seed": SEED,
        "writers": writers,
    }
    out.write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8", newline="\n")
    megabytes = sum(f["length"] for f in writers.values()) / 1e6
    sys.stdout.write(f"{len(writers)} writers, {megabytes:.1f} MB\n")


if __name__ == "__main__":
    main()
