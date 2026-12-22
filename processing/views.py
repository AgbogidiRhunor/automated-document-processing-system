import json
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Count, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import ListView

from accounts.permissions import AdminRequiredMixin, admin_required
from audit.models import AuditLog
from core.views import QuerystringMixin
from documents.models import Document
from documents.selectors import get_document_for_user

from .models import ProcessingJob, ProcessingReport
from .services.jobs import ActiveJobExists
from .services.retry import retry_document


class HistoryView(LoginRequiredMixin, QuerystringMixin, ListView):
    template_name = "processing/history.html"
    context_object_name = "jobs"
    paginate_by = 25

    def _scope_all(self):
        return self.request.user.is_administrator and self.request.GET.get("scope") == "all"

    def get_queryset(self):
        qs = ProcessingJob.objects.select_related("document", "document__category", "document__owner")
        if not self._scope_all():
            qs = qs.filter(document__owner=self.request.user)
        status = self.request.GET.get("status")
        if status in ProcessingJob.Status.values:
            qs = qs.filter(status=status)
        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(document__original_filename__icontains=q)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(statuses=ProcessingJob.Status.choices, scope_all=self._scope_all(), tab="jobs")
        return context


class ActivityView(LoginRequiredMixin, QuerystringMixin, ListView):
    """The user's own audit trail (read-only)."""

    template_name = "processing/activity.html"
    context_object_name = "logs"
    paginate_by = 30

    def get_queryset(self):
        return AuditLog.objects.filter(user=self.request.user).exclude(
            action__in=[AuditLog.Action.LOGIN_FAILED])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["tab"] = "activity"
        return context


@login_required
def job_detail(request, pk):
    job = get_object_or_404(ProcessingJob.objects.select_related("document", "triggered_by"), pk=pk)
    get_document_for_user(request.user, job.document_id)  # 404 unless owner/admin
    return render(request, "processing/job_detail.html", {
        "job": job, "document": job.document, "logs": job.logs.all(),
    })


@login_required
@require_POST
def retry(request, pk):
    job = get_object_or_404(ProcessingJob.objects.select_related("document"), pk=pk)
    document = get_document_for_user(request.user, job.document_id)
    try:
        new_job = retry_document(document, request.user, request)
    except ActiveJobExists:
        messages.warning(request, "This document is already being processed.")
    else:
        messages.success(request, f"Retry queued as attempt #{new_job.attempt}.")
    return redirect(request.POST.get("next") or "processing:history")


class MonitorView(AdminRequiredMixin, QuerystringMixin, ListView):
    template_name = "processing/monitor.html"
    context_object_name = "jobs"
    paginate_by = 30

    def get_queryset(self):
        qs = ProcessingJob.objects.select_related("document", "document__owner")
        p = self.request.GET
        if p.get("status") in ProcessingJob.Status.values:
            qs = qs.filter(status=p["status"])
        if p.get("file_type"):
            qs = qs.filter(document__file_type=p["file_type"])
        if p.get("q"):
            qs = qs.filter(Q(document__original_filename__icontains=p["q"])
                           | Q(document__owner__username__icontains=p["q"]))
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        since = timezone.now() - timedelta(days=30)
        failures = (ProcessingJob.objects.filter(status="failed", created_at__gte=since)
                    .values("error").annotate(n=Count("id")).order_by("-n")[:10])
        context.update(
            statuses=ProcessingJob.Status.choices,
            file_types=Document.objects.order_by().values_list("file_type", flat=True).distinct(),
            recurring_failures=[{"error": f["error"][:160] or "(no message)", "n": f["n"]} for f in failures],
            counts={r["status"]: r["n"] for r in
                    ProcessingJob.objects.values("status").annotate(n=Count("id"))},
        )
        return context


@login_required
def report_detail(request, pk):
    report = get_object_or_404(ProcessingReport.objects.select_related("document"), pk=pk)
    document = get_document_for_user(request.user, report.document_id)
    return render(request, "processing/report_detail.html", {"report": report, "document": document})


@login_required
def report_download(request, pk):
    report = get_object_or_404(ProcessingReport.objects.select_related("document"), pk=pk)
    get_document_for_user(request.user, report.document_id)
    response = HttpResponse(json.dumps(report.content, indent=2, ensure_ascii=False, default=str),
                            content_type="application/json")
    response["Content-Disposition"] = f'attachment; filename="report-{report.pk}.json"'
    response["X-Content-Type-Options"] = "nosniff"
    return response
