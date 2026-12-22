import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_GET, require_POST
from django.views.generic import ListView

from audit.models import AuditLog
from audit.services import log_action
from classification.models import DocumentCategory
from core.ratelimit import is_rate_limited
from core.views import QuerystringMixin
from processing.services.jobs import ActiveJobExists
from processing.services.retry import retry_document

from .forms import CollectionForm, DocumentMetadataForm, UploadOptionsForm
from .models import Collection, Document
from .selectors import get_document_for_user, search_documents, visible_documents
from .services.documents import change_category, delete_document
from .services.upload import handle_upload


class LibraryView(LoginRequiredMixin, QuerystringMixin, ListView):
    template_name = "documents/library.html"
    context_object_name = "documents"
    paginate_by = 20

    def _scope_all(self):
        return self.request.user.is_administrator and self.request.GET.get("scope") == "all"

    def get_queryset(self):
        qs = visible_documents(self.request.user, include_all=self._scope_all())
        return search_documents(qs, self.request.GET)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        base = visible_documents(user, include_all=self._scope_all())
        context.update(
            categories=DocumentCategory.objects.filter(is_active=True),
            collections=Collection.objects.filter(owner=user),
            statuses=Document.Status.choices,
            file_types=list(base.order_by().values_list("file_type", flat=True).distinct()),
            scope_all=self._scope_all(),
            filters_active=any(
                self.request.GET.get(k) for k in
                ("q", "category", "file_type", "status", "collection", "uploaded_from",
                 "uploaded_to", "doc_from", "doc_to")
            ),
        )
        return context


class UploadView(LoginRequiredMixin, View):
    template_name = "documents/upload.html"

    def _form(self, request, data=None):
        return UploadOptionsForm(data, user=request.user)

    def get(self, request):
        from django.conf import settings

        return render(request, self.template_name, {
            "form": self._form(request),
            "max_mb": settings.MAX_UPLOAD_SIZE_MB,
            "max_files": settings.MAX_FILES_PER_UPLOAD,
        })

    def post(self, request):
        from django.conf import settings

        is_ajax = request.headers.get("x-requested-with") == "XMLHttpRequest"
        if is_rate_limited("upload", request, 200, 3600, identity=f"user{request.user.pk}"):
            if is_ajax:
                return JsonResponse({"ok": False, "status": "error",
                                     "message": "Too many uploads. Please wait a while."}, status=429)
            messages.error(request, "Too many uploads. Please wait a while and try again.")
            return redirect("documents:upload")

        form = self._form(request, request.POST)
        files = request.FILES.getlist("files")
        if not form.is_valid() or not files:
            msg = "Choose at least one file." if not files else "Invalid upload options."
            if is_ajax:
                return JsonResponse({"ok": False, "status": "error", "message": msg}, status=400)
            messages.error(request, msg)
            return redirect("documents:upload")
        if len(files) > settings.MAX_FILES_PER_UPLOAD:
            msg = f"You can upload at most {settings.MAX_FILES_PER_UPLOAD} files at once."
            if is_ajax:
                return JsonResponse({"ok": False, "status": "error", "message": msg}, status=400)
            messages.error(request, msg)
            return redirect("documents:upload")

        results = []
        for uploaded in files:
            outcome = handle_upload(
                request.user, uploaded,
                category=form.cleaned_data["category"],
                collection=form.cleaned_data["collection"],
                request=request,
            )
            results.append(outcome)

        if is_ajax:
            outcome = results[0]
            if outcome.ok:
                payload = {"ok": True, "status": "uploaded", "filename": outcome.filename,
                           "url": outcome.document.get_absolute_url(),
                           "message": "Uploaded and queued for processing."}
            elif outcome.duplicate_of:
                payload = {"ok": False, "status": "duplicate", "filename": outcome.filename,
                           "url": outcome.duplicate_of.get_absolute_url(),
                           "message": "Duplicate: you already uploaded this file."}
            else:
                payload = {"ok": False, "status": "error", "filename": outcome.filename,
                           "message": outcome.error}
            return JsonResponse(payload, status=200 if payload["ok"] or payload["status"] == "duplicate" else 400)

        ok = sum(1 for r in results if r.ok)
        if ok:
            messages.success(request, f"{ok} document{'s' if ok != 1 else ''} uploaded and queued for processing.")
        for r in results:
            if r.duplicate_of:
                messages.warning(request, f"“{r.filename}” is a duplicate of an existing document.")
            elif r.error:
                messages.error(request, f"“{r.filename}”: {r.error}")
        return redirect("documents:library")


@login_required
def detail(request, pk):
    document = get_document_for_user(request.user, pk)
    extracted = getattr(document, "extracted", None)
    form = DocumentMetadataForm(instance=document)
    return render(request, "documents/detail.html", {
        "document": document,
        "extracted": extracted,
        "jobs": document.jobs.select_related("triggered_by")[:10],
        "pages": document.pages.all(),
        "reports": document.reports.all()[:10],
        "form": form,
    })


@login_required
@require_POST
def edit(request, pk):
    document = get_document_for_user(request.user, pk)
    old_category = document.category
    form = DocumentMetadataForm(request.POST, instance=document)
    if form.is_valid():
        new_category = form.cleaned_data["category"]
        document.category = old_category  # the category change is applied by change_category()
        with transaction.atomic():
            document.save(update_fields=["title", "description", "collection", "updated_at"])
            if (new_category.pk if new_category else None) != (old_category.pk if old_category else None):
                change_category(document, new_category, source=Document.CategorySource.MANUAL,
                                user=request.user, request=request)
            log_action(AuditLog.Action.DOCUMENT_UPDATED, document=document, request=request,
                       fields=form.changed_data)
        messages.success(request, "Document details updated.")
    else:
        messages.error(request, "Could not save: " + "; ".join(
            f"{k}: {', '.join(v)}" for k, v in form.errors.items()))
    return redirect("documents:detail", pk=pk)


def _file_response(document, *, inline):
    try:
        handle = document.file.open("rb")
    except (FileNotFoundError, ValueError):
        raise Http404("The stored file is missing.")
    response = FileResponse(
        handle,
        as_attachment=not inline,
        filename=document.original_filename,
        content_type=document.mime_type or "application/octet-stream",
    )
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    if inline and document.is_image:
        response["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'"
    return response


@login_required
@require_GET
def download(request, pk):
    document = get_document_for_user(request.user, pk)
    log_action(AuditLog.Action.DOCUMENT_DOWNLOADED, document=document, request=request)
    return _file_response(document, inline=False)


@login_required
@require_GET
@xframe_options_sameorigin
def preview(request, pk):
    document = get_document_for_user(request.user, pk)
    if not document.is_previewable:
        raise Http404("No preview available for this file type.")
    return _file_response(document, inline=True)


@login_required
@require_GET
def export(request, pk, kind):
    document = get_document_for_user(request.user, pk)
    if kind == "text":
        parts = [f"--- Page {p.page_number} ({p.get_method_display()}) ---\n{p.text}" for p in document.pages.all()]
        body = "\n\n".join(parts) or document.extracted_text
        response = HttpResponse(body, content_type="text/plain; charset=utf-8")
        suffix = "txt"
    elif kind == "json":
        extracted = getattr(document, "extracted", None)
        if extracted is None:
            raise Http404("No extracted data yet.")
        payload = {
            "document": document.original_filename,
            "category": document.category.name if document.category else None,
            "profile": extracted.profile,
            "confirmed": extracted.is_confirmed,
            "data": extracted.data,
            "original_extraction": extracted.original_data,
            "field_meta": extracted.field_meta,
            "validation": extracted.validation_errors,
        }
        response = HttpResponse(json.dumps(payload, indent=2, ensure_ascii=False),
                                content_type="application/json")
        suffix = "json"
    else:
        raise Http404
    response["Content-Disposition"] = f'attachment; filename="{document.pk}.{suffix}"'
    response["X-Content-Type-Options"] = "nosniff"
    log_action(AuditLog.Action.DOCUMENT_DOWNLOADED, document=document, request=request, export=kind)
    return response


@login_required
@require_POST
def delete(request, pk):
    document = get_document_for_user(request.user, pk)
    name = delete_document(document, user=request.user, request=request)
    messages.success(request, f"“{name}” was deleted.")
    return redirect("documents:library")


@login_required
@require_POST
def reprocess(request, pk):
    document = get_document_for_user(request.user, pk)
    try:
        job = retry_document(document, request.user, request)
    except ActiveJobExists:
        messages.warning(request, "This document is already being processed.")
    else:
        messages.success(request, f"Processing attempt #{job.attempt} has been queued.")
    return redirect(request.POST.get("next") or reverse("documents:detail", args=[pk]))


@login_required
def collections(request):
    if request.method == "POST":
        form = CollectionForm(request.POST, user=request.user)
        if form.is_valid():
            Collection.objects.create(owner=request.user, name=form.cleaned_data["name"])
            messages.success(request, "Collection created.")
            return redirect("documents:collections")
    else:
        form = CollectionForm(user=request.user)
    from django.db.models import Count

    items = Collection.objects.filter(owner=request.user).annotate(doc_count=Count("documents"))
    return render(request, "documents/collections.html", {"form": form, "collections": items})


@login_required
@require_POST
def collection_delete(request, pk):
    collection = get_object_or_404(Collection, pk=pk, owner=request.user)
    collection.delete()  # documents stay, just un-collected
    messages.success(request, "Collection deleted. Its documents were kept.")
    return redirect("documents:collections")
