"""Persistence, review decisions and human corrections for extracted data."""
import copy

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from audit.models import AuditLog
from audit.services import log_action
from documents.models import Document
from extraction.models import ExtractedData, FieldCorrection
from processing.models import DocumentPage
from workflows.events import fire_on_commit

from . import normalize
from .engine import extract_structured, validate_data
from .profiles import get_profile


def _sync_document_date(document, profile, data):
    parsed = normalize.parse_date(data.get(profile.date_field)) if profile.date_field else None
    if document.document_date != parsed:
        document.document_date = parsed
        Document.objects.filter(pk=document.pk).update(document_date=parsed)


def save_payload(document, payload, *, preserve_corrections=True):
    """Store an extraction, keeping human-corrected fields. Returns ExtractedData."""
    profile = get_profile(payload.profile)
    with transaction.atomic():
        obj, created = ExtractedData.objects.select_for_update().get_or_create(
            document=document,
            defaults={
                "profile": payload.profile, "data": payload.data,
                "original_data": copy.deepcopy(payload.data), "field_meta": payload.meta,
                "method": payload.method, "llm_error": payload.llm_error,
            },
        )
        if not created:
            data, meta, original = dict(payload.data), dict(payload.meta), copy.deepcopy(payload.data)
            if preserve_corrections and obj.profile == payload.profile:
                for name in set(obj.corrections.values_list("field", flat=True)):
                    if name in data:
                        data[name] = obj.data.get(name)
                        meta[name] = obj.field_meta.get(name, meta[name])
                        original[name] = obj.original_data.get(name, original[name])
            obj.profile, obj.data, obj.original_data, obj.field_meta = payload.profile, data, original, meta
            obj.method, obj.llm_error = payload.method, payload.llm_error
            obj.is_confirmed, obj.confirmed_by, obj.confirmed_at = False, None, None
        obj.validation_errors = validate_data(obj.profile, obj.data, obj.field_meta)
        obj.save()
        _sync_document_date(document, profile, obj.data)
    return obj


def review_reasons(extracted, *, ocr_confidence=None, problem_pages=0):
    """Reasons a human should look at this document (empty list = fine)."""
    reasons = []
    profile = get_profile(extracted.profile)
    missing = [s.label for s in profile.fields
               if s.required and normalize.is_empty(extracted.data.get(s.name))]
    if missing:
        reasons.append("Missing required field(s): " + ", ".join(missing))
    for issue in extracted.validation_errors or []:
        if issue["severity"] == "warning":
            reasons.append(issue["message"])
    for spec in profile.fields:
        meta = extracted.field_meta.get(spec.name, {})
        if meta.get("verified") or normalize.is_empty(extracted.data.get(spec.name)):
            continue
        if spec.required and meta.get("method") == "llm":
            conf = meta.get("confidence")
            if conf is None or conf < settings.LLM_MIN_CONFIDENCE:
                reasons.append(f"{spec.label} came from the AI provider with low or unknown confidence.")
    if ocr_confidence is not None and ocr_confidence < settings.OCR_MIN_CONFIDENCE:
        reasons.append(f"Low OCR confidence ({ocr_confidence:.0f}%).")
    if problem_pages:
        reasons.append(f"{problem_pages} page(s) could not be read completely.")
    seen, unique = set(), []
    for reason in reasons:
        if reason not in seen:
            seen.add(reason)
            unique.append(reason)
    return unique


def apply_status(document, reasons, *, force=False):
    """Set COMPLETED or REQUIRES_REVIEW. Without force, in-flight/failed docs are untouched."""
    if not force and (document.status in Document.ACTIVE_STATUSES
                      or document.status == Document.Status.FAILED):
        return document.status
    status = Document.Status.REQUIRES_REVIEW if reasons else Document.Status.COMPLETED
    document.status = status
    document.review_reason = "; ".join(reasons)
    Document.objects.filter(pk=document.pk).update(status=status, review_reason=document.review_reason)
    return status


def problem_page_count(document):
    return DocumentPage.objects.filter(document=document).exclude(error="").count()


def reextract(document, *, profile=None, user=None, emit_events=True):
    """Re-run extraction on already-extracted text (no OCR). Returns the new status."""
    from notifications.models import Notification
    from notifications.services import notify

    key = profile or (document.category.extraction_profile if document.category else "generic")
    payload = extract_structured(document.extracted_text, key)
    obj = save_payload(document, payload)
    reasons = review_reasons(obj, ocr_confidence=document.ocr_confidence,
                             problem_pages=problem_page_count(document))
    status = apply_status(document, reasons)
    log_action(AuditLog.Action.EXTRACTION_EDITED, user=user, document=document,
               reextracted=True, profile=key, method=payload.method)
    if status == Document.Status.REQUIRES_REVIEW:
        notify(document.owner, Notification.Type.REVIEW,
               f"Review needed: {document.display_title}", "; ".join(reasons), document=document)
    if emit_events:
        import hashlib, json

        digest = hashlib.sha1(json.dumps(obj.data, sort_keys=True, default=str).encode()).hexdigest()[:12]
        fire_on_commit("extraction_updated", document, f"data:{digest}")
    return status


class CorrectionError(Exception):
    def __init__(self, errors):
        super().__init__("Invalid values")
        self.errors = errors


def apply_corrections(extracted, raw_inputs, *, user, request=None):
    """Apply human edits. raw_inputs: {field: raw string}. All-or-nothing.
    Returns the list of changed field names."""
    profile = get_profile(extracted.profile)
    errors, changes = {}, {}
    for spec in profile.fields:
        if spec.name not in raw_inputs:
            continue
        raw = (raw_inputs[spec.name] or "").strip()
        if raw == "":
            value = [] if spec.type == "list" else None
        else:
            value, ok = normalize.normalize_value(spec.type, raw)
            if not ok:
                errors[spec.name] = f"“{raw[:40]}” is not a valid {spec.type} value."
                continue
        current = extracted.data.get(spec.name)
        if normalize.is_empty(current) and normalize.is_empty(value):
            continue
        if value != current:
            changes[spec.name] = (current, value)
    if errors:
        raise CorrectionError(errors)
    if not changes:
        return []

    with transaction.atomic():
        data, meta = dict(extracted.data), dict(extracted.field_meta)
        for name, (old, new) in changes.items():
            FieldCorrection.objects.create(extracted=extracted, field=name, old_value=old,
                                           new_value=new, user=user)
            data[name] = new
            meta[name] = {"status": "corrected", "method": "manual", "confidence": None,
                          "confidence_basis": "", "verified": True, "source": "user"}
        extracted.data, extracted.field_meta = data, meta
        extracted.is_confirmed, extracted.confirmed_by, extracted.confirmed_at = False, None, None
        extracted.validation_errors = validate_data(extracted.profile, data, meta)
        extracted.save()
        document = extracted.document
        _sync_document_date(document, profile, data)
        reasons = review_reasons(extracted, ocr_confidence=document.ocr_confidence,
                                 problem_pages=problem_page_count(document))
        apply_status(document, reasons)
        log_action(AuditLog.Action.EXTRACTION_EDITED, user=user, document=document, request=request,
                   fields=sorted(changes), confirmed=False)
        import hashlib, json

        digest = hashlib.sha1(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()[:12]
        fire_on_commit("extraction_updated", document, f"data:{digest}")
    return sorted(changes)


def confirm_extraction(extracted, *, user, request=None):
    """Human acceptance as final. Requires all required fields to be present."""
    profile = get_profile(extracted.profile)
    missing = [s.label for s in profile.fields
               if s.required and normalize.is_empty(extracted.data.get(s.name))]
    if missing:
        raise CorrectionError({"__all__": "Fill in the required field(s) first: " + ", ".join(missing)})
    with transaction.atomic():
        meta = copy.deepcopy(extracted.field_meta)
        for name, value in extracted.data.items():
            if not normalize.is_empty(value):
                entry = meta.setdefault(name, {})
                entry["verified"] = True
        extracted.field_meta = meta
        extracted.is_confirmed = True
        extracted.confirmed_by = user
        extracted.confirmed_at = timezone.now()
        extracted.save()
        document = extracted.document
        if document.status == Document.Status.REQUIRES_REVIEW:
            document.status = Document.Status.COMPLETED
            document.review_reason = ""
            Document.objects.filter(pk=document.pk).update(status=document.status, review_reason="")
        log_action(AuditLog.Action.EXTRACTION_EDITED, user=user, document=document, request=request,
                   confirmed=True)
    return extracted
