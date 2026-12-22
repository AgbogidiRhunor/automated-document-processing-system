from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from audit.models import AuditLog
from audit.services import log_action
from classification.models import DocumentCategory
from documents.models import Document
from documents.selectors import visible_documents

from .engine.runner import run_test
from .models import ScheduledFollowUp, Workflow, WorkflowExecution
from .schema import ACTION_TYPES, CONDITION_TYPES, client_schema
from .services import refresh_schedule, save_workflow


def _check_allowed(user):
    if not (user.is_administrator or settings.ALLOW_USER_WORKFLOWS):
        raise PermissionDenied


def _get_workflow(user, pk):
    workflow = get_object_or_404(Workflow.objects.select_related("owner"), pk=pk)
    if not user.is_administrator and workflow.owner_id != user.pk:
        raise Http404
    return workflow


@login_required
def workflow_list(request):
    qs = Workflow.objects.select_related("owner").annotate(
        exec_count=Count("executions", filter=Q(executions__is_test=False)),
        action_count=Count("actions", distinct=True),
    )
    scope_all = request.user.is_administrator and request.GET.get("scope") == "all"
    if not scope_all:
        qs = qs.filter(owner=request.user)
    return render(request, "workflows/list.html", {
        "workflows": qs, "scope_all": scope_all,
        "can_create": request.user.is_administrator or settings.ALLOW_USER_WORKFLOWS,
        "trigger_labels": dict(Workflow.Trigger.choices),
    })


@login_required
def workflow_detail(request, pk):
    workflow = _get_workflow(request.user, pk)
    executions = workflow.executions.select_related("document")
    stats = {r["status"]: r["n"] for r in
             workflow.executions.filter(is_test=False).values("status").annotate(n=Count("id"))}
    page = Paginator(executions, 20).get_page(request.GET.get("page"))
    documents = visible_documents(request.user)
    if not workflow.is_global and request.user.is_administrator:
        documents = documents.filter(owner=workflow.owner)
    return render(request, "workflows/detail.html", {
        "workflow": workflow, "page_obj": page, "executions": page.object_list, "stats": stats,
        "test_documents": documents.order_by("-uploaded_at")[:50],
        "followups": ScheduledFollowUp.objects.filter(workflow=workflow, status="pending")[:10],
        "condition_labels": {k: v["label"] for k, v in CONDITION_TYPES.items()},
        "action_labels": {k: v["label"] for k, v in ACTION_TYPES.items()},
        "trigger_label": dict(Workflow.Trigger.choices)[workflow.trigger_type],
    })


def _builder_context(request, echo, errors, workflow=None):
    categories = DocumentCategory.objects.filter(is_active=True)
    return {
        "workflow": workflow, "errors": errors,
        "schema": client_schema(categories, DocumentCategory.Profile.choices),
        "initial": echo, "can_global": request.user.is_administrator,
    }


@login_required
def workflow_create(request):
    _check_allowed(request.user)
    if request.method == "POST":
        workflow, errors, echo = save_workflow(request.user, request.POST, request=request)
        if workflow:
            messages.success(request, f"Workflow “{workflow.name}” created.")
            return redirect("workflows:detail", pk=workflow.pk)
        return render(request, "workflows/builder.html", _builder_context(request, echo, errors), status=400)
    echo = {"name": "", "description": "", "trigger_type": "processing_completed", "trigger_config": {},
            "conditions": [], "actions": [], "is_active": False, "is_global": False}
    return render(request, "workflows/builder.html", _builder_context(request, echo, []))


@login_required
def workflow_edit(request, pk):
    workflow = _get_workflow(request.user, pk)
    if request.method == "POST":
        saved, errors, echo = save_workflow(request.user, request.POST, instance=workflow, request=request)
        if saved:
            messages.success(request, "Workflow saved.")
            return redirect("workflows:detail", pk=saved.pk)
        return render(request, "workflows/builder.html",
                      _builder_context(request, echo, errors, workflow), status=400)
    echo = {
        "name": workflow.name, "description": workflow.description,
        "trigger_type": workflow.trigger_type, "trigger_config": workflow.trigger_config,
        "conditions": workflow.conditions,
        "actions": [{"type": a.action_type, "config": a.config} for a in workflow.actions.all()],
        "is_active": workflow.is_active, "is_global": workflow.is_global,
    }
    return render(request, "workflows/builder.html", _builder_context(request, echo, [], workflow))


@login_required
@require_POST
def workflow_toggle(request, pk):
    workflow = _get_workflow(request.user, pk)
    workflow.is_active = not workflow.is_active
    workflow.save(update_fields=["is_active", "updated_at"])
    refresh_schedule(workflow)
    log_action(AuditLog.Action.WORKFLOW_CHANGED, request=request, workflow=workflow.name,
               operation="activated" if workflow.is_active else "deactivated")
    messages.success(request, f"Workflow {'activated' if workflow.is_active else 'deactivated'}.")
    return redirect(request.POST.get("next") or "workflows:list")


@login_required
@require_POST
def workflow_delete(request, pk):
    workflow = _get_workflow(request.user, pk)
    name = workflow.name
    workflow.delete()
    log_action(AuditLog.Action.WORKFLOW_CHANGED, request=request, workflow=name, operation="deleted")
    messages.success(request, f"Workflow “{name}” deleted.")
    return redirect("workflows:list")


@login_required
@require_POST
def workflow_test(request, pk):
    workflow = _get_workflow(request.user, pk)
    document = visible_documents(request.user, include_all=True).filter(pk=request.POST.get("document") or None).first()
    if document is None:
        messages.error(request, "Choose a document to test with.")
        return redirect("workflows:detail", pk=pk)
    execution = run_test(workflow, document, request.user)
    return redirect("workflows:execution", pk=execution.pk)


@login_required
def execution_detail(request, pk):
    execution = get_object_or_404(WorkflowExecution.objects.select_related("workflow", "document"), pk=pk)
    _get_workflow(request.user, execution.workflow_id)
    return render(request, "workflows/execution_detail.html", {
        "execution": execution, "workflow": execution.workflow,
        "condition_labels": {k: v["label"] for k, v in CONDITION_TYPES.items()},
        "action_labels": {k: v["label"] for k, v in ACTION_TYPES.items()},
    })
