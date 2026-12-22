"""Workflow action handlers. Signature: handler(ctx, cfg) -> message.

Every handler honours ``ctx.dry_run`` (test runs): it must then describe what it
would do and change nothing. Actions never emit further workflow events, so
workflows cannot trigger each other in a loop.
"""
from datetime import date, timedelta

from django.utils import timezone

from classification.models import DocumentCategory
from documents.models import Collection, Document
from documents.services.documents import change_category, flag_for_review
from extraction.services import normalize
from extraction.services.profiles import get_profile
from extraction.services.review import reextract
from notifications.models import Notification
from notifications.services import notify
from processing.services.reports import build_report

from .context import ActionError


def assign_category(ctx, cfg):
    category = DocumentCategory.objects.filter(pk=cfg["category"]).first()
    if category is None:
        raise ActionError("The selected category no longer exists.")
    if ctx.dry_run:
        return f"Would assign category “{category.name}”."
    changed = change_category(ctx.document, category, source=Document.CategorySource.WORKFLOW,
                              emit_events=False)
    return f"Category set to “{category.name}”." if changed else f"Already in “{category.name}”."


def extract_info(ctx, cfg):
    document = ctx.document
    if not document.extracted_text:
        raise ActionError("This document has no extracted text yet.")
    profile = cfg.get("profile") or (document.category.extraction_profile if document.category else "generic")
    if ctx.dry_run:
        return f"Would re-run extraction using the “{profile}” profile."
    status = reextract(document, profile=profile, emit_events=False)
    return f"Extraction re-run with the “{profile}” profile; document is now {status}."


def validate_fields(ctx, cfg):
    document = ctx.document
    names = [n.strip() for n in (cfg.get("fields") or "").split(",") if n.strip()]
    if not names:
        extracted = getattr(document, "extracted", None)
        names = get_profile(extracted.profile).required_fields if extracted else []
    data = ctx.extracted_data
    missing = [n for n in names if normalize.is_empty(data.get(n))]
    if not names:
        return "No required fields to validate."
    if not missing:
        return f"All {len(names)} required field(s) are present."
    message = "Missing: " + ", ".join(missing)
    if cfg.get("flag_on_failure", True):
        if ctx.dry_run:
            return message + ". Would flag the document for review."
        flag_for_review(document, f"Workflow validation failed. {message}")
        return message + ". Document flagged for review."
    return message + "."


def move_to_collection(ctx, cfg):
    name = " ".join(cfg["collection_name"].split())[:100]
    if ctx.dry_run:
        return f"Would move the document into the “{name}” collection."
    collection, _ = Collection.objects.get_or_create(owner=ctx.document.owner, name=name)
    Document.objects.filter(pk=ctx.document.pk).update(collection=collection)
    ctx.document.collection = collection
    return f"Moved into the “{name}” collection."


def generate_report(ctx, cfg):
    if ctx.dry_run:
        return "Would generate a processing report."
    report = build_report(ctx.document, source=f"workflow:{ctx.workflow.name}")
    return f"Report #{report.pk} generated."


def create_notification(ctx, cfg):
    title = ctx.render(cfg.get("title") or "Workflow notice")
    message = ctx.render(cfg.get("message", ""))
    if ctx.dry_run:
        return f"Would notify {ctx.document.owner.username}: “{title}”."
    notify(ctx.document.owner, Notification.Type.WORKFLOW, title, message, document=ctx.document)
    return f"Notification sent to {ctx.document.owner.username}."


def flag_review(ctx, cfg):
    reason = ctx.render(cfg.get("reason") or "Flagged by workflow")
    if ctx.dry_run:
        return f"Would flag the document for review: {reason}"
    changed = flag_for_review(ctx.document, reason)
    return "Document flagged for review." if changed else "Document was not changed (already flagged or busy)."


def schedule_followup(ctx, cfg):
    from workflows.models import ScheduledFollowUp

    delay = int(cfg["delay_minutes"])
    if delay < 1 or delay > 60 * 24 * 365:
        raise ActionError("Delay must be between 1 minute and 1 year.")
    when = timezone.now() + timedelta(minutes=delay)
    if ctx.dry_run:
        return f"Would schedule “{cfg['followup_action']}” in {delay} minute(s)."
    config = {"message": ctx.render(cfg.get("message", "")), "reason": ctx.render(cfg.get("message", "")),
              "title": ctx.render(cfg.get("message", "")) or "Follow-up"}
    ScheduledFollowUp.objects.create(
        workflow=ctx.workflow, document=ctx.document, source_execution=ctx.execution,
        action_type=cfg["followup_action"], config=config, run_at=when,
    )
    return f"Follow-up scheduled for {timezone.localtime(when):%d %b %Y %H:%M}."


def check_expiration(ctx, cfg):
    raw = ctx.extracted_data.get(cfg["field"])
    expires = normalize.parse_date(raw)
    if expires is None:
        return f"No {cfg['field']} found; nothing to check."
    days_left = (expires - date.today()).days
    within = int(cfg["within_days"])
    if days_left > within:
        return f"{days_left} day(s) remaining; no action needed."
    text = ("expired %d day(s) ago" % -days_left) if days_left < 0 else f"expires in {days_left} day(s)"
    if ctx.dry_run:
        return f"Document {text}. Would flag it and notify the owner."
    flag_for_review(ctx.document, f"Document {text} ({expires:%d %b %Y}).", notify_owner=False)
    notify(ctx.document.owner, Notification.Type.CONTRACT_EXPIRY,
           f"Expiry warning: {ctx.document.display_title}", f"This document {text} ({expires:%d %b %Y}).",
           document=ctx.document, dedupe_key=f"wf-expiry:{ctx.document.pk}:{expires.isoformat()}:{min(max(days_left, -1), within)}")
    return f"Document {text}; flagged and owner notified."


REGISTRY = {
    "assign_category": assign_category,
    "extract_info": extract_info,
    "validate_fields": validate_fields,
    "move_to_collection": move_to_collection,
    "generate_report": generate_report,
    "create_notification": create_notification,
    "flag_review": flag_review,
    "schedule_followup": schedule_followup,
    "check_expiration": check_expiration,
}
