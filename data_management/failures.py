"""Single entry point to mark a lifecycle operation as failed.

Every code path that fails a COOL/RESTORE operation goes through
``mark_operation_failed`` so that the data monitoring group is alerted once.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from .emails import send_lifecycle_operation_failed_email
from .models import LifecycleOperation, LifecycleOperationStatus


def mark_operation_failed(
    operation: LifecycleOperation,
    *,
    error_message: str,
    error_details: str | None = None,
    finished_at: datetime | None = None,
    extra_update_fields: Iterable[str] = (),
) -> None:
    """Save ``operation`` as FAILED and alert the data monitoring group.

    ``extra_update_fields`` saves other fields already set on ``operation``.
    The alert is sent after commit and never makes the caller fail.
    """
    operation.status = LifecycleOperationStatus.FAILED
    operation.error_message = error_message
    operation.error_details = error_details
    operation.finished_at = finished_at or timezone.now()
    operation.save(
        update_fields=[
            "status",
            "error_message",
            "error_details",
            "finished_at",
            *extra_update_fields,
        ]
    )
    transaction.on_commit(
        lambda: send_lifecycle_operation_failed_email(operation), robust=True
    )
