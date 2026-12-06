"""Download the CMS ICD-10-CM tabular order file into data/reference/ (public domain).

Usage: uv run python infra/scripts/fetch_icd10.py [fiscal_year]
Prints the path to set as FAXFHIR_ICD10_ORDER_FILE. Only the order file is kept.
"""

from __future__ import annotations

import io
import re
import sys
import urllib.request
import zipfile
from pathlib import Path

URL = "https://www.cms.gov/files/zip/{year}-code-descriptions-tabular-order.zip"
ORDER_FILE = re.compile(r"(^|/)icd10cm_order_\d{4}\.txt$", re.IGNORECASE)


def main() -> int:
    year = sys.argv[1] if len(sys.argv) > 1 else "2027"
    if not re.fullmatch(r"20\d\d", year):
        sys.stderr.write("fiscal year must look like 2027\n")
        return 2
    url = URL.format(year=year)
    with urllib.request.urlopen(url, timeout=120) as response:  # noqa: S310 - fixed https URL
        data = response.read()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = [n for n in archive.namelist() if ORDER_FILE.search(n)]
        if not names:
            sys.stderr.write("order file not found in the archive\n")
            return 1
        dest = Path("data/reference") / Path(names[0]).name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(archive.read(names[0]))
    sys.stdout.write(dest.as_posix() + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
