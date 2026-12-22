"""Processing results + editable review interface for one document."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from documents.selectors import get_document_for_user
from processing.services.jobs import ActiveJobExists
from processing.services.retry import retry_document

from .services import normalize
from .services.profiles import get_profile
from .services.review import CorrectionError, apply_corrections, confirm_extraction
from .tasks import reextract_document


def _rows(extracted, errors=None, posted=None):
    profile = get_profile(extracted.profile)
    rows = []
    for spec in profile.fields:
        value = extracted.data.get(spec.name)
        original = extracted.original_data.get(spec.name)
        meta = extracted.field_meta.get(spec.name, {})
        input_value = (posted or {}).get(spec.name)
        if input_value is None:
            input_value = normalize.to_input_value(spec.type, value)
        rows.append({
            "name": spec.name, "label": spec.label, "type": spec.type, "required": spec.required,
            "value": value, "input_value": input_value,
            "original": original, "changed": original != value,
            "meta": meta, "error": (errors or {}).get(spec.name),
            "empty": normalize.is_empty(value),
        })
    return rows


def _context(document, extracted, **extra):
    from processing.models import DocumentPage

    return {
        "document": document,
        "extracted": extracted,
        "pages": DocumentPage.objects.filter(document=document),
        "corrections": extracted.corrections.select_related("user")[:25] if extracted else [],
        "jobs": document.jobs.all()[:5],
        **extra,
    }


@login_required
def results(request, pk):
    document = get_document_for_user(request.user, pk)
    extracted = getattr(document, "extracted", None)
    ctx = _context(document, extracted)
    if extracted:
        ctx["rows"] = _rows(extracted)
        ctx["issues"] = extracted.validation_errors
    return render(request, "review/results.html", ctx)


@login_required
@require_POST
def save(request, pk):
    document = get_document_for_user(request.user, pk)
    extracted = getattr(document, "extracted", None)
    if extracted is None:
        raise Http404
    spec_names = [s.name for s in get_profile(extracted.profile).fields]
    posted = {n: request.POST.get(f"f_{n}", "") for n in spec_names if f"f_{n}" in request.POST}
    try:
        changed = apply_corrections(extracted, posted, user=request.user, request=request)
    except CorrectionError as exc:
        messages.error(request, "Some values are invalid. Nothing was saved.")
        ctx = _context(document, extracted, rows=_rows(extracted, exc.errors, posted),
                       issues=extracted.validation_errors)
        return render(request, "review/results.html", ctx, status=400)
    if changed:
        messages.success(request, f"Saved corrections to {len(changed)} field(s).")
    else:
        messages.info(request, "No changes to save.")
    return redirect("review:results", pk=pk)


@login_required
@require_POST
def confirm(request, pk):
    document = get_document_for_user(request.user, pk)
    extracted = getattr(document, "extracted", None)
    if extracted is None:
        raise Http404
    try:
        confirm_extraction(extracted, user=request.user, request=request)
    except CorrectionError as exc:
        messages.error(request, exc.errors.get("__all__", "Cannot confirm yet."))
    else:
        messages.success(request, "Extracted information confirmed as final.")
    return redirect("review:results", pk=pk)


@login_required
@require_POST
def reextract(request, pk):
    document = get_document_for_user(request.user, pk)
    if document.is_active or not document.extracted_text:
        messages.warning(request, "Re-extraction is only possible once text has been extracted.")
    else:
        reextract_document.delay(str(document.pk), request.user.pk, True)
        messages.success(request, "Re-extraction started. Your corrected values are kept.")
    return redirect("review:results", pk=pk)
