from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import render

from accounts.permissions import admin_required
from audit.models import AuditLog

from . import exports, selectors


@login_required
def dashboard(request):
    r = selectors.parse_range(request.GET)
    stats = selectors.user_stats(request.user, r)
    return render(request, "analytics/dashboard.html", {
        "r": r, "stats": stats, "charts": selectors.chart_payload(stats)})


@login_required
def report(request):
    r = selectors.parse_range(request.GET)
    stats = selectors.user_stats(request.user, r)
    return render(request, "analytics/report.html", {
        "r": r, "stats": stats, "charts": selectors.chart_payload(stats)})


@login_required
def export(request, fmt):
    r = selectors.parse_range(request.GET)
    kind = request.GET.get("report", "summary")
    name = f"adps-{kind}-{r.start}-{r.end}"
    if kind == "documents":
        if fmt != "csv":
            raise Http404
        return exports.documents_csv(selectors._docs(request.user, r), name)
    stats = selectors.user_stats(request.user, r)
    sections = exports.summary_sections(stats)
    if fmt == "csv":
        return exports.summary_csv("ADPS processing summary", r, sections, name)
    if fmt == "pdf":
        return exports.summary_pdf("ADPS processing summary", r, sections, name)
    raise Http404


@admin_required
def admin_dashboard(request):
    r = selectors.parse_range(request.GET)
    stats = selectors.admin_stats(r)
    recent_activity = AuditLog.objects.select_related("user")[:12]
    return render(request, "analytics/admin_dashboard.html", {
        "r": r, "stats": stats, "recent_activity": recent_activity,
        "charts": selectors.chart_payload(stats, admin=True),
    })


@admin_required
def admin_export(request, fmt):
    r = selectors.parse_range(request.GET)
    kind = request.GET.get("report", "summary")
    name = f"adps-admin-{kind}-{r.start}-{r.end}"
    if kind == "documents":
        if fmt != "csv":
            raise Http404
        return exports.documents_csv(selectors._docs(None, r), name, include_owner=True)
    stats = selectors.admin_stats(r)
    sections = exports.summary_sections(stats, admin=True)
    if fmt == "csv":
        return exports.summary_csv("ADPS system summary", r, sections, name)
    if fmt == "pdf":
        return exports.summary_pdf("ADPS system summary", r, sections, name)
    raise Http404
