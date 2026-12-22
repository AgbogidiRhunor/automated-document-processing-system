import json

from django.test import TestCase
from django.urls import reverse
from datetime import timedelta

from django.utils import timezone

from classification.models import DocumentCategory
from core.testing import INVOICE_TEXT, make_user, pdf_bytes, upload
from documents.models import Collection, Document
from documents.services.upload import handle_upload
from workflows.engine import runner
from workflows.models import ScheduledFollowUp, Workflow, WorkflowAction, WorkflowExecution
from workflows.services import save_workflow


def make_workflow(user, trigger="processing_completed", conditions=(), actions=(), active=True, **extra):
    wf = Workflow.objects.create(owner=user, name="WF", trigger_type=trigger, is_active=active,
                                 conditions=list(conditions), **extra)
    for i, (kind, config) in enumerate(actions):
        WorkflowAction.objects.create(workflow=wf, order=i, action_type=kind, config=config)
    return wf


class WorkflowEngineTests(TestCase):
    def setUp(self):
        self.user = make_user("alice")
        self.invoices = DocumentCategory.objects.get(name="Invoices")

    def upload_invoice(self):
        with self.captureOnCommitCallbacks(execute=True):
            doc = handle_upload(self.user, upload("inv.pdf", pdf_bytes(INVOICE_TEXT))).document
        return Document.objects.get(pk=doc.pk)

    def test_example_invoice_workflow_runs_end_to_end(self):
        """Spec example: uploaded + category is Invoice -> validate, collection, notify."""
        make_workflow(self.user, "document_uploaded",
                      conditions=[{"type": "category_equals", "config": {"category": self.invoices.pk}}],
                      actions=[("validate_fields", {"fields": "invoice_number,total_amount", "flag_on_failure": True}),
                               ("move_to_collection", {"collection_name": "Invoices 2024"}),
                               ("generate_report", {}),
                               ("create_notification", {"title": "Invoice {invoice_number} ready", "message": "{filename}"})])
        doc = self.upload_invoice()
        execution = WorkflowExecution.objects.get()
        self.assertEqual(execution.status, "success", execution.steps)
        self.assertEqual([s["status"] for s in execution.steps], ["success"] * 4)
        doc.refresh_from_db()
        self.assertEqual(doc.collection.name, "Invoices 2024")
        self.assertEqual(doc.reports.count(), 1)
        self.assertTrue(self.user.notifications.filter(title="Invoice INV-2024-001 ready").exists())

    def test_conditions_not_met_are_skipped(self):
        other = DocumentCategory.objects.get(name="Contracts")
        make_workflow(self.user, "processing_completed",
                      conditions=[{"type": "category_equals", "config": {"category": other.pk}}],
                      actions=[("flag_review", {"reason": "x"})])
        self.upload_invoice()
        self.assertEqual(WorkflowExecution.objects.get().status, "skipped")

    def test_amount_and_field_conditions(self):
        make_workflow(self.user, "processing_completed",
                      conditions=[{"type": "amount_gt", "config": {"field": "total_amount", "value": 1000}},
                                  {"type": "field_matches", "config": {"field": "vendor_name", "operator": "contains", "value": "acme"}},
                                  {"type": "date_in_range", "config": {"field": "invoice_date", "start": "2024-01-01", "end": "2024-12-31"}}],
                      actions=[("flag_review", {"reason": "Big invoice"})])
        doc = self.upload_invoice()
        self.assertEqual(WorkflowExecution.objects.get().status, "success")
        doc.refresh_from_db()
        self.assertEqual(doc.status, "requires_review")
        self.assertIn("Big invoice", doc.review_reason)

    def test_inactive_workflows_do_not_run(self):
        make_workflow(self.user, "processing_completed", actions=[("flag_review", {"reason": "x"})], active=False)
        self.upload_invoice()
        self.assertEqual(WorkflowExecution.objects.count(), 0)

    def test_other_users_workflows_do_not_run_but_global_do(self):
        bob = make_user("bob")
        make_workflow(bob, "processing_completed", actions=[("flag_review", {"reason": "x"})])
        make_workflow(bob, "processing_completed", actions=[("generate_report", {})], is_global=True)
        self.upload_invoice()
        self.assertEqual(WorkflowExecution.objects.count(), 1)

    def test_duplicate_events_do_not_duplicate_executions(self):
        make_workflow(self.user, "processing_completed", actions=[("generate_report", {})])
        doc = self.upload_invoice()
        before = WorkflowExecution.objects.count()
        runner.dispatch_event("processing_completed", doc, f"job{doc.jobs.first().pk}")  # same key
        self.assertEqual(WorkflowExecution.objects.count(), before)

    def test_execution_is_claimed_once(self):
        wf = make_workflow(self.user, "processing_completed", actions=[("generate_report", {})])
        doc = self.upload_invoice()
        ex = WorkflowExecution.objects.get()
        reports = doc.reports.count()
        self.assertIsNone(runner.run_execution(ex.pk))  # already finished
        self.assertEqual(doc.reports.count(), reports)

    def test_failed_workflow_on_processing_failure_trigger(self):
        make_workflow(self.user, "processing_failed", actions=[("create_notification", {"title": "Failed: {filename}"})])
        with self.captureOnCommitCallbacks(execute=True):
            handle_upload(self.user, upload("blank.pdf", pdf_bytes(None)))
        ex = WorkflowExecution.objects.get()
        self.assertEqual(ex.status, "success")
        self.assertTrue(self.user.notifications.filter(title="Failed: blank.pdf").exists())

    def test_dry_run_changes_nothing(self):
        wf = make_workflow(self.user, "processing_completed", active=False,
                           actions=[("move_to_collection", {"collection_name": "Zed"}),
                                    ("flag_review", {"reason": "nope"}),
                                    ("assign_category", {"category": DocumentCategory.objects.get(name="Contracts").pk})])
        doc = self.upload_invoice()
        status_before, category_before = doc.status, doc.category_id
        ex = runner.run_test(wf, doc, self.user)
        self.assertEqual(ex.status, "success")
        self.assertEqual([s["status"] for s in ex.steps], ["dry_run"] * 3)
        doc.refresh_from_db()
        self.assertEqual((doc.status, doc.category_id), (status_before, category_before))
        self.assertFalse(Collection.objects.filter(name="Zed").exists())
        self.assertTrue(ex.is_test)

    def test_assign_category_action_changes_category_and_reextracts(self):
        contracts = DocumentCategory.objects.get(name="Contracts")
        wf = make_workflow(self.user, "processing_completed", actions=[("assign_category", {"category": contracts.pk})])
        doc = self.upload_invoice()
        doc.refresh_from_db()
        self.assertEqual(doc.category, contracts)
        self.assertEqual(doc.category_source, "workflow")
        self.assertEqual(doc.extracted.profile, "contract")

    def test_check_expiration_and_followup(self):
        wf = make_workflow(self.user, "processing_completed", actions=[
            ("schedule_followup", {"delay_minutes": 5, "followup_action": "create_notification", "message": "Look at {filename}"})])
        doc = self.upload_invoice()
        followup = ScheduledFollowUp.objects.get()
        self.assertEqual(followup.status, "pending")
        followup.run_at = timezone.now() - timedelta(minutes=1)
        followup.save()
        self.assertEqual(runner.run_due_followups(), 1)
        followup.refresh_from_db()
        self.assertEqual(followup.status, "done", followup.result)
        self.assertTrue(self.user.notifications.filter(type="workflow").exists())

    def test_scheduled_workflow_runs_matching_documents_once_per_slot(self):
        doc = self.upload_invoice()
        wf = make_workflow(self.user, "scheduled",
                           conditions=[{"type": "category_equals", "config": {"category": self.invoices.pk}}],
                           actions=[("generate_report", {})],
                           trigger_config={"mode": "interval", "interval_minutes": 60},
                           next_run_at=timezone.now())
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(runner.run_scheduled_workflows(), 1)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(runner.run_scheduled_workflows(), 0)  # next_run_at moved forward
        wf.refresh_from_db()
        self.assertGreater(wf.next_run_at, timezone.now())
        self.assertEqual(doc.reports.count(), 1)


class BuilderTests(TestCase):
    def setUp(self):
        self.user = make_user("alice")
        self.client.login(username="alice", password="pass12345!")
        self.cat = DocumentCategory.objects.get(name="Invoices")

    def post(self, **overrides):
        data = {
            "name": "My flow", "description": "d", "trigger_type": "processing_completed",
            "trigger_config": "{}", "is_active": "on",
            "conditions": json.dumps([{"type": "category_equals", "config": {"category": self.cat.pk}}]),
            "actions": json.dumps([{"type": "flag_review", "config": {"reason": "check"}},
                                   {"type": "create_notification", "config": {"title": "Hi"}}]),
        }
        data.update(overrides)
        return self.client.post(reverse("workflows:create"), data)

    def test_create_edit_toggle_delete(self):
        response = self.post()
        wf = Workflow.objects.get()
        self.assertRedirects(response, reverse("workflows:detail", args=[wf.pk]))
        self.assertEqual([a.action_type for a in wf.actions.all()], ["flag_review", "create_notification"])
        self.assertTrue(wf.is_active)
        self.assertEqual(self.client.get(reverse("workflows:edit", args=[wf.pk])).status_code, 200)
        self.client.post(reverse("workflows:toggle", args=[wf.pk]))
        wf.refresh_from_db(); self.assertFalse(wf.is_active)
        # reorder actions via edit
        self.client.post(reverse("workflows:edit", args=[wf.pk]), {
            "name": "My flow", "trigger_type": "processing_completed", "trigger_config": "{}",
            "conditions": "[]", "actions": json.dumps([{"type": "create_notification", "config": {"title": "Hi"}},
                                                       {"type": "flag_review", "config": {"reason": "check"}}])})
        self.assertEqual([a.action_type for a in wf.actions.all()], ["create_notification", "flag_review"])
        self.client.post(reverse("workflows:delete", args=[wf.pk]))
        self.assertEqual(Workflow.objects.count(), 0)

    def test_validation_errors_keep_user_input(self):
        response = self.post(actions="[]", name="")
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "Add at least one action", status_code=400)
        self.assertEqual(Workflow.objects.count(), 0)

    def test_invalid_definitions_rejected(self):
        bad = json.dumps([{"type": "assign_category", "config": {"category": 9999}}])
        self.assertEqual(self.post(actions=bad).status_code, 400)
        bad = json.dumps([{"type": "rm_rf", "config": {}}])
        self.assertEqual(self.post(actions=bad).status_code, 400)
        self.assertEqual(self.post(conditions=json.dumps([{"type": "amount_gt", "config": {"field": "Bad Field", "value": "x"}}])).status_code, 400)
        self.assertEqual(Workflow.objects.count(), 0)

    def test_scheduled_trigger_validation(self):
        self.assertEqual(self.post(trigger_type="scheduled", trigger_config=json.dumps({"mode": "once", "run_at": "2000-01-01T00:00"})).status_code, 400)
        ok = self.post(trigger_type="scheduled", trigger_config=json.dumps({"mode": "interval", "interval_minutes": 60}))
        self.assertEqual(ok.status_code, 302)
        self.assertIsNotNone(Workflow.objects.get().next_run_at)

    def test_users_cannot_touch_others_workflows(self):
        bob = make_user("bob")
        wf = make_workflow(bob, actions=[("flag_review", {"reason": "x"})])
        for name in ("workflows:detail", "workflows:edit"):
            self.assertEqual(self.client.get(reverse(name, args=[wf.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("workflows:delete", args=[wf.pk])).status_code, 404)

    def test_non_admin_cannot_create_global(self):
        self.post(is_global="on")
        self.assertFalse(Workflow.objects.get().is_global)

    def test_test_run_view(self):
        with self.captureOnCommitCallbacks(execute=True):
            doc = handle_upload(self.user, upload("inv.pdf", pdf_bytes(INVOICE_TEXT))).document
        self.post()
        wf = Workflow.objects.get()
        response = self.client.post(reverse("workflows:test", args=[wf.pk]), {"document": str(doc.pk)})
        ex = WorkflowExecution.objects.get(is_test=True)
        self.assertRedirects(response, reverse("workflows:execution", args=[ex.pk]))
        self.assertContains(self.client.get(response["Location"]), "test run")
