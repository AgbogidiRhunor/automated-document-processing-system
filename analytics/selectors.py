"""All analytics are computed from real database rows."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.db.models import Avg, Count, Max, Q
from django.db.models.functions import TruncDate
from django.utils import timezone

from accounts.models import User
from documents.models import Document
from processing.models import ProcessingJob
from workflows.models import WorkflowExecution

PRESETS = {"7d": 7, "30d": 30, "90d": 90}
MAX_SPAN_DAYS = 731


@dataclass
class DateRange:
    start: date
    end: date
    preset: str

    @property
    def label(self):
        return f"{self.start:%d %b %Y} – {self.end:%d %b %Y}"

    @property
    def start_dt(self):
        return timezone.make_aware(datetime.combine(self.start, time.min))

    @property
    def end_dt(self):
        return timezone.make_aware(datetime.combine(self.end + timedelta(days=1), time.min))

    @property
    def days(self):
        return [self.start + timedelta(days=i) for i in range((self.end - self.start).days + 1)]

    @property
    def query(self):
        if self.preset == "custom":
            return f"range=custom&start={self.start.isoformat()}&end={self.end.isoformat()}"
        return f"range={self.preset}"


def parse_range(params):
    today = timezone.localdate()
    preset = params.get("range", "30d")
    if preset == "custom":
        try:
            start = date.fromisoformat(params.get("start", ""))
            end = date.fromisoformat(params.get("end", ""))
            if start > end:
                start, end = end, start
            if (end - start).days < MAX_SPAN_DAYS:
                return DateRange(start, end, "custom")
        except ValueError:
            pass
        preset = "30d"
    days = PRESETS.get(preset, 30)
    preset = preset if preset in PRESETS else "30d"
    return DateRange(today - timedelta(days=days - 1), today, preset)


def _docs(user, r):
    qs = Document.objects.filter(uploaded_at__gte=r.start_dt, uploaded_at__lt=r.end_dt)
    return qs.filter(owner=user) if user is not None else qs


def _jobs(user, r):
    qs = ProcessingJob.objects.filter(finished_at__gte=r.start_dt, finished_at__lt=r.end_dt)
    return qs.filter(document__owner=user) if user is not None else qs


def _series(r, counts):
    return [counts.get(d, 0) for d in r.days]


def _by_day(qs, field):
    rows = qs.annotate(day=TruncDate(field)).values("day").annotate(n=Count("id")).order_by("day")
    return {row["day"]: row["n"] for row in rows}


def _breakdown(qs, field, label_map=None, empty="Uncategorized"):
    rows = qs.values(field).annotate(n=Count("id")).order_by("-n")
    out = []
    for row in rows:
        value = row[field]
        label = (label_map or {}).get(value, value) if value not in (None, "") else empty
        out.append({"label": str(label), "value": row["n"]})
    return out


def overview(user, r):
    docs = _docs(user, r)
    S = Document.Status
    counts = {row["status"]: row["n"] for row in docs.values("status").annotate(n=Count("id"))}
    completed, failed, review = counts.get(S.COMPLETED, 0), counts.get(S.FAILED, 0), counts.get(S.REQUIRES_REVIEW, 0)
    finished = completed + failed + review
    pending = sum(counts.get(s, 0) for s in (S.PENDING, S.QUEUED, S.PROCESSING))
    avg = docs.filter(status__in=[S.COMPLETED, S.REQUIRES_REVIEW]).aggregate(a=Avg("processing_duration"))["a"]
    return {
        "total": sum(counts.values()), "completed": completed, "failed": failed, "review": review,
        "pending": pending, "avg_duration": avg,
        "success_rate": round(completed / finished * 100, 1) if finished else None,
        "status_counts": counts,
    }


def user_stats(user, r):
    docs = _docs(user, r)
    jobs = _jobs(user, r)
    uploads = _by_day(docs, "uploaded_at")
    done = _by_day(jobs.filter(status__in=["completed", "requires_review"]), "finished_at")
    failed = _by_day(jobs.filter(status="failed"), "finished_at")
    status_labels = dict(Document.Status.choices)
    return {
        "overview": overview(user, r),
        "labels": [d.strftime("%d %b") for d in r.days],
        "uploads_series": _series(r, uploads),
        "processed_series": _series(r, done),
        "failed_series": _series(r, failed),
        "by_category": _breakdown(docs, "category__name"),
        "by_file_type": _breakdown(docs, "file_type", empty="Unknown"),
        "by_status": _breakdown(docs, "status", status_labels),
        "recent_jobs": ProcessingJob.objects.filter(document__owner=user).select_related("document")[:8],
        "recent_docs": Document.objects.filter(owner=user).select_related("category")[:6],
    }


def admin_stats(r):
    jobs = _jobs(None, r)
    docs = _docs(None, r)
    base = user_stats_core(None, r)
    ocr_avg = jobs.filter(ocr_used=True, ocr_duration__isnull=False).aggregate(a=Avg("ocr_duration"))["a"]
    wf = WorkflowExecution.objects.filter(is_test=False, created_at__gte=r.start_dt, created_at__lt=r.end_dt)
    wf_status = _breakdown(wf, "status", dict(WorkflowExecution.Status.choices))
    top_workflows = list(wf.values("workflow__name").annotate(n=Count("id")).order_by("-n")[:8])
    failing_types = _breakdown(jobs.filter(status="failed"), "document__file_type", empty="Unknown")
    top_users = list(
        docs.values("owner__username").annotate(n=Count("id"), last=Max("uploaded_at")).order_by("-n")[:10]
    )
    processed_cats = _breakdown(
        docs.filter(status__in=["completed", "requires_review"]), "category__name"
    )[:8]
    failure_trend = _series(r, _by_day(jobs.filter(status="failed"), "finished_at"))
    return {
        **base,
        "users_total": User.objects.count(),
        "users_active": User.objects.filter(is_active=True).count(),
        "users_new": User.objects.filter(date_joined__gte=r.start_dt, date_joined__lt=r.end_dt).count(),
        "jobs_total": jobs.count(),
        "avg_ocr_duration": ocr_avg,
        "workflow_status": wf_status,
        "top_workflows": [{"label": w["workflow__name"], "value": w["n"]} for w in top_workflows],
        "failing_types": failing_types,
        "top_users": [{"label": u["owner__username"], "value": u["n"], "last": u["last"]} for u in top_users],
        "processed_categories": processed_cats,
        "failure_trend": failure_trend,
        "workflow_total": wf.count(),
    }


def user_stats_core(user, r):
    """Same shape as user_stats but without per-user recent lists."""
    docs = _docs(user, r)
    jobs = _jobs(user, r)
    status_labels = dict(Document.Status.choices)
    return {
        "overview": overview(user, r),
        "labels": [d.strftime("%d %b") for d in r.days],
        "uploads_series": _series(r, _by_day(docs, "uploaded_at")),
        "processed_series": _series(r, _by_day(jobs.filter(status__in=["completed", "requires_review"]), "finished_at")),
        "failed_series": _series(r, _by_day(jobs.filter(status="failed"), "finished_at")),
        "by_category": _breakdown(docs, "category__name"),
        "by_file_type": _breakdown(docs, "file_type", empty="Unknown"),
        "by_status": _breakdown(docs, "status", status_labels),
        "recent_jobs": ProcessingJob.objects.select_related("document", "document__owner")[:10],
    }


def _donut(items):
    return {"type": "doughnut", "labels": [i["label"] for i in items],
            "datasets": [{"data": [i["value"] for i in items]}]}


def _bar(items, label, horizontal=False):
    return {"type": "bar", "horizontal": horizontal, "labels": [i["label"] for i in items],
            "datasets": [{"label": label, "data": [i["value"] for i in items]}]}


def chart_payload(stats, *, admin=False):
    """Chart.js configs (plain data) for the templates' <canvas data-chart=...> elements."""
    charts = {
        "time": {"type": "line", "labels": stats["labels"], "datasets": [
            {"label": "Uploaded", "data": stats["uploads_series"]},
            {"label": "Processed", "data": stats["processed_series"]},
            {"label": "Failed", "data": stats["failed_series"]}]},
        "category": _donut(stats["by_category"]),
        "filetype": _donut(stats["by_file_type"]),
        "status": _bar(stats["by_status"], "Documents"),
        "outcome": {"type": "bar", "stacked": True, "labels": stats["labels"], "datasets": [
            {"label": "Succeeded", "data": stats["processed_series"]},
            {"label": "Failed", "data": stats["failed_series"]}]},
    }
    if admin:
        charts.update({
            "workflows": _bar(stats["workflow_status"], "Executions"),
            "top_workflows": _bar(stats["top_workflows"], "Executions", horizontal=True),
            "failing_types": _bar(stats["failing_types"], "Failed jobs"),
            "processed_categories": _donut(stats["processed_categories"]),
            "failure_trend": {"type": "line", "labels": stats["labels"],
                              "datasets": [{"label": "Failed jobs", "data": stats["failure_trend"]}]},
        })
    return charts
