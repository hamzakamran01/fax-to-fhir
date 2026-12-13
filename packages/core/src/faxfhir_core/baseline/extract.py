"""Rule-based referral extraction: a :class:`ReferralDraft` from OCR words, no model.

Each field has the labels it is printed under. A label is found on the page,
the value next to or under it is read (:mod:`faxfhir_core.baseline.layout`),
then parsed into the field's type. Fields printed in both the patient and
provider sections (name, phone, fax, address) take the occurrence nearer the
patient's date of birth or the provider's NPI. Referral letters, which have
few labels, fall back to sentence patterns ("Reason for referral: ...").

The draft goes through the same evidence checks as a model's draft
(:func:`faxfhir_core.extraction_draft.draft_to_result`): every value quotes the
OCR text it came from, so grounding gives it the OCR box.

This is a baseline. It knows the label vocabulary of common referral forms; it
does not understand a page. Anything it cannot read stays empty for a person.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from faxfhir_core.baseline.layout import (
    LabelHit,
    LabelSpec,
    PageReader,
    ValueRead,
    find_labels,
    nearest,
    spec,
)
from faxfhir_core.extraction_draft import (
    AddressDraft,
    BoxDraft,
    CoverageDraft,
    FieldDraft,
    PatientDraft,
    ReferralDraft,
    ReferralDraftSection,
    ReferrerDraft,
)
from faxfhir_core.ocr_layout import TextLine, lines_from_ocr
from faxfhir_core.providers import OCRPage
from faxfhir_core.validators.npi import is_valid_npi

LABELED = 0.85
"""Confidence factor for a value read next to its label (times mean OCR confidence)."""
PATTERN = 0.7
"""Confidence factor for a value found by a sentence pattern."""
LONE_DATE = 0.45
"""Confidence of a birth date found without its label: low, so review highlights it."""

LABELS: dict[str, tuple[str, ...]] = {
    "given_name": ("First name",),
    "family_name": ("Last name",),
    "full_name": ("Patient name", "Name", "RE", "Patient"),
    "birth_date": ("Date of birth", "DOB", "Birth date"),
    "sex": ("Sex", "Gender"),
    "patient_phone": ("Home phone", "Patient phone", "Phone"),
    "address": ("Street address", "Home address", "Address"),
    "city": ("City",),
    "state": ("State",),
    "postal_code": ("ZIP", "ZIP code"),
    "city_line": ("City, state, ZIP", "City / State / ZIP", "City state ZIP"),
    "payer": ("Insurance carrier", "Primary payer", "Carrier", "Payer", "Plan", "Insurance"),
    "member_id": ("Member ID", "Subscriber ID", "ID #", "Member #", "Policy #"),
    "group": ("Group #", "Group number", "Group no.", "Group"),
    "specialty": ("Referred to (specialty)", "Specialty requested", "Specialty"),
    "service": ("Service requested", "Service"),
    "reason": ("Reason for referral", "Clinical reason", "Reason / diagnosis", "Reason"),
    "icd10": ("Diagnosis (ICD-10)", "ICD-10 code(s)", "ICD-10", "Diagnoses"),
    "priority": ("Priority",),
    "urgency": ("Urgency",),
    "referrer_name": ("Provider name", "Referring provider", "Provider", "Name"),
    "npi": ("NPI",),
    "practice": ("Practice",),
    "referrer_phone": ("Office phone", "Phone"),
    "referrer_fax": ("Office fax", "Fax"),
}
"""Field key to its labels, most specific first. Several keys share a label
("Name", "Phone"); section anchors decide which occurrence is whose."""

PATIENT_SIDE = frozenset({"full_name", "patient_phone", "address"})
REFERRER_SIDE = frozenset({"referrer_name", "referrer_phone", "referrer_fax"})


def _specs() -> list[LabelSpec]:
    seen: set[tuple[str, ...]] = set()
    specs: list[LabelSpec] = []
    for phrases in LABELS.values():
        for phrase in phrases:
            s = spec(phrase, phrase)
            if s.tokens not in seen:
                seen.add(s.tokens)
                specs.append(s)
    return specs


SPECS = _specs()


# --------------------------------------------------------------------------- parsing

_PHONE = re.compile(r"\(?\b(\d{3})\)?[\s.-]*(\d{3})[\s.-]*(\d{4})\b")
_ICD = re.compile(r"\b([A-TV-Z][0-9OIl][0-9A-Z](?:\.[0-9A-Z]{1,4})?)\b")
_DATE_TOKEN = re.compile(
    r"\b\d{4}-\d{1,2}-\d{1,2}\b|\b\d{1,2}/\d{1,2}/\d{4}\b|\b[A-Z][a-z]{2}\.? \d{1,2}, ?\d{4}\b"
)
_ZIP = re.compile(r"\b(\d{5})(?:-\d{4})?\b")
_CITY_LINE = re.compile(r"^(?P<city>[A-Za-z .'-]+?),?\s+(?P<state>[A-Z]{2})\.?\s+(?P<zip>\d{5})")
_MONTHS = {
    m: i
    for i, m in enumerate(
        ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"),
        start=1,
    )
}
_CHECK_MARK = re.compile(r"^(?:\[?[xX\u00d7\u2612\u2713\u2714]\]?|\[x\])$")
_PRIORITIES = {"routine": "routine", "urgent": "urgent", "stat": "stat", "asap": None}


_DIGIT_SWAPS = str.maketrans("OoIlSB", "001158")


def _digits_fixed(text: str) -> str:
    """OCR's usual letter-for-digit swaps, for fields that are all digits."""
    return text.translate(_DIGIT_SWAPS)


def parse_date(text: str) -> dt.date | None:
    t = _digits_fixed(text.strip()) if re.search(r"\d", text) else text.strip()
    if m := re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", t):
        y, mo, d = int(m[1]), int(m[2]), int(m[3])
    elif m := re.search(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", t):
        mo, d, y = int(m[1]), int(m[2]), int(m[3])
    elif m := re.search(r"([A-Za-z]{3})[a-z]*\.?\s*(\d{1,2}),?\s*(\d{4})", text):
        month = _MONTHS.get(m[1].lower())
        if month is None:
            return None
        mo, d, y = month, int(m[2]), int(m[3])
    else:
        return None
    try:
        return dt.date(y, mo, d)
    except ValueError:
        return None


def parse_sex(text: str) -> str | None:
    t = text.strip().lower()
    if not t:
        return None
    for word, value in (
        ("female", "female"),
        ("male", "male"),
        ("other", "other"),
        ("unknown", "unknown"),
    ):
        if t.startswith(word):
            return value
    return (
        {"f": "female", "m": "male", "x": "other", "u": "unknown"}.get(t[0])
        if len(t) <= 2
        else None
    )


def parse_phone(text: str) -> str | None:
    m = _PHONE.search(_digits_fixed(text))
    return f"({m[1]}) {m[2]}-{m[3]}" if m else None


_ICD_COMMA = re.compile(r"\b([A-TV-Z][0-9OIl][0-9A-Z])[,.]{1,2}([0-9A-Z])")


def parse_icd(text: str) -> list[str]:
    """ICD-10-CM codes; OCR's comma for the dot ("M25,511") is read as a dot."""
    codes: list[str] = []
    for m in _ICD.finditer(_ICD_COMMA.sub(r"\1.\2", text.upper())):
        code = m[1]
        code = code[0] + _digits_fixed(code[1:3]) + code[3:]
        if code not in codes:
            codes.append(code)
    return codes


def parse_npi(text: str) -> str | None:
    digits = re.sub(r"\D", "", _digits_fixed(text))
    candidates = [digits[i : i + 10] for i in range(0, max(1, len(digits) - 9))]
    for c in candidates:
        if len(c) == 10 and is_valid_npi(c):
            return c
    return digits[:10] if len(digits) == 10 else None


def split_name(text: str) -> tuple[str | None, str | None]:
    """(given, family) from "Family, Given" or "Given [Middle] Family"."""
    t = re.sub(r"\s+", " ", text).strip(" ,.;:")
    if not t:
        return None, None
    if "," in t:
        family, _, given = t.partition(",")
        given_first = given.strip().split(" ")[0] if given.strip() else None
        return given_first, family.strip() or None
    parts = t.split(" ")
    if len(parts) == 1:
        return None, parts[0]
    return parts[0], parts[-1]


# --------------------------------------------------------------------------- drafts


def _empty() -> FieldDraft:
    return FieldDraft(value=None, confidence=0.0, page=None, raw_text=None, bbox=None)


def _box(box: tuple[float, float, float, float]) -> BoxDraft:
    return BoxDraft(x0=box[0], y0=box[1], x1=box[2], y1=box[3])


@dataclass(slots=True)
class _Found:
    value: str
    raw: str
    page: int
    confidence: float
    box: tuple[float, float, float, float] | None = None

    def draft(self) -> FieldDraft:
        return FieldDraft(
            value=self.value,
            confidence=round(min(max(self.confidence, 0.0), 1.0), 4),
            page=self.page,
            raw_text=self.raw,
            bbox=_box(self.box) if self.box else None,
        )


def _from_read(read: ValueRead, value: str, raw: str | None = None) -> _Found:
    return _Found(
        value=value,
        raw=raw if raw is not None else read.text,
        page=read.page,
        confidence=LABELED * read.ocr_confidence,
        box=read.box if raw is None else None,
    )


@dataclass(slots=True)
class _Page:
    number: int
    lines: list[TextLine]
    reader: PageReader
    reading_order: str
    """Words in the OCR engine's order; keeps label and value together where
    line grouping merges two rows (a small header beside a tall title)."""
    hits: dict[str, list[LabelHit]] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return " ".join(line.text for line in self.lines)

    def anchors(self) -> dict[str, LabelHit | None]:
        def first(key: str) -> LabelHit | None:
            found = self.hits.get(key, [])
            return found[0] if found else None

        return {
            "patient": first("birth_date") or first("sex"),
            "referrer": first("npi") or first("practice"),
        }


def _page(ocr: OCRPage) -> _Page:
    lines = lines_from_ocr([ocr])
    hits = find_labels(lines, SPECS)
    page = _Page(ocr.page, lines, PageReader(lines, hits), " ".join(w.text for w in ocr.words))
    by_phrase: dict[tuple[str, ...], list[LabelHit]] = {}
    for hit in hits:
        by_phrase.setdefault(spec(hit.key, hit.key).tokens, []).append(hit)
    for key, phrases in LABELS.items():
        for phrase in phrases:
            page.hits.setdefault(key, []).extend(by_phrase.get(spec(phrase, phrase).tokens, []))
    return page


class _Extractor:
    def __init__(self, pages: Sequence[OCRPage]) -> None:
        parsed = [_page(p) for p in pages if p.words]
        # The page with the most labeled fields is the form; read it first.
        self.pages = sorted(parsed, key=lambda p: -sum(1 for v in p.hits.values() if v))

    # -- label reads -----------------------------------------------------------

    def _hits(self, page: _Page, key: str) -> list[LabelHit]:
        hits = page.hits.get(key, [])
        anchors = page.anchors()
        if key in PATIENT_SIDE:
            return nearest(hits, anchors, "patient")
        if key in REFERRER_SIDE:
            return nearest(hits, anchors, "referrer")
        return hits

    def labeled(
        self,
        key: str,
        parse: Callable[[str], str | None] | None = None,
        *,
        max_lines: int = 1,
        exclude: frozenset[str] = frozenset(),
    ) -> _Found | None:
        for page in self.pages:
            for hit in self._hits(page, key):
                read = page.reader.value(hit, max_lines=max_lines)
                if read is None:
                    continue
                text = read.text.strip(" :;,.")
                if not text:
                    continue
                value = parse(text) if parse else text
                if value and value not in exclude:
                    return _from_read(read, value)
        return None

    def read_for(self, key: str) -> tuple[_Page, ValueRead] | None:
        for page in self.pages:
            for hit in self._hits(page, key):
                read = page.reader.value(hit)
                if read is not None and read.text.strip(" :;,."):
                    return page, read
        return None

    # -- sentence patterns (letters) -------------------------------------------

    def pattern(
        self, regex: re.Pattern[str], group: str = "v", *, reading_order: bool = False
    ) -> _Found | None:
        for page in self.pages:
            m = regex.search(page.reading_order if reading_order else page.text)
            if m and m[group] and m[group].strip():
                raw = m[group].strip(" ,.;:")
                return _Found(value=raw, raw=raw, page=page.number, confidence=PATTERN * 0.9)
        return None

    def lone_birth_date(self) -> _Found | None:
        """The one plausible birth date on the form when its label was lost.

        Dates within a month of the newest date on the page (form, order or
        sent date) are not birth dates. Only an unambiguous single candidate
        counts, and with low confidence, so it goes to review highlighted.
        """
        if not self.pages:
            return None
        page = self.pages[0]
        found: list[tuple[dt.date, str]] = []
        for line in page.lines:
            for m in _DATE_TOKEN.finditer(line.text):
                d = parse_date(m[0])
                if d is not None:
                    found.append((d, m[0]))
        if not found:
            return None
        newest = max(d for d, _ in found)
        candidates = {
            d: raw for d, raw in found if EARLIEST_BIRTH <= d <= newest - dt.timedelta(days=31)
        }
        if len(candidates) != 1:
            return None
        ((d, raw),) = candidates.items()
        return _Found(d.isoformat(), raw, page.number, LONE_DATE)

    def checked_option(self, options: Sequence[str]) -> _Found | None:
        """A checkbox list: the option right after a check mark ("x] Urgent")."""
        wanted = {o.lower(): o for o in options}
        for page in self.pages:
            for line in page.lines:
                words = line.words
                for i in range(len(words) - 1):
                    if _CHECK_MARK.match(words[i].text.strip()):
                        nxt = words[i + 1].text.strip(" ,.;:")
                        if nxt.lower() in wanted:
                            return _Found(
                                value=wanted[nxt.lower()],
                                raw=nxt,
                                page=page.number,
                                confidence=LABELED * words[i + 1].confidence,
                            )
        return None


_RE_REASON = re.compile(r"Reason for referral:\s*(?P<v>.+?)(?:\s*\(ICD-?10\b|\.\s)", re.I)
_RE_PHONE = re.compile(r"reached at (?P<v>\(?\d{3}\)?[\s.-]*\d{3}[\s.-]*\d{4})", re.I)
_RE_ADDRESS = re.compile(
    r"Home address:\s*(?P<v>[^,]+),\s*(?P<city>[^,]+),\s*(?P<state>[A-Z]{2})\s+(?P<zip>\d{5})", re.I
)
_RE_INSURANCE = re.compile(
    r"Insurance:\s*(?P<v>[^,]+),\s*member ID\s*(?P<member>[A-Z0-9-]+)"
    r"(?:,\s*group\s*(?P<group>[A-Z0-9-]+))?",
    re.I,
)
_RE_SPECIALTY = re.compile(r"to your (?P<v>[A-Za-z ]+?) service for (?P<service>[^.]+)\.", re.I)
_RE_SIGNATURE = re.compile(
    r"Sincerely,?\s*(?P<v>.+?)\s+NPI\s*(?P<npi>\d{10})\s+(?P<practice>.+?)$", re.I
)
_RE_LETTERHEAD = re.compile(
    r"Phone\s*(?P<v>\(?\d{3}\)?\s*\d{3}-\d{4})\s*[|·.-]?\s*Fax\s*(?P<fax>\(?\d{3}\)?\s*\d{3}-\d{4})",
    re.I,
)
_RE_NPI = re.compile(r"\bNPI\s*[:#]?\s*(?P<v>\d{10})\b", re.I)


EARLIEST_BIRTH = dt.date(1900, 1, 1)


def _birth_date(text: str) -> str | None:
    """ISO date when the text holds a plausible birth date (not in the future)."""
    d = parse_date(text)
    if d is None or not EARLIEST_BIRTH <= d <= dt.datetime.now(dt.UTC).date():
        return None
    return d.isoformat()


_RE_PRIORITY = re.compile(r"\bPriority:?\s*(?P<v>routine|urgent|stat)\b", re.I)


def _priority(text: str) -> str | None:
    word = text.strip().split(" ")[0].strip(" :;,.").lower() if text.strip() else ""
    return _PRIORITIES.get(word)


def _plain(found: _Found | None) -> FieldDraft:
    return found.draft() if found else _empty()


def _typed(found: _Found | None, parse: Callable[[str], str | None]) -> FieldDraft:
    if found is None:
        return _empty()
    value = parse(found.value)
    if value is None:
        return _empty()
    found.value = value
    return found.draft()


def _part(found: _Found, value: str | None, raw: str | None = None) -> FieldDraft:
    if not value:
        return _empty()
    return _Found(
        value=value, raw=raw or value, page=found.page, confidence=found.confidence
    ).draft()


def extract_referral(pages: Sequence[OCRPage]) -> ReferralDraft:
    """A draft for one referral segment, from its pages' OCR words."""
    x = _Extractor(pages)

    # Patient name: split boxes first, then a full name.
    given = x.labeled("given_name")
    family = x.labeled("family_name")
    given_draft, family_draft = _plain(given), _plain(family)
    if given is None and family is None:
        full = x.labeled("full_name")
        if full is not None:
            g, f = split_name(full.value)
            given_draft, family_draft = _part(full, g), _part(full, f)

    birth = x.labeled("birth_date", _birth_date) or x.lone_birth_date()
    sex = x.labeled("sex", parse_sex)

    # Address: labeled parts, else a "City, ST 12345" line, else a letter sentence.
    line = x.labeled("address")
    city, state, postal = (
        x.labeled("city"),
        x.labeled("state"),
        x.labeled("postal_code", lambda t: m[1] if (m := _ZIP.search(t)) else None),
    )
    city_d, state_d, postal_d = _plain(city), _plain(state), _plain(postal)
    city_line = x.labeled("city_line")
    if city_line is None and line is not None and city is None:
        read = x.read_for("address")
        if read is not None:
            below = read[0].reader.line_below(read[1])
            if below:
                text = " ".join(w.text for w in below)
                if _CITY_LINE.match(text):
                    city_line = _Found(text, text, read[1].page, LABELED * 0.9)
    if city_line is not None and (m := _CITY_LINE.match(city_line.value)):
        city_d = _part(city_line, m["city"].strip())
        state_d = _part(city_line, m["state"])
        postal_d = _part(city_line, m["zip"])
    line_d = _plain(line)
    if (m2 := _first(x, _RE_ADDRESS)) is not None:
        found, match = m2
        line_d = _part(found, match["v"].strip())
        city_d, state_d, postal_d = (
            _part(found, match["city"].strip()),
            _part(found, match["state"]),
            _part(found, match["zip"]),
        )

    # Coverage.
    payer = x.labeled("payer")
    member = x.labeled("member_id", lambda t: t.split(" ")[0] if t else None)
    group = x.labeled("group", lambda t: t.split(" ")[0] if t else None)
    payer_d, member_d, group_d = _plain(payer), _plain(member), _plain(group)
    if payer is not None and payer.value.lower().startswith(("(none", "none", "self")):
        payer_d = _empty()
    if (m3 := _first(x, _RE_INSURANCE)) is not None:
        found, match = m3
        payer_d = _part(found, match["v"].strip())
        member_d = _part(found, match["member"])
        group_d = _part(found, match["group"]) if match["group"] else _empty()

    # Referrer.
    referrer = x.labeled("referrer_name")
    npi = x.labeled("npi", parse_npi) or x.pattern(_RE_NPI)
    practice = x.labeled("practice")
    r_phone = x.labeled("referrer_phone", parse_phone)
    r_fax = x.labeled("referrer_fax", parse_phone)
    referrer_d, practice_d = _plain(referrer), _plain(practice)
    if referrer is None and (m4 := _first(x, _RE_SIGNATURE)) is not None:
        found, match = m4
        referrer_d = _part(found, match["v"].strip())
        practice_d = _part(found, match["practice"].strip())
    r_phone_d, r_fax_d = _typed(r_phone, parse_phone), _typed(r_fax, parse_phone)
    if (r_phone is None or r_fax is None) and (m5 := _first(x, _RE_LETTERHEAD)) is not None:
        found, match = m5
        if r_phone is None:
            r_phone_d = _part(found, parse_phone(match["v"]), match["v"])
        if r_fax is None:
            r_fax_d = _part(found, parse_phone(match["fax"]), match["fax"])

    # Patient phone: a letter sentence first, else a label; never the practice's numbers.
    practice_numbers = frozenset(v for d in (r_phone_d, r_fax_d) if isinstance(v := d.value, str))
    phone = x.pattern(_RE_PHONE) or x.labeled(
        "patient_phone", parse_phone, exclude=practice_numbers
    )
    phone_draft = _typed(phone, parse_phone) if phone else _empty()

    # Referral.
    # A checked box beats a label: on a checkbox form the label heads the whole list.
    specialty = x.checked_option(SPECIALTIES) or x.labeled("specialty")
    service = x.labeled("service")
    specialty_d, service_d = _plain(specialty), _plain(service)
    if specialty is None and (m6 := _first(x, _RE_SPECIALTY)) is not None:
        found, match = m6
        specialty_d = _part(found, match["v"].strip())
        if service is None:
            service_d = _part(
                found, match["service"].strip().capitalize(), match["service"].strip()
            )
    reason = x.labeled("reason", max_lines=2) or x.pattern(_RE_REASON)
    reason_d = _plain(reason)
    icd_found = x.labeled("icd10")
    icd_source = icd_found or x.pattern(re.compile(r"ICD-?10\s*(?P<v>[A-Z][0-9A-Z.]{2,7})", re.I))
    icd_drafts: list[FieldDraft] = []
    if icd_source is not None:
        for code in parse_icd(icd_source.value):
            raw = next(
                (t for t in re.split(r"[\s,;]+", icd_source.raw) if parse_icd(t) == [code]), code
            )
            icd_drafts.append(_part(icd_source, code, raw))
    priority = x.labeled("priority", _priority)
    if priority is None and (by_order := x.pattern(_RE_PRIORITY, reading_order=True)) is not None:
        by_order.value = by_order.value.lower()
        priority = by_order
    if priority is None:
        checked = x.checked_option(("Routine", "Urgent", "STAT"))
        if checked is not None:
            checked.value = checked.value.lower()
            priority = checked

    return ReferralDraft(
        patient=PatientDraft(
            given_name=given_draft,
            family_name=family_draft,
            birth_date=_plain(birth),
            sex=_plain(sex),
            phone=phone_draft,
            address=AddressDraft(line=line_d, city=city_d, state=state_d, postal_code=postal_d),
        ),
        coverage=CoverageDraft(payer_name=payer_d, member_id=member_d, group_number=group_d),
        referrer=ReferrerDraft(
            name=referrer_d,
            npi=_plain(npi),
            practice=practice_d,
            phone=r_phone_d,
            fax=r_fax_d,
        ),
        referral=ReferralDraftSection(
            specialty=specialty_d,
            service=service_d,
            reason_text=reason_d,
            reason_icd10=icd_drafts,
            priority=_plain(priority),
        ),
    )


def _first(x: _Extractor, regex: re.Pattern[str]) -> tuple[_Found, re.Match[str]] | None:
    for page in x.pages:
        m = regex.search(page.text)
        if m:
            raw = m["v"].strip()
            return _Found(raw, raw, page.number, PATTERN * 0.9), m
    return None


SPECIALTIES: tuple[str, ...] = (
    "Allergy",
    "Cardiology",
    "Dermatology",
    "Endocrinology",
    "Gastroenterology",
    "Hematology",
    "Nephrology",
    "Neurology",
    "Oncology",
    "Ophthalmology",
    "Orthopedics",
    "Otolaryngology",
    "Pulmonology",
    "Rheumatology",
    "Urology",
)
"""Specialty names a checkbox form may list; a mark in front of one selects it."""
