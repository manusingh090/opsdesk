"""Mask personal details before text leaves OpsDesk (LLM reading, embeddings).

Email addresses, phone numbers and passport numbers are masked. Booking numbers, hotel
names, dates and guest names stay, because the model needs them to read the complaint.

Passport numbers are found three ways:
- after a label: "passport", "passport no/number", "PP no" or "PP#", then 6 to 9 letters and
  digits containing at least one digit (so "passport expired" is left alone);
- unlabelled, in the common shape of 1 or 2 capital letters then 6 to 8 digits (A1234567),
  which booking numbers (all digits), flight numbers and invoice codes don't match;
- machine-readable passport lines from a scan (25+ characters of capitals, digits and "<",
  containing "<<"), which also carry the holder's name.

Phone numbers are found in three shapes, chosen so 7-digit booking numbers and dates
such as 12-03-2026 are left alone:
- international: a "+" then at least 8 digits, with optional spaces, dashes, dots, brackets;
- a run of 10 or more digits with no separators (unless labelled "TBOH");
- 2 to 4 groups of 2 to 5 digits joined by spaces, dashes or dots, 9 or more digits in all,
  optionally with an area code in brackets.
"""

import re

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
INTL_PHONE_RE = re.compile(r"\+\s?\d(?:[\s().-]{0,2}\d){7,}")
LONG_DIGITS_RE = re.compile(r"(?<![\w])\d{10,}(?![\w])")
GROUPED_PHONE_RE = re.compile(r"(?<![\w.-])(?:\(\d{2,5}\)\s?|\d{2,5}[\s.-])(?:\d{2,5}[\s.-]){0,2}\d{2,5}(?![\w:-])")
TBOH_LABEL_RE = re.compile(r"TBOH\s*[:#-]?\s*$", re.IGNORECASE)
PASSPORT_LABELLED_RE = re.compile(
    r"(?P<label>\b(?:passport|pp)(?:\s*(?:no\.?|number|num\.?))?\s*[:#-]?\s*)(?P<value>(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{6,9})\b",
    re.IGNORECASE,
)
PASSPORT_SHAPE_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z]{1,2}\d{6,8}(?![A-Za-z0-9])")
MRZ_RE = re.compile(r"(?<![A-Z0-9<])[A-Z0-9<]{25,44}(?![A-Z0-9<])")

EMAIL_MASK = "[email]"
PHONE_MASK = "[phone]"
PASSPORT_MASK = "[passport]"


def _digits(s: str) -> int:
    return sum(c.isdigit() for c in s)


def _mask_passports(text: str) -> str:
    text = MRZ_RE.sub(lambda m: PASSPORT_MASK if "<<" in m.group(0) else m.group(0), text)
    text = PASSPORT_LABELLED_RE.sub(lambda m: m.group("label") + PASSPORT_MASK, text)
    return PASSPORT_SHAPE_RE.sub(PASSPORT_MASK, text)


def mask_pii(text: str) -> str:
    text = EMAIL_RE.sub(EMAIL_MASK, text)
    text = _mask_passports(text)
    text = INTL_PHONE_RE.sub(PHONE_MASK, text)

    def long_run(m: re.Match[str]) -> str:
        labelled = TBOH_LABEL_RE.search(text[max(0, m.start() - 12) : m.start()])
        return m.group(0) if labelled else PHONE_MASK

    text = LONG_DIGITS_RE.sub(long_run, text)
    return GROUPED_PHONE_RE.sub(lambda m: PHONE_MASK if _digits(m.group(0)) >= 9 else m.group(0), text)
