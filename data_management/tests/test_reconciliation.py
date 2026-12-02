from __future__ import annotations

from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.utils import timezone

from data_management.models import (
    LifecycleOperation,
    LifecycleOperationStatus,
    LifecycleOperationType,
    LifecycleState,
)
from data_management.operations import is_retryable_operation
from data_management.reconciliation import fail_stale_lifecycle_operations

from .factories import ProjectDataFactory

COOL = LifecycleOperationType.COOL
RESTORE = LifecycleOperationType.RESTORE
PENDING = LifecycleOperationStatus.PENDING
RUNNING = LifecycleOperationStatus.RUNNING


def _operation(lifecycle_state, operation_type=COOL, status=RUNNING, hours_ago=7):
    return LifecycleOperation.objects.create(
        project_data=ProjectDataFactory(lifecycle_state=lifecycle_state),
        type=operation_type,
        status=status,
        started_at=timezone.now() - timedelta(hours=hours_ago),
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    "lifecycle_state,operation_type",
    [(LifecycleState.COOLING, COOL), (LifecycleState.RESTORING, RESTORE)],
)
def test_command_fails_stale_operation_and_allows_retry(
    lifecycle_state, operation_type
):
    operation = _operation(lifecycle_state, operation_type)
    out = StringIO()

    call_command("reconcile_lifecycle_operations", stdout=out)

    operation.refresh_from_db()
    project_data = operation.project_data
    project_data.refresh_from_db()
    assert "Failed 1 stale lifecycle operation(s)." in out.getvalue()
    assert operation.status == LifecycleOperationStatus.FAILED
    assert operation.finished_at is not None
    assert "no completion callback" in operation.error_message
    assert project_data.lifecycle_state == LifecycleState.ERROR
    assert is_retryable_operation(project_data)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "status,hours_ago",
    [
        (RUNNING, 1),
        (LifecycleOperationStatus.SUCCEEDED, 100),
        (LifecycleOperationStatus.FAILED, 100),
    ],
)
def test_recent_or_finished_operation_is_left_alone(status, hours_ago):
    operation = _operation(LifecycleState.COOLING, status=status, hours_ago=hours_ago)

    assert fail_stale_lifecycle_operations() == 0

    operation.refresh_from_db()
    assert operation.status == status
    assert operation.project_data.lifecycle_state == LifecycleState.COOLING


@pytest.mark.django_db
@pytest.mark.parametrize(
    "lifecycle_state,operation_type,status",
    [
        # The request to the tools API never went out.
        (LifecycleState.HOT, COOL, PENDING),
        # The project is waiting on another type of operation.
        (LifecycleState.COOLING, RESTORE, RUNNING),
    ],
)
def test_project_not_waiting_on_operation_is_not_touched(
    lifecycle_state, operation_type, status
):
    operation = _operation(lifecycle_state, operation_type, status)

    assert fail_stale_lifecycle_operations() == 1

    operation.refresh_from_db()
    assert operation.status == LifecycleOperationStatus.FAILED
    assert operation.project_data.lifecycle_state == lifecycle_state
