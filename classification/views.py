from django.contrib import messages
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, ListView, UpdateView

from accounts.permissions import AdminRequiredMixin, admin_required
from audit.models import AuditLog
from audit.services import log_action

from .forms import CategoryForm
from .models import DocumentCategory


class CategoryListView(AdminRequiredMixin, ListView):
    template_name = "classification/category_list.html"
    context_object_name = "categories"

    def get_queryset(self):
        return DocumentCategory.objects.annotate(doc_count=Count("documents"))


class CategoryCreateView(AdminRequiredMixin, CreateView):
    model = DocumentCategory
    form_class = CategoryForm
    template_name = "classification/category_form.html"
    success_url = reverse_lazy("classification:category_list")

    def form_valid(self, form):
        response = super().form_valid(form)
        log_action(AuditLog.Action.CATEGORY_MANAGED, request=self.request,
                   operation="created", category=self.object.name)
        messages.success(self.request, f"Category “{self.object.name}” created.")
        return response


class CategoryUpdateView(AdminRequiredMixin, UpdateView):
    model = DocumentCategory
    form_class = CategoryForm
    template_name = "classification/category_form.html"
    success_url = reverse_lazy("classification:category_list")

    def form_valid(self, form):
        response = super().form_valid(form)
        log_action(AuditLog.Action.CATEGORY_MANAGED, request=self.request,
                   operation="updated", category=self.object.name,
                   fields=form.changed_data)
        messages.success(self.request, f"Category “{self.object.name}” updated.")
        return response


@admin_required
@require_POST
def category_delete(request, pk):
    category = get_object_or_404(DocumentCategory, pk=pk)
    if category.is_fallback:
        messages.error(request, "The fallback category cannot be deleted.")
    else:
        name = category.name
        category.delete()  # documents keep their data; category becomes empty (SET_NULL)
        log_action(AuditLog.Action.CATEGORY_MANAGED, request=request,
                   operation="deleted", category=name)
        messages.success(request, f"Category “{name}” deleted.")
    return redirect("classification:category_list")
