"""Read-side queries for documents."""
from django.db import connection
from django.db.models import Q
from django.http import Http404

from .models import Document

SORTS = {
    "newest": "-uploaded_at",
    "oldest": "uploaded_at",
    "name": "original_filename",
    "size": "-size",
    "status": "status",
}


def visible_documents(user, *, include_all=False):
    """Documents the user may see: their own, or everything for administrators."""
    qs = Document.objects.select_related("category", "owner", "collection")
    if include_all and user.is_administrator:
        return qs
    return qs.filter(owner=user)


def get_document_for_user(user, pk):
    """Owner or administrator; otherwise 404 (do not reveal existence)."""
    qs = Document.objects.select_related("category", "owner", "collection")
    if not user.is_administrator:
        qs = qs.filter(owner=user)
    try:
        return qs.get(pk=pk)
    except (Document.DoesNotExist, ValueError):
        raise Http404("Document not found")


def _parse_date(value):
    from datetime import date

    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def search_documents(qs, params):
    q = (params.get("q") or "").strip()
    if q:
        condition = (
            Q(original_filename__icontains=q)
            | Q(title__icontains=q)
            | Q(category__name__icontains=q)
            | Q(extracted__data__invoice_number__icontains=q)
            | Q(extracted__data__vendor_name__icontains=q)
        )
        if connection.vendor == "postgresql":
            from django.contrib.postgres.search import SearchQuery, SearchVector

            qs = qs.annotate(_sv=SearchVector("extracted_text", config="english"))
            condition |= Q(_sv=SearchQuery(q, config="english", search_type="websearch"))
        else:
            condition |= Q(extracted_text__icontains=q)
        qs = qs.filter(condition)

    if params.get("category", "").isdigit():
        qs = qs.filter(category_id=int(params["category"]))
    elif params.get("category") == "none":
        qs = qs.filter(category__isnull=True)
    if params.get("file_type"):
        qs = qs.filter(file_type=params["file_type"].lower())
    if params.get("status") in Document.Status.values:
        qs = qs.filter(status=params["status"])
    if params.get("collection", "").isdigit():
        qs = qs.filter(collection_id=int(params["collection"]))

    for field, lookup in (
        ("uploaded_from", "uploaded_at__date__gte"),
        ("uploaded_to", "uploaded_at__date__lte"),
        ("doc_from", "document_date__gte"),
        ("doc_to", "document_date__lte"),
    ):
        value = _parse_date(params.get(field))
        if value:
            qs = qs.filter(**{lookup: value})

    return qs.order_by(SORTS.get(params.get("sort"), "-uploaded_at"))
