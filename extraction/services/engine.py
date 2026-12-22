"""Rule-based structured extraction (+ optional LLM gap filling) and validation.

Honesty rules implemented here:
  * Regex matches carry NO numeric confidence (a regex hit has no meaningful
    probability). Only LLM self-reported confidence is stored, and it is labelled.
  * Heuristic matches (e.g. "first line looks like a company") are marked
    ``uncertain``.
  * Nothing is ever marked ``verified``; only a human can do that.
"""
import logging
import re
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache

from . import normalize
from .llm_provider import LLMError, get_llm_provider
from .profiles import FieldSpec, Pattern, get_profile

logger = logging.getLogger(__name__)

MAX_TEXT = 200_000

_SKIP_LINE = re.compile(
    r"\b(invoice|receipt|tax|bill|statement|page|date|tel|phone|email|e-mail|www|http|order|number|no\.)\b", re.I
)


@dataclass
class ExtractionPayload:
    profile: str
    data: dict
    meta: dict
    method: str = "rules"
    llm_error: str = ""


@lru_cache(maxsize=1024)
def _compile(regex, flags):
    return re.compile(regex, flags)


def _heuristic(name, text):
    """Return (raw_value, uncertain) for named heuristics."""
    if name == "first_line_company":
        for line in text.splitlines()[:12]:
            s = line.strip()
            if 3 <= len(s) <= 60 and re.search(r"[A-Za-z]{3}", s) and not _SKIP_LINE.search(s) \
                    and not re.fullmatch(r"[\W\d_]+", s):
                return s, True
    elif name == "first_date":
        m = re.search(r"\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}", text)
        if m:
            return m.group(0), True
    return None, False


def _search(pattern: Pattern, text):
    """Return raw value (str | list[str]) or None."""
    try:
        rx = _compile(pattern.regex, pattern.flags)
    except re.error:
        return None
    if pattern.multi:
        found = []
        for m in rx.finditer(text):
            value = next((g for g in m.groups() if g), None) if rx.groups else m.group(0)
            if value:
                found.append(value)
        return found or None
    if pattern.pick == "last":
        matches = list(rx.finditer(text))
        m = matches[-1] if matches else None
    else:
        m = rx.search(text)
    if not m:
        return None
    if rx.groups > 1:
        groups = [g for g in m.groups() if g]
        return groups or None
    if rx.groups == 1:
        return m.group(1)
    return m.group(0)


def _empty_value(ftype):
    return [] if ftype == "list" else None


def extract_field(spec: FieldSpec, text):
    """Return (value, meta) for one field."""
    for pattern in spec.patterns:
        raw = _search(pattern, text)
        if raw is None:
            continue
        value, ok = normalize.normalize_value(spec.type, raw)
        if ok:
            return value, {
                "status": "uncertain" if pattern.uncertain else "found",
                "method": "heuristic" if pattern.uncertain else "regex",
                "confidence": None, "confidence_basis": "",
                "verified": False, "source": pattern.source,
            }
    if spec.heuristic == "currency":
        code, uncertain = normalize.detect_currency(text)
        if code:
            return code, {
                "status": "uncertain" if uncertain else "found", "method": "heuristic" if uncertain else "regex",
                "confidence": None, "confidence_basis": "", "verified": False, "source": "builtin",
            }
    elif spec.heuristic:
        raw, uncertain = _heuristic(spec.heuristic, text)
        if raw:
            value, ok = normalize.normalize_value(spec.type, raw)
            if ok:
                return value, {
                    "status": "uncertain", "method": "heuristic", "confidence": None,
                    "confidence_basis": "", "verified": False, "source": "builtin",
                }
    return _empty_value(spec.type), {
        "status": "missing", "method": "", "confidence": None, "confidence_basis": "",
        "verified": False, "source": "",
    }


def extract_structured(text, profile_key, *, use_llm=True) -> ExtractionPayload:
    profile = get_profile(profile_key)
    text = (text or "")[:MAX_TEXT]
    data, meta = {}, {}
    for spec in profile.fields:
        data[spec.name], meta[spec.name] = extract_field(spec, text)

    method, llm_error = "rules", ""
    gaps = [s for s in profile.fields
            if normalize.is_empty(data[s.name]) or meta[s.name]["status"] == "uncertain"]
    provider = get_llm_provider() if (use_llm and gaps and profile.key != "generic") else None
    if provider:
        try:
            found = provider.extract(text, profile.label, [(s.name, s.label, s.type) for s in gaps])
        except LLMError as exc:
            llm_error = str(exc)[:300]
            logger.warning("LLM extraction failed: %s", exc)
            found = {}
        used = False
        for spec in gaps:
            item = found.get(spec.name)
            if not item:
                continue
            value, ok = normalize.normalize_value(spec.type, item["value"])
            if not ok:
                continue
            data[spec.name] = value
            meta[spec.name] = {
                "status": "found", "method": "llm", "confidence": item["confidence"],
                "confidence_basis": "llm_self_reported" if item["confidence"] is not None else "",
                "verified": False, "source": "llm",
            }
            used = True
        if used:
            method = "rules+llm"
    return ExtractionPayload(profile.key, data, meta, method, llm_error)


# ------------------------------------------------------------------ validation
def _dec(value):
    try:
        return Decimal(str(value))
    except Exception:  # noqa: BLE001
        return None


def validate_data(profile_key, data, meta):
    """Return a list of issues: {field, severity: error|warning, message}."""
    profile = get_profile(profile_key)
    issues = []
    for spec in profile.fields:
        value = data.get(spec.name)
        m = meta.get(spec.name, {})
        if spec.required and normalize.is_empty(value):
            issues.append({"field": spec.name, "severity": "error",
                           "message": f"{spec.label} is required but was not found."})
        elif spec.required and m.get("status") == "uncertain" and not m.get("verified"):
            issues.append({"field": spec.name, "severity": "warning",
                           "message": f"{spec.label} was guessed heuristically; please verify it."})

    def num(name):
        return _dec(data.get(name)) if data.get(name) not in (None, "") else None

    if profile.key in ("invoice", "receipt"):
        sub, tax, total = num("subtotal"), num("tax_amount"), num("total_amount")
        if total is not None and total < 0:
            issues.append({"field": "total_amount", "severity": "warning", "message": "Total is negative."})
        if sub is not None and tax is not None and total is not None and abs(sub + tax - total) > Decimal("0.02"):
            issues.append({"field": "total_amount", "severity": "warning",
                           "message": "Subtotal + tax does not equal the total."})
    if profile.key == "invoice" and data.get("invoice_date") and data.get("due_date"):
        if data["due_date"] < data["invoice_date"]:
            issues.append({"field": "due_date", "severity": "warning",
                           "message": "Due date is before the invoice date."})
    if profile.key == "contract" and data.get("effective_date") and data.get("expiration_date"):
        if data["expiration_date"] < data["effective_date"]:
            issues.append({"field": "expiration_date", "severity": "warning",
                           "message": "Expiration date is before the effective date."})
    return issues
