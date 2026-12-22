"""Value parsing/normalization shared by the extractor, LLM merge and review UI."""
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from django.conf import settings

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}

CURRENCY_SYMBOLS = {"₦": "NGN", "$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY", "₹": "INR", "₵": "GHS"}
CURRENCY_HINTS = [
    ("NGN", [r"₦", r"\bNGN\b", r"\bnaira\b"]),
    ("USD", [r"\$", r"\bUSD\b", r"\bUS\s?dollars?\b"]),
    ("EUR", [r"€", r"\bEUR\b"]),
    ("GBP", [r"£", r"\bGBP\b"]),
    ("INR", [r"₹", r"\bINR\b"]),
    ("JPY", [r"¥", r"\bJPY\b"]),
    ("GHS", [r"₵", r"\bGHS\b"]),
    ("ZAR", [r"\bZAR\b"]),
    ("KES", [r"\bKES\b", r"\bKsh\b"]),
    ("CAD", [r"\bCAD\b"]),
    ("AUD", [r"\bAUD\b"]),
]
_AMBIGUOUS_SYMBOL_CODES = {"USD", "JPY"}


def _safe_date(year, month, day):
    if not 1900 <= year <= 2100:
        return None
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _two_digit_year(value):
    year = int(value)
    if len(value) == 2:
        year += 2000 if year < 70 else 1900
    return year


def parse_date(raw):
    if raw is None:
        return None
    s = str(raw).strip().strip(".,;")
    s = re.sub(r"(\d)(?:st|nd|rd|th)\b", r"\1", s, flags=re.I)
    s = re.sub(r"\bof\b", " ", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip(" ,")

    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        return _safe_date(int(m[1]), int(m[2]), int(m[3]))
    m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2}|\d{4})", s)
    if m:
        a, b, year = int(m[1]), int(m[2]), _two_digit_year(m[3])
        if a > 12:
            day, month = a, b
        elif b > 12:
            month, day = a, b
        elif settings.EXTRACTION_DAY_FIRST:
            day, month = a, b
        else:
            month, day = a, b
        return _safe_date(year, month, day)
    m = re.fullmatch(r"(\d{1,2}) ([A-Za-z]{3,9})\.?,? (\d{2}|\d{4})", s)
    if m and m[2][:3].lower() in _MONTHS:
        return _safe_date(_two_digit_year(m[3]), _MONTHS[m[2][:3].lower()], int(m[1]))
    m = re.fullmatch(r"([A-Za-z]{3,9})\.? (\d{1,2}),? (\d{2}|\d{4})", s)
    if m and m[1][:3].lower() in _MONTHS:
        return _safe_date(_two_digit_year(m[3]), _MONTHS[m[1][:3].lower()], int(m[2]))
    return None


def parse_amount(raw):
    if raw is None:
        return None
    s = str(raw)
    negative = s.strip().startswith("-") or ("(" in s and ")" in s)
    s = re.sub(r"[^\d.,]", "", s)
    if not s or not re.search(r"\d", s):
        return None
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):  # 1.234,56
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        parts = s.split(",")
        if len(parts) == 2 and len(parts[1]) in (1, 2):
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")
    s = s.strip(".")
    try:
        value = Decimal(s).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None
    return -value if negative else value


def detect_currency(text):
    """Return (code, uncertain) from symbols/codes in the text, or (None, False)."""
    best, best_count = None, 0
    for code, patterns in CURRENCY_HINTS:
        count = sum(len(re.findall(p, text, flags=re.I if p.startswith(r"\b") else 0)) for p in patterns)
        if count > best_count:
            best, best_count = code, count
    if not best:
        return None, False
    explicit = bool(re.search(rf"\b{best}\b", text))
    return best, (best in _AMBIGUOUS_SYMBOL_CODES and not explicit)


def is_empty(value):
    return value is None or value == "" or value == []


def normalize_value(ftype, raw):
    """Return (value, ok). value is None / [] when not ok."""
    if raw is None:
        return ([] if ftype == "list" else None), False
    if ftype == "list":
        items = raw if isinstance(raw, (list, tuple)) else str(raw).splitlines()
        cleaned, seen = [], set()
        for item in items:
            text = " ".join(str(item).split()).strip(" :-,;")
            if text and text.lower() not in seen:
                seen.add(text.lower())
                cleaned.append(text[:200])
        cleaned = cleaned[:10]
        return cleaned, bool(cleaned)
    if isinstance(raw, (list, tuple)):
        raw = " ".join(str(r) for r in raw)
    raw = str(raw)
    if ftype == "text":
        text = " ".join(raw.split()).strip(" :-,;")[:300]
        return (text or None), bool(text)
    if ftype == "date":
        parsed = parse_date(raw)
        return (parsed.isoformat() if parsed else None), parsed is not None
    if ftype == "amount":
        amount = parse_amount(raw)
        return (f"{amount:.2f}" if amount is not None else None), amount is not None
    if ftype == "currency":
        code = raw.strip().upper()
        code = CURRENCY_SYMBOLS.get(raw.strip(), code)
        ok = bool(re.fullmatch(r"[A-Z]{3}", code))
        return (code if ok else None), ok
    return None, False


def to_input_value(ftype, value):
    """Representation used in HTML form inputs."""
    if value is None:
        return ""
    if ftype == "list":
        return "\n".join(value or [])
    return str(value)
