"""Administrator CRUD for extraction rules."""
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, ListView, UpdateView

from accounts.permissions import AdminRequiredMixin, admin_required
from audit.models import AuditLog
from audit.services import log_action
from classification.models import DocumentCategory

from .forms import ExtractionRuleForm
from .models import ExtractionRule
from .services.profiles import BUILTIN_PROFILES


class RuleListView(AdminRequiredMixin, ListView):
    template_name = "extraction/rule_list.html"
    context_object_name = "rules"

    def get_queryset(self):
        qs = ExtractionRule.objects.all()
        profile = self.request.GET.get("profile")
        if profile in DocumentCategory.Profile.values:
            qs = qs.filter(profile=profile)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["profiles"] = DocumentCategory.Profile.choices
        context["builtin"] = [
            {"key": p.key, "label": p.label,
             "fields": [(f.name, f.label, f.type, f.required) for f in p.fields]}
            for p in BUILTIN_PROFILES.values()
        ]
        return context


class RuleCreateView(AdminRequiredMixin, CreateView):
    model = ExtractionRule
    form_class = ExtractionRuleForm
    template_name = "extraction/rule_form.html"
    success_url = reverse_lazy("extraction:rule_list")

    def form_valid(self, form):
        response = super().form_valid(form)
        log_action(AuditLog.Action.RULE_MANAGED, request=self.request, operation="created",
                   rule=str(self.object))
        messages.success(self.request, "Extraction rule created.")
        return response


class RuleUpdateView(AdminRequiredMixin, UpdateView):
    model = ExtractionRule
    form_class = ExtractionRuleForm
    template_name = "extraction/rule_form.html"
    success_url = reverse_lazy("extraction:rule_list")

    def form_valid(self, form):
        response = super().form_valid(form)
        log_action(AuditLog.Action.RULE_MANAGED, request=self.request, operation="updated",
                   rule=str(self.object), fields=form.changed_data)
        messages.success(self.request, "Extraction rule updated.")
        return response


@admin_required
@require_POST
def rule_delete(request, pk):
    rule = get_object_or_404(ExtractionRule, pk=pk)
    label = str(rule)
    rule.delete()
    log_action(AuditLog.Action.RULE_MANAGED, request=request, operation="deleted", rule=label)
    messages.success(request, "Extraction rule deleted.")
    return redirect("extraction:rule_list")
