"""Workflow dispatch and execution."""
import logging
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from audit.models import AuditLog
from audit.services import log_action
from documents.models import Document
from workflows.models import ScheduledFollowUp, Workflow, WorkflowExecution

from . import actions as action_module
from . import conditions as condition_module
from .context import ActionError, Ctx

logger = logging.getLogger(__name__)


def _applicable_workflows(event, document):
    return Workflow.objects.filter(is_active=True, trigger_type=event).filter(
        Q(owner_id=document.owner_id) | Q(is_global=True)
    )


def create_execution(workflow, document, event, suffix, *, is_test=False):
    """Create a PENDING execution. Returns None if this exact one already exists
    (idempotency key), so duplicate events cannot run a workflow twice."""
    key = None if is_test else f"{workflow.pk}:{document.pk}:{event}:{suffix}"
    try:
        with transaction.atomic():
            return WorkflowExecution.objects.create(
                workflow=workflow, document=document, document_name=document.original_filename,
                trigger_event=event, is_test=is_test, idempotency_key=key,
            )
    except IntegrityError:
        return None


def dispatch_event(event, document, suffix):
    """Create + enqueue executions for every active workflow matching the event."""
    from workflows.tasks import execute_workflow

    created = 0
    for workflow in _applicable_workflows(event, document):
        execution = create_execution(workflow, document, event, suffix)
        if execution is None:
            continue
        created += 1
        transaction.on_commit(lambda pk=execution.pk: execute_workflow.delay(pk))
    return created


def run_execution(execution_id):
    """Run a PENDING execution (idempotent: only one worker can claim it)."""
    with transaction.atomic():
        execution = (WorkflowExecution.objects.select_for_update(of=("self",))
                     .select_related("workflow", "document", "document__owner", "document__category")
                     .filter(pk=execution_id).first())
        if execution is None or execution.status != WorkflowExecution.Status.PENDING:
            return None
        execution.status = WorkflowExecution.Status.RUNNING
        execution.started_at = timezone.now()
        execution.save(update_fields=["status", "started_at"])
    return _run(execution, dry_run=execution.is_test)


def run_test(workflow, document, user=None):
    """Synchronous dry run: real condition evaluation, actions only described."""
    execution = create_execution(workflow, document, workflow.trigger_type, "test", is_test=True)
    execution.status = WorkflowExecution.Status.RUNNING
    execution.started_at = timezone.now()
    execution.save(update_fields=["status", "started_at"])
    return _run(execution, dry_run=True, log_user=user)


def _run(execution, *, dry_run, log_user=None):
    workflow, document = execution.workflow, execution.document
    if document is None:
        return _finish(execution, WorkflowExecution.Status.SKIPPED, error="The document no longer exists.")
    document.refresh_from_db()
    ctx = Ctx(document=document, workflow=workflow, execution=execution, dry_run=dry_run)

    matched, results = condition_module.evaluate(workflow.conditions or [], ctx)
    execution.condition_results = results
    if not matched:
        return _finish(execution, WorkflowExecution.Status.SKIPPED)

    steps, failed_message = [], ""
    for action in workflow.actions.all():
        handler = action_module.REGISTRY.get(action.action_type)
        step = {"order": action.order + 1, "type": action.action_type}
        if handler is None:
            step.update(status="failed", message="Unknown action type.")
            steps.append(step)
            failed_message = "Unknown action type."
            break
        try:
            message = handler(ctx, action.config or {})
            step.update(status="dry_run" if dry_run else "success", message=message)
        except ActionError as exc:
            step.update(status="failed", message=str(exc))
            failed_message = str(exc)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Workflow action %s failed", action.action_type)
            step.update(status="failed", message=f"Unexpected error: {exc}")
            failed_message = str(exc)
        steps.append(step)
        if failed_message:
            break
        document.refresh_from_db()
        ctx.document = document
    execution.steps = steps
    status = WorkflowExecution.Status.FAILED if failed_message else WorkflowExecution.Status.SUCCESS
    return _finish(execution, status, error=failed_message, log_user=log_user)


def _finish(execution, status, *, error="", log_user=None):
    execution.status = status
    execution.error = error
    execution.finished_at = timezone.now()
    execution.save()
    if not execution.is_test:
        Workflow.objects.filter(pk=execution.workflow_id).update(last_run_at=execution.finished_at)
        log_action(AuditLog.Action.WORKFLOW_EXECUTED, user=None, document=execution.document,
                   workflow=execution.workflow.name, status=status, event=execution.trigger_event)
    return execution


# --------------------------------------------------------------- scheduling
def compute_next_run(workflow, *, after=None):
    config = workflow.trigger_config or {}
    now = after or timezone.now()
    if config.get("mode") == "interval":
        return now + timedelta(minutes=int(config["interval_minutes"]))
    if config.get("mode") == "once":
        from datetime import datetime

        when = datetime.fromisoformat(config["run_at"])
        if timezone.is_naive(when):
            when = timezone.make_aware(when)
        return when if (workflow.last_run_at is None and when > now - timedelta(days=1)) else None
    return None


def run_scheduled_workflows(limit_docs=500):
    """Called by Celery beat. Creates executions for due scheduled workflows."""
    from workflows.tasks import execute_workflow

    now = timezone.now()
    due_ids = list(Workflow.objects.filter(is_active=True, trigger_type="scheduled",
                                           next_run_at__lte=now).values_list("pk", flat=True))
    total = 0
    for workflow_id in due_ids:
        with transaction.atomic():
            workflow = (Workflow.objects.select_for_update(skip_locked=True)
                        .filter(pk=workflow_id, is_active=True, next_run_at__lte=now).first())
            if workflow is None:
                continue
            slot = workflow.next_run_at.isoformat()
            docs = Document.objects.filter(status__in=[Document.Status.COMPLETED, Document.Status.REQUIRES_REVIEW,
                                                       Document.Status.FAILED])
            if not workflow.is_global:
                docs = docs.filter(owner_id=workflow.owner_id)
            docs = docs.select_related("owner", "category").order_by("-uploaded_at")[:limit_docs]
            for document in docs:
                ctx = Ctx(document=document, workflow=workflow, dry_run=True)
                matched, _ = condition_module.evaluate(workflow.conditions or [], ctx)
                if not matched:
                    continue
                execution = create_execution(workflow, document, "scheduled", slot)
                if execution:
                    total += 1
                    transaction.on_commit(lambda pk=execution.pk: execute_workflow.delay(pk))
            workflow.last_run_at = now
            workflow.next_run_at = (compute_next_run(workflow, after=now)
                                    if (workflow.trigger_config or {}).get("mode") == "interval" else None)
            workflow.save(update_fields=["last_run_at", "next_run_at"])
    return total


def run_due_followups():
    now = timezone.now()
    count = 0
    ids = list(ScheduledFollowUp.objects.filter(status="pending", run_at__lte=now).values_list("pk", flat=True)[:200])
    for pk in ids:
        with transaction.atomic():
            followup = (ScheduledFollowUp.objects.select_for_update(skip_locked=True)
                        .select_related("workflow", "document", "document__owner", "document__category")
                        .filter(pk=pk, status="pending").first())
            if followup is None:
                continue
            handler = action_module.REGISTRY.get(followup.action_type)
            ctx = Ctx(document=followup.document, workflow=followup.workflow)
            try:
                if handler is None:
                    raise ActionError("Unknown follow-up action.")
                followup.result = handler(ctx, _followup_config(followup))
                followup.status = ScheduledFollowUp.Status.DONE
            except Exception as exc:  # noqa: BLE001
                followup.result = f"Failed: {exc}"
                followup.status = ScheduledFollowUp.Status.FAILED
            followup.executed_at = timezone.now()
            followup.save()
            count += 1
    return count


def _followup_config(followup):
    config = dict(followup.config or {})
    if followup.action_type == "create_notification":
        return {"title": config.get("title") or "Follow-up", "message": config.get("message", "")}
    if followup.action_type == "flag_review":
        return {"reason": config.get("reason") or "Follow-up review"}
    return {"flag_on_failure": True}
