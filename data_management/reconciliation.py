"""Fail lifecycle operations that never received a completion callback.

The tools API tracks COOL/RESTORE copies in memory only. If its worker dies
mid-copy, no callback is sent and the project would stay in ``COOLING`` /
``RESTORING`` forever, with no retry possible.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import (
    LifecycleOperation,
    LifecycleOperationStatus,
    LifecycleOperationType,
    LifecycleState,
)

logger = logging.getLogger(__name__)

# Keep above the longest legitimate COOL/RESTORE copy.
STALE_AFTER = timedelta(hours=6)

# Project state expected while an operation of a given type is in flight.
_IN_FLIGHT_STATE_BY_TYPE: dict[str, LifecycleState] = {
    LifecycleOperationType.COOL: LifecycleState.COOLING,
    LifecycleOperationType.RESTORE: LifecycleState.RESTORING,
}


def fail_stale_lifecycle_operations() -> int:
    """Fail PENDING/RUNNING operations started more than ``STALE_AFTER`` ago.

    Returns the number of operations failed. A late callback is then ignored,
    as the callback endpoint no-ops on operations in a terminal status.
    """
    stale = LifecycleOperation.objects.filter(
        status__in=[
            LifecycleOperationStatus.PENDING,
            LifecycleOperationStatus.RUNNING,
        ],
        started_at__lt=timezone.now() - STALE_AFTER,
    )
    count = 0
    for operation_id in list(stale.values_list("operation_id", flat=True)):
        with transaction.atomic():
            # Locks the operation and its project. The status is filtered again:
            # a callback may have completed the operation in the meantime.
            operation = (
                stale.select_for_update()
                .select_related("project_data__project")
                .filter(operation_id=operation_id)
                .first()
            )
            if operation is None:
                continue
            operation.status = LifecycleOperationStatus.FAILED
            operation.error_message = (
                "Operation timed out: no completion callback received from the "
                "tools API."
            )
            operation.finished_at = timezone.now()
            operation.save(update_fields=["status", "error_message", "finished_at"])
            # The project is left alone when it is not waiting on this
            # operation, e.g. still HOT because the request never went out.
            project_data = operation.project_data
            if project_data.lifecycle_state == _IN_FLIGHT_STATE_BY_TYPE.get(
                operation.type
            ):
                project_data.transition_to(LifecycleState.ERROR)
        count += 1
        logger.error(
            "Lifecycle operation timed out without callback: operation_id=%s "
            "project_slug=%s type=%s started_at=%s",
            operation.operation_id,
            project_data.project.slug,
            operation.type,
            operation.started_at,
        )
    return count
