from processing.models import ProcessingReport


def build_report(document, *, source=""):
    """Snapshot of a document's processing state, stored as JSON."""
    extracted = getattr(document, "extracted", None)
    job = document.jobs.first()
    content = {
        "document": {
            "id": str(document.pk), "filename": document.original_filename,
            "type": document.file_type, "size_bytes": document.size,
            "uploaded_at": document.uploaded_at.isoformat(), "owner": document.owner.username,
            "status": document.status, "review_reason": document.review_reason,
            "pages": document.page_count,
        },
        "classification": {
            "category": document.category.name if document.category else None,
            "source": document.category_source, "score": document.category_score,
        },
        "processing": {
            "attempt": job.attempt if job else None,
            "duration_seconds": document.processing_duration,
            "ocr_used": document.ocr_used, "ocr_confidence": document.ocr_confidence,
            "error": document.last_error,
        },
        "extraction": {
            "profile": extracted.profile if extracted else None,
            "confirmed": extracted.is_confirmed if extracted else False,
            "data": extracted.data if extracted else {},
            "validation": extracted.validation_errors if extracted else [],
        },
        "pages": [
            {"page": p.page_number, "method": p.method, "ocr_confidence": p.ocr_confidence,
             "error": p.error, "characters": len(p.text)}
            for p in document.pages.all()
        ],
    }
    return ProcessingReport.objects.create(document=document, source=source[:150], content=content)
