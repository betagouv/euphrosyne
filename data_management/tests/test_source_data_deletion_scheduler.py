from __future__ import annotations

import logging
from datetime import timedelta
from unittest import mock

import pytest
from django.core.management import call_command
from django.test.utils import override_settings
from django.utils import timezone

from data_management import scheduler
from data_management.models import (
    FromDataDeletionStatus,
    LifecycleOperation,
    LifecycleOperationStatus,
    LifecycleOperationType,
    LifecycleState,
    ProjectData,
)
from data_management.scheduler import (
    SOURCE_DATA_DELETION_GRACE_PERIOD_DAYS,
    run_source_data_deletion_scheduler,
)

from .factories import ProjectDataFactory

POST_DELETE_PATH = "data_management.operations.post_delete_project_source_data"


class DummyResponse:
    def __init__(self, status_code: int, text: str = "") -> None:
        self.status_code = status_code
        self.text = text


# pylint: disable=too-many-arguments
def create_operation(
    *,
    project_data: ProjectData | None = None,
    lifecycle_state: str = LifecycleState.COOL,
    operation_type: str = LifecycleOperationType.COOL,
    status: str = LifecycleOperationStatus.SUCCEEDED,
    finished_days_ago: int = SOURCE_DATA_DELETION_GRACE_PERIOD_DAYS + 1,
    from_data_deletion_status: str = FromDataDeletionStatus.NOT_REQUESTED,
) -> LifecycleOperation:
    if project_data is None:
        project_data = ProjectDataFactory(lifecycle_state=lifecycle_state)
    finished_at = timezone.now() - timedelta(days=finished_days_ago)
    return LifecycleOperation.objects.create(
        project_data=project_data,
        type=operation_type,
        status=status,
        started_at=finished_at - timedelta(hours=1),
        finished_at=finished_at,
        bytes_total=10,
        files_total=2,
        bytes_copied=10,
        files_copied=2,
        from_data_deletion_status=from_data_deletion_status,
    )


def run_scheduler(**kwargs):
    with mock.patch(
        POST_DELETE_PATH, return_value=DummyResponse(status_code=202)
    ) as delete_mock:
        triggered = run_source_data_deletion_scheduler(**kwargs)
    return triggered, delete_mock


@pytest.mark.django_db
@override_settings(DATA_SOURCE_DELETION_ENABLE=False)
def test_scheduler_disabled_does_nothing():
    operation = create_operation()

    triggered, delete_mock = run_scheduler()

    operation.refresh_from_db()
    assert triggered == 0
    delete_mock.assert_not_called()
    assert operation.from_data_deletion_status == FromDataDeletionStatus.NOT_REQUESTED


@pytest.mark.django_db
@override_settings(DATA_SOURCE_DELETION_ENABLE=True)
@pytest.mark.parametrize(
    ("operation_type", "lifecycle_state", "storage_role"),
    [
        (LifecycleOperationType.COOL, LifecycleState.COOL, LifecycleState.HOT),
        (LifecycleOperationType.RESTORE, LifecycleState.HOT, LifecycleState.COOL),
    ],
)
def test_scheduler_triggers_eligible_operation(
    operation_type, lifecycle_state, storage_role, caplog
):
    operation = create_operation(
        operation_type=operation_type, lifecycle_state=lifecycle_state
    )

    with caplog.at_level(logging.INFO, logger="data_management.scheduler"):
        triggered, delete_mock = run_scheduler()

    operation.refresh_from_db()
    assert triggered == 1
    delete_mock.assert_called_once_with(
        project_slug=operation.project_data.project.slug,
        storage_role=storage_role,
        operation_id=str(operation.operation_id),
        file_count=2,
        total_size=10,
        timeout=10,
    )
    assert operation.from_data_deletion_status == FromDataDeletionStatus.RUNNING
    assert f"operation={operation.operation_id}" in caplog.text
    assert "outcome=triggered" in caplog.text


@pytest.mark.django_db
@override_settings(DATA_SOURCE_DELETION_ENABLE=True)
@pytest.mark.parametrize(
    "from_data_deletion_status",
    [
        FromDataDeletionStatus.RUNNING,
        FromDataDeletionStatus.SUCCEEDED,
        FromDataDeletionStatus.FAILED,
    ],
)
def test_scheduler_skips_already_requested_deletion(from_data_deletion_status):
    operation = create_operation(from_data_deletion_status=from_data_deletion_status)

    triggered, delete_mock = run_scheduler()

    operation.refresh_from_db()
    assert triggered == 0
    delete_mock.assert_not_called()
    assert operation.from_data_deletion_status == from_data_deletion_status


@pytest.mark.django_db
@override_settings(DATA_SOURCE_DELETION_ENABLE=True)
def test_scheduler_logs_previously_failed_deletion_without_retrying(caplog):
    operation = create_operation(
        from_data_deletion_status=FromDataDeletionStatus.FAILED
    )

    with caplog.at_level(logging.INFO, logger="data_management.scheduler"):
        _, delete_mock = run_scheduler()

    delete_mock.assert_not_called()
    assert f"operation={operation.operation_id}" in caplog.text
    assert "outcome=skipped" in caplog.text
    assert "previous deletion failed" in caplog.text


@pytest.mark.django_db
@override_settings(DATA_SOURCE_DELETION_ENABLE=True)
@pytest.mark.parametrize(
    ("status", "lifecycle_state"),
    [
        (LifecycleOperationStatus.FAILED, LifecycleState.ERROR),
        (LifecycleOperationStatus.RUNNING, LifecycleState.COOLING),
        (LifecycleOperationStatus.PENDING, LifecycleState.HOT),
    ],
)
def test_scheduler_skips_non_succeeded_operation(status, lifecycle_state):
    create_operation(status=status, lifecycle_state=lifecycle_state)

    triggered, delete_mock = run_scheduler()

    assert triggered == 0
    delete_mock.assert_not_called()


@pytest.mark.django_db
@override_settings(DATA_SOURCE_DELETION_ENABLE=True)
def test_scheduler_skips_operation_within_grace_period():
    create_operation(finished_days_ago=SOURCE_DATA_DELETION_GRACE_PERIOD_DAYS - 1)

    triggered, delete_mock = run_scheduler()

    assert triggered == 0
    delete_mock.assert_not_called()


@pytest.mark.django_db
@override_settings(DATA_SOURCE_DELETION_ENABLE=True)
def test_scheduler_only_considers_latest_operation_of_project():
    project_data = ProjectDataFactory(lifecycle_state=LifecycleState.HOT)
    older_cool = create_operation(project_data=project_data, finished_days_ago=60)
    latest_restore = create_operation(
        project_data=project_data,
        operation_type=LifecycleOperationType.RESTORE,
        finished_days_ago=30,
    )

    triggered, delete_mock = run_scheduler()

    older_cool.refresh_from_db()
    latest_restore.refresh_from_db()
    assert triggered == 1
    delete_mock.assert_called_once()
    assert delete_mock.call_args.kwargs["operation_id"] == str(
        latest_restore.operation_id
    )
    assert older_cool.from_data_deletion_status == FromDataDeletionStatus.NOT_REQUESTED


@pytest.mark.django_db
@override_settings(DATA_SOURCE_DELETION_ENABLE=True)
def test_scheduler_skips_older_succeeded_operation_when_latest_failed():
    project_data = ProjectDataFactory(lifecycle_state=LifecycleState.ERROR)
    create_operation(
        project_data=project_data,
        operation_type=LifecycleOperationType.RESTORE,
        finished_days_ago=60,
    )
    create_operation(
        project_data=project_data,
        status=LifecycleOperationStatus.FAILED,
        finished_days_ago=30,
    )

    triggered, delete_mock = run_scheduler()

    assert triggered == 0
    delete_mock.assert_not_called()


@pytest.mark.django_db
@override_settings(DATA_SOURCE_DELETION_ENABLE=True)
def test_scheduler_skips_project_with_active_operation():
    project_data = ProjectDataFactory(lifecycle_state=LifecycleState.COOL)
    create_operation(project_data=project_data, finished_days_ago=30)
    # An active operation started before the succeeded one finished is not the
    # latest operation, but must still block the deletion.
    LifecycleOperation.objects.create(
        project_data=project_data,
        type=LifecycleOperationType.RESTORE,
        status=LifecycleOperationStatus.RUNNING,
        started_at=timezone.now() - timedelta(days=40),
    )

    triggered, delete_mock = run_scheduler()

    assert triggered == 0
    delete_mock.assert_not_called()


@pytest.mark.django_db
@override_settings(DATA_SOURCE_DELETION_ENABLE=True)
def test_scheduler_skips_operation_when_project_state_changed():
    # A COOL operation whose project is no longer COOL did not produce the
    # current storage location.
    create_operation(lifecycle_state=LifecycleState.HOT)

    triggered, delete_mock = run_scheduler()

    assert triggered == 0
    delete_mock.assert_not_called()


@pytest.mark.django_db
@override_settings(DATA_SOURCE_DELETION_ENABLE=True)
def test_scheduler_respects_batch_limit_oldest_first():
    oldest = create_operation(finished_days_ago=40)
    middle = create_operation(finished_days_ago=30)
    newest = create_operation(finished_days_ago=20)

    triggered, delete_mock = run_scheduler(limit=2)

    assert triggered == 2
    triggered_ids = {call.kwargs["operation_id"] for call in delete_mock.call_args_list}
    assert triggered_ids == {str(oldest.operation_id), str(middle.operation_id)}
    newest.refresh_from_db()
    assert newest.from_data_deletion_status == FromDataDeletionStatus.NOT_REQUESTED


@pytest.mark.django_db
@override_settings(DATA_SOURCE_DELETION_ENABLE=True)
def test_scheduler_logs_rejected_request_and_continues(caplog):
    rejected = create_operation(finished_days_ago=40)
    accepted = create_operation(finished_days_ago=30)

    with mock.patch(
        POST_DELETE_PATH,
        side_effect=[
            DummyResponse(status_code=409, text="mismatch"),
            DummyResponse(status_code=202),
        ],
    ), caplog.at_level(logging.INFO, logger="data_management.scheduler"):
        triggered = run_source_data_deletion_scheduler()

    rejected.refresh_from_db()
    accepted.refresh_from_db()
    assert triggered == 1
    assert rejected.from_data_deletion_status == FromDataDeletionStatus.FAILED
    assert accepted.from_data_deletion_status == FromDataDeletionStatus.RUNNING
    assert "outcome=failed" in caplog.text
    assert "outcome=triggered" in caplog.text


@pytest.mark.django_db
@override_settings(DATA_SOURCE_DELETION_ENABLE=True)
def test_scheduler_does_not_retry_after_failed_run():
    operation = create_operation()

    with mock.patch(
        POST_DELETE_PATH,
        return_value=DummyResponse(status_code=409, text="mismatch"),
    ):
        assert run_source_data_deletion_scheduler() == 0

    triggered, delete_mock = run_scheduler()

    operation.refresh_from_db()
    assert triggered == 0
    delete_mock.assert_not_called()
    assert operation.from_data_deletion_status == FromDataDeletionStatus.FAILED


@pytest.mark.django_db
@override_settings(DATA_SOURCE_DELETION_ENABLE=True)
def test_command_runs_scheduler(capsys):
    with mock.patch(
        "data_management.management.commands.schedule_source_data_deletion."
        "run_source_data_deletion_scheduler",
        return_value=3,
    ) as scheduler_mock:
        call_command("schedule_source_data_deletion")

    scheduler_mock.assert_called_once_with()
    assert "Triggered 3 operation(s)" in capsys.readouterr().out


@pytest.mark.django_db
@override_settings(DATA_SOURCE_DELETION_ENABLE=True)
def test_scheduler_does_not_retry_deletion_failed_after_selection(caplog):
    # Another run (or the admin action) fails the deletion between selection
    # and the locked re-check: the scheduler must not request it again.
    operation = create_operation()
    real_trigger = scheduler.trigger_from_data_deletion

    def fail_then_trigger(operation_id, **kwargs):
        LifecycleOperation.objects.filter(operation_id=operation_id).update(
            from_data_deletion_status=FromDataDeletionStatus.FAILED
        )
        return real_trigger(operation_id, **kwargs)

    with mock.patch.object(
        scheduler, "trigger_from_data_deletion", side_effect=fail_then_trigger
    ), caplog.at_level(logging.INFO, logger="data_management.scheduler"):
        triggered, delete_mock = run_scheduler()

    operation.refresh_from_db()
    assert triggered == 0
    delete_mock.assert_not_called()
    assert operation.from_data_deletion_status == FromDataDeletionStatus.FAILED
    assert "outcome=skipped" in caplog.text
