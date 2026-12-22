from django.db.models import Q
from django.views.generic import ListView

from accounts.permissions import AdminRequiredMixin
from core.views import QuerystringMixin

from .models import AuditLog


class AuditLogListView(AdminRequiredMixin, QuerystringMixin, ListView):
    template_name = "audit/log_list.html"
    context_object_name = "logs"
    paginate_by = 30

    def get_queryset(self):
        qs = AuditLog.objects.select_related("user")
        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(
                Q(username_snapshot__icontains=q)
                | Q(document_name__icontains=q)
                | Q(ip_address__startswith=q)
            )
        action = self.request.GET.get("action")
        if action in AuditLog.Action.values:
            qs = qs.filter(action=action)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["actions"] = AuditLog.Action.choices
        return context
