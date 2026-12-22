"""Equivalent search keys for retail bill codes shown with or without separators."""
import datetime as dt
import re


def _bill_parts(raw):
    match = re.fullmatch(r'(\d{2})(\d{2})(\d{2})(\d{3}|\d{6})', raw)
    if not match:
        match = re.fullmatch(r'(\d{2})-(\d{2})-(\d{2})-(\d{6})', raw)
    if not match:
        return None
    year, month, day, sequence = match.groups()
    try:
        dt.date(2000 + int(year), int(month), int(day))
    except ValueError:
        return None
    return year, month, day, sequence


def normalize_bill_code(value):
    raw = str(value or '').strip()
    parts = _bill_parts(raw)
    if not parts:
        return raw
    year, month, day, sequence = parts
    return f'{year}-{month}-{day}-{sequence.zfill(6)}'


def bill_code_variants(value):
    raw = str(value or '').strip()
    if not _bill_parts(raw):
        return (raw,)
    canonical = normalize_bill_code(raw)
    digits = canonical.replace('-', '')
    sequence = int(digits[6:])
    short = digits[:6] + str(sequence).zfill(3)
    return tuple(dict.fromkeys((raw, canonical, digits, short)))
