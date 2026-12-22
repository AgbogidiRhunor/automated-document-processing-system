from celery import shared_task

from workflows.engine import runner


@shared_task
def execute_workflow(execution_id):
    execution = runner.run_execution(execution_id)
    return getattr(execution, "status", None)


@shared_task
def run_scheduled_workflows():
    return runner.run_scheduled_workflows()


@shared_task
def run_due_followups():
    return runner.run_due_followups()
