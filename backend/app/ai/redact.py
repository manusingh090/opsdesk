"""Mask personal contact details before text leaves OpsDesk (LLM reading, embeddings).

Only email addresses and phone numbers are masked. Booking numbers, hotel names, dates
and guest names stay, because the model needs them to read the complaint.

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

EMAIL_MASK = "[email]"
PHONE_MASK = "[phone]"


def _digits(s: str) -> int:
    return sum(c.isdigit() for c in s)


def mask_pii(text: str) -> str:
    text = EMAIL_RE.sub(EMAIL_MASK, text)
    text = INTL_PHONE_RE.sub(PHONE_MASK, text)

    def long_run(m: re.Match[str]) -> str:
        labelled = TBOH_LABEL_RE.search(text[max(0, m.start() - 12) : m.start()])
        return m.group(0) if labelled else PHONE_MASK

    text = LONG_DIGITS_RE.sub(long_run, text)
    return GROUPED_PHONE_RE.sub(lambda m: PHONE_MASK if _digits(m.group(0)) >= 9 else m.group(0), text)
