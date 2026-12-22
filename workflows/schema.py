"""Single source of truth for triggers, conditions and actions.

The visual builder renders its forms from `client_schema()`; the server validates
every saved definition against the same schema (`validate_definition`).
"""
import re
from datetime import datetime

from django.utils import timezone

from documents.models import Document
from workflows.models import Workflow

OPERATORS = [("equals", "equals"), ("not_equals", "does not equal"),
             ("contains", "contains"), ("starts_with", "starts with")]
FIELD_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,59}$")
MAX_STEPS = 20

TRIGGER_HELP = {
    "document_uploaded": "Runs once, after a document's first processing attempt has finished "
                        "(so category and extracted fields are available to conditions).",
    "document_classified": "Runs when a document is assigned a category.",
    "processing_completed": "Runs when processing finishes (completed or needs review).",
    "processing_failed": "Runs when processing fails.",
    "extraction_updated": "Runs when extracted information is corrected or re-extracted.",
    "scheduled": "Runs at a set time or repeatedly; applies to existing documents that match the conditions.",
}

CONDITION_TYPES = {
    "category_equals": {"label": "Document category equals", "fields": [
        {"name": "category", "label": "Category", "kind": "category", "required": True}]},
    "field_matches": {"label": "Extracted field matches", "fields": [
        {"name": "field", "label": "Field name", "kind": "text", "required": True,
         "placeholder": "e.g. vendor_name"},
        {"name": "operator", "label": "Operator", "kind": "select", "options": OPERATORS,
         "required": True, "default": "equals"},
        {"name": "value", "label": "Value", "kind": "text", "required": True}]},
    "status_equals": {"label": "Processing status equals", "fields": [
        {"name": "status", "label": "Status", "kind": "select",
         "options": [list(c) for c in Document.Status.choices], "required": True}]},
    "amount_gt": {"label": "Extracted amount is greater than", "fields": [
        {"name": "field", "label": "Amount field", "kind": "text", "default": "total_amount", "required": True},
        {"name": "value", "label": "Value", "kind": "number", "required": True}]},
    "amount_lt": {"label": "Extracted amount is less than", "fields": [
        {"name": "field", "label": "Amount field", "kind": "text", "default": "total_amount", "required": True},
        {"name": "value", "label": "Value", "kind": "number", "required": True}]},
    "date_in_range": {"label": "Document date falls within range", "fields": [
        {"name": "field", "label": "Date field (blank = upload date)", "kind": "text",
         "placeholder": "e.g. invoice_date"},
        {"name": "start", "label": "From", "kind": "date"},
        {"name": "end", "label": "To", "kind": "date"}]},
}

FOLLOWUP_ACTIONS = [("create_notification", "Create a notification"),
                    ("flag_review", "Flag for manual review"),
                    ("validate_fields", "Validate required fields")]

ACTION_TYPES = {
    "assign_category": {"label": "Assign document category", "fields": [
        {"name": "category", "label": "Category", "kind": "category", "required": True}]},
    "extract_info": {"label": "Extract document information", "fields": [
        {"name": "profile", "label": "Extraction profile (blank = from category)", "kind": "profile"}]},
    "validate_fields": {"label": "Validate required fields", "fields": [
        {"name": "fields", "label": "Required fields (comma separated; blank = profile defaults)",
         "kind": "text", "placeholder": "invoice_number, total_amount"},
        {"name": "flag_on_failure", "label": "Flag for review when something is missing",
         "kind": "checkbox", "default": True}]},
    "move_to_collection": {"label": "Move into collection", "fields": [
        {"name": "collection_name", "label": "Collection name (created if missing)", "kind": "text",
         "required": True}]},
    "generate_report": {"label": "Generate processing report", "fields": []},
    "create_notification": {"label": "Create notification", "fields": [
        {"name": "title", "label": "Title", "kind": "text", "required": True,
         "default": "Workflow notice: {filename}"},
        {"name": "message", "label": "Message ({filename}, {category}, {status})", "kind": "textarea"}]},
    "flag_review": {"label": "Flag for manual review", "fields": [
        {"name": "reason", "label": "Reason", "kind": "text", "required": True,
         "default": "Flagged by workflow"}]},
    "schedule_followup": {"label": "Schedule follow-up action", "fields": [
        {"name": "delay_minutes", "label": "Run after (minutes)", "kind": "number", "required": True,
         "default": 1440},
        {"name": "followup_action", "label": "Then", "kind": "select",
         "options": [list(c) for c in FOLLOWUP_ACTIONS], "required": True, "default": "create_notification"},
        {"name": "message", "label": "Message / reason", "kind": "text", "default": "Follow-up for {filename}"}]},
    "check_expiration": {"label": "Check expiration date", "fields": [
        {"name": "field", "label": "Date field", "kind": "text", "default": "expiration_date", "required": True},
        {"name": "within_days", "label": "Warn when within (days)", "kind": "number", "default": 30,
         "required": True}]},
}


def client_schema(categories, profiles):
    return {
        "triggers": [{"value": v, "label": l, "help": TRIGGER_HELP[v]} for v, l in Workflow.Trigger.choices],
        "conditions": CONDITION_TYPES,
        "actions": ACTION_TYPES,
        "options": {
            "category": [{"value": c.pk, "label": c.name} for c in categories],
            "profile": [{"value": "", "label": "From category"}] + [{"value": k, "label": l} for k, l in profiles],
        },
    }


def _clean_fields(definition, raw_config, errors, where, valid_categories, valid_profiles):
    clean = {}
    for spec in definition["fields"]:
        name, kind = spec["name"], spec["kind"]
        value = raw_config.get(name, spec.get("default", ""))
        if kind == "checkbox":
            clean[name] = bool(value) if value not in ("false", "False", "0") else False
            continue
        value = "" if value is None else value
        if isinstance(value, str):
            value = value.strip()
        if value == "" and spec.get("required"):
            errors.append(f"{where}: “{spec['label']}” is required.")
            continue
        if value == "":
            clean[name] = ""
            continue
        if kind == "number":
            try:
                clean[name] = float(value) if "." in str(value) else int(value)
            except (TypeError, ValueError):
                errors.append(f"{where}: “{spec['label']}” must be a number.")
        elif kind == "category":
            try:
                number = int(value)
            except (TypeError, ValueError):
                number = None
            if number not in valid_categories:
                errors.append(f"{where}: choose a valid category.")
            else:
                clean[name] = number
        elif kind == "profile":
            if value not in valid_profiles:
                errors.append(f"{where}: unknown extraction profile.")
            else:
                clean[name] = value
        elif kind == "select":
            allowed = {o[0] for o in spec["options"]}
            if value not in allowed:
                errors.append(f"{where}: invalid choice for “{spec['label']}”.")
            else:
                clean[name] = value
        elif kind == "date":
            try:
                clean[name] = datetime.strptime(str(value), "%Y-%m-%d").date().isoformat()
            except ValueError:
                errors.append(f"{where}: “{spec['label']}” must be a date (YYYY-MM-DD).")
        else:
            clean[name] = str(value)[:300]
        if name in ("field",) and name in clean and clean[name] and not FIELD_NAME_RE.match(clean[name]):
            errors.append(f"{where}: field names use lowercase letters, digits and underscores.")
    return clean


def validate_definition(trigger_type, trigger_config, conditions, actions, *, valid_categories, valid_profiles):
    """Return (clean_trigger_config, clean_conditions, clean_actions, errors)."""
    errors = []
    if trigger_type not in Workflow.Trigger.values:
        errors.append("Choose a valid trigger.")
    clean_trigger = {}
    if trigger_type == "scheduled":
        mode = (trigger_config or {}).get("mode", "once")
        if mode == "once":
            raw = (trigger_config or {}).get("run_at", "")
            try:
                when = datetime.fromisoformat(raw)
                if timezone.is_naive(when):
                    when = timezone.make_aware(when)
                if when <= timezone.now():
                    errors.append("Scheduled time must be in the future.")
                clean_trigger = {"mode": "once", "run_at": when.isoformat()}
            except (TypeError, ValueError):
                errors.append("Enter the date and time to run.")
        elif mode == "interval":
            try:
                minutes = int((trigger_config or {}).get("interval_minutes"))
                if not 5 <= minutes <= 60 * 24 * 90:
                    raise ValueError
                clean_trigger = {"mode": "interval", "interval_minutes": minutes}
            except (TypeError, ValueError):
                errors.append("Interval must be between 5 minutes and 90 days.")
        else:
            errors.append("Invalid schedule mode.")

    if not isinstance(conditions, list) or len(conditions) > MAX_STEPS:
        errors.append("Too many conditions.")
        conditions = []
    clean_conditions = []
    for i, item in enumerate(conditions, start=1):
        definition = CONDITION_TYPES.get((item or {}).get("type"))
        if not definition:
            errors.append(f"Condition {i}: unknown type.")
            continue
        config = _clean_fields(definition, (item.get("config") or {}), errors, f"Condition {i}",
                               valid_categories, valid_profiles)
        clean_conditions.append({"type": item["type"], "config": config})

    if not isinstance(actions, list) or not actions:
        errors.append("Add at least one action.")
        actions = []
    elif len(actions) > MAX_STEPS:
        errors.append("Too many actions.")
        actions = []
    clean_actions = []
    for i, item in enumerate(actions, start=1):
        definition = ACTION_TYPES.get((item or {}).get("type"))
        if not definition:
            errors.append(f"Action {i}: unknown type.")
            continue
        config = _clean_fields(definition, (item.get("config") or {}), errors, f"Action {i}",
                               valid_categories, valid_profiles)
        clean_actions.append({"type": item["type"], "config": config})
    return clean_trigger, clean_conditions, clean_actions, errors
