"""Saving workflow definitions (shared by the builder view and tests)."""
import json

from django.db import transaction

from audit.models import AuditLog
from audit.services import log_action
from classification.models import DocumentCategory
from workflows.engine.runner import compute_next_run
from workflows.models import Workflow, WorkflowAction
from workflows.schema import validate_definition


def parse_json_field(raw, default):
    try:
        value = json.loads(raw) if raw else default
    except json.JSONDecodeError:
        return default
    return value if isinstance(value, type(default)) else default


def save_workflow(user, post, *, instance=None, request=None):
    """Validate + persist. Returns (workflow, errors, echo) where echo is the
    submitted definition so the builder can redisplay it on errors."""
    name = (post.get("name") or "").strip()
    description = (post.get("description") or "").strip()[:300]
    trigger_type = post.get("trigger_type", "")
    trigger_config = parse_json_field(post.get("trigger_config"), {})
    conditions = parse_json_field(post.get("conditions"), [])
    actions = parse_json_field(post.get("actions"), [])
    echo = {"name": name, "description": description, "trigger_type": trigger_type,
            "trigger_config": trigger_config, "conditions": conditions, "actions": actions,
            "is_active": bool(post.get("is_active")), "is_global": bool(post.get("is_global"))}

    valid_categories = set(DocumentCategory.objects.values_list("pk", flat=True))
    clean_trigger, clean_conditions, clean_actions, errors = validate_definition(
        trigger_type, trigger_config, conditions, actions,
        valid_categories=valid_categories, valid_profiles=set(DocumentCategory.Profile.values),
    )
    if not name:
        errors.insert(0, "Give the workflow a name.")
    if errors:
        return None, errors, echo

    with transaction.atomic():
        workflow = instance or Workflow(owner=user)
        workflow.name, workflow.description = name[:120], description
        workflow.trigger_type = trigger_type
        workflow.trigger_config = clean_trigger
        workflow.conditions = clean_conditions
        workflow.is_active = echo["is_active"]
        workflow.is_global = echo["is_global"] and user.is_administrator
        workflow.save()
        workflow.actions.all().delete()
        WorkflowAction.objects.bulk_create([
            WorkflowAction(workflow=workflow, order=i, action_type=a["type"], config=a["config"])
            for i, a in enumerate(clean_actions)
        ])
        refresh_schedule(workflow)
        log_action(AuditLog.Action.WORKFLOW_CHANGED, user=user, request=request,
                   workflow=workflow.name, operation="updated" if instance else "created")
    return workflow, [], echo


def refresh_schedule(workflow):
    if workflow.trigger_type == "scheduled" and workflow.is_active:
        workflow.next_run_at = compute_next_run(workflow)
    else:
        workflow.next_run_at = None
    workflow.save(update_fields=["next_run_at"])
