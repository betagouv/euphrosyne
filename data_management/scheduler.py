from __future__ import annotations

import logging
import uuid
from datetime import timedelta
from http import HTTPStatus

import requests
from django.conf import settings
from django.db import connection, transaction
from django.db.models import Exists, F, OuterRef, Q, QuerySet, Subquery
from django.db.models.functions import Coalesce
from django.utils import timezone

from euphro_tools.project_data import post_cool_project

from .failures import mark_operation_failed
from .models import (
    FromDataDeletionStatus,
    LifecycleOperation,
    LifecycleOperationStatus,
    LifecycleOperationType,
    LifecycleState,
    ProjectData,
)
from .operations import (
    FromDataDeletionNotAllowedError,
    FromDataDeletionStartError,
    trigger_from_data_deletion,
)

logger = logging.getLogger(__name__)

COOLING_BATCH_LIMIT = 3
TOOLS_API_TIMEOUT_SECONDS = 10
RESTORED_PROJECT_COOLING_GRACE_PERIOD_DAYS = 30
SOURCE_DATA_DELETION_BATCH_LIMIT = 5
SOURCE_DATA_DELETION_GRACE_PERIOD_DAYS = 7


def _is_project_cooling_enabled() -> bool:
    return bool(settings.DATA_COOLING_ENABLE)


def _is_source_data_deletion_enabled() -> bool:
    return bool(settings.DATA_SOURCE_DELETION_ENABLE)


def _apply_locking(queryset: QuerySet[ProjectData]) -> QuerySet[ProjectData]:
    if connection.features.has_select_for_update:
        return queryset.select_for_update(
            skip_locked=connection.features.has_select_for_update_skip_locked
        )
    return queryset


def _dispatch_cooling_operation(
    project_data: ProjectData,
    operation: LifecycleOperation,
) -> bool:
    operation_id = operation.operation_id
    try:
        response = post_cool_project(
            project_slug=project_data.project.slug,
            operation_id=str(operation_id),
            timeout=TOOLS_API_TIMEOUT_SECONDS,
        )
    except requests.RequestException as error:
        mark_operation_failed(
            operation,
            error_message="Tools API request failed.",
            error_details=str(error),
        )
        logger.error(
            "Cooling scheduler project=%s slug=%s operation=%s accepted=%s status=%s error=%s",  # pylint: disable=line-too-long
            project_data.project_id,
            project_data.project.slug,
            operation_id,
            False,
            None,
            str(error),
        )
        return False

    if response.status_code == HTTPStatus.ACCEPTED:
        try:
            with transaction.atomic():
                operation.status = LifecycleOperationStatus.RUNNING
                operation.save(update_fields=["status"])
                project_data.transition_to(LifecycleState.COOLING, operation=operation)
        except ValueError as error:
            mark_operation_failed(
                operation,
                error_message="Project lifecycle transition failed.",
                error_details=str(error),
            )
            logger.warning(
                "Cooling scheduler project=%s slug=%s operation=%s accepted=%s status=%s error=%s",  # pylint: disable=line-too-long
                project_data.project_id,
                project_data.project.slug,
                operation_id,
                False,
                response.status_code,
                str(error),
            )
            return False
        logger.info(
            "Cooling scheduler project=%s slug=%s operation=%s accepted=%s status=%s",
            project_data.project_id,
            project_data.project.slug,
            operation_id,
            True,
            response.status_code,
        )
        return True

    error_details = response.text
    mark_operation_failed(
        operation,
        error_message=f"Tools API rejected request ({response.status_code}).",
        error_details=error_details,
    )
    logger.warning(
        "Cooling scheduler project=%s slug=%s operation=%s accepted=%s status=%s error=%s",  # pylint: disable=line-too-long
        project_data.project_id,
        project_data.project.slug,
        operation_id,
        False,
        response.status_code,
        error_details,
    )
    return False


def run_cooling_scheduler(
    *,
    limit: int = COOLING_BATCH_LIMIT,
) -> int:
    logger.info("Cooling scheduler run started.")
    enabled = _is_project_cooling_enabled()
    logger.info("Cooling scheduler enabled: %s", enabled)
    if not enabled:
        logger.info("Cooling scheduler disabled.")
        logger.info("Cooling scheduler run ended.")
        return 0

    now = timezone.now()

    active_cool_ops = LifecycleOperation.objects.filter(
        project_data_id=OuterRef("pk"),
        type=LifecycleOperationType.COOL,
        status__in=[
            LifecycleOperationStatus.PENDING,
            LifecycleOperationStatus.RUNNING,
        ],
    )
    recent_successful_restore_ops = LifecycleOperation.objects.filter(
        project_data_id=OuterRef("pk"),
        type=LifecycleOperationType.RESTORE,
        status=LifecycleOperationStatus.SUCCEEDED,
        finished_at__gte=(
            now - timedelta(days=RESTORED_PROJECT_COOLING_GRACE_PERIOD_DAYS)
        ),
    )
    eligible_qs = (
        ProjectData.objects.filter(
            lifecycle_state=LifecycleState.HOT,
            cooling_eligible_at__lte=timezone.localdate(),
        )
        .annotate(
            has_active_cool=Exists(active_cool_ops),
            has_recent_successful_restore=Exists(recent_successful_restore_ops),
        )
        .filter(has_active_cool=False, has_recent_successful_restore=False)
    )
    eligible_count = eligible_qs.count()
    logger.info("Cooling scheduler eligible projects: %s", eligible_count)

    enqueued_count = 0
    claimed: list[tuple[ProjectData, LifecycleOperation]] = []
    with transaction.atomic():
        locked_qs = _apply_locking(eligible_qs)
        selected = list(
            locked_qs.select_related("project").order_by("cooling_eligible_at", "pk")[
                :limit
            ]
        )
        logger.info("Cooling scheduler processing: %s", len(selected))

        for project_data in selected:
            # Claim work in DB first (short transaction), then do network calls
            # after commit to avoid holding row locks during HTTP.
            operation = LifecycleOperation.objects.create(
                operation_id=uuid.uuid4(),
                project_data=project_data,
                type=LifecycleOperationType.COOL,
                status=LifecycleOperationStatus.PENDING,
                started_at=now,
            )
            claimed.append((project_data, operation))

    for project_data, operation in claimed:
        if _dispatch_cooling_operation(project_data, operation):
            enqueued_count += 1

    logger.info("Cooling scheduler enqueued projects: %s", enqueued_count)
    logger.info("Cooling scheduler run ended.")
    return enqueued_count


def _latest_operations() -> QuerySet[LifecycleOperation]:
    """Return the latest lifecycle operation of each project.

    Uses the same ordering as ``ProjectData.last_lifecycle_operation``.
    """
    latest_operation_id = (
        LifecycleOperation.objects.filter(project_data_id=OuterRef("project_data_id"))
        .annotate(operation_sort_ts=Coalesce("started_at", "finished_at"))
        .order_by(
            F("operation_sort_ts").desc(nulls_last=True),
            F("finished_at").desc(nulls_last=True),
            "-pk",
        )
        .values("operation_id")[:1]
    )
    return LifecycleOperation.objects.filter(operation_id=Subquery(latest_operation_id))


def _source_data_deletion_candidates(now) -> QuerySet[LifecycleOperation]:
    active_ops = LifecycleOperation.objects.filter(
        project_data_id=OuterRef("project_data_id"),
        status__in=[
            LifecycleOperationStatus.PENDING,
            LifecycleOperationStatus.RUNNING,
        ],
    )
    return (
        _latest_operations()
        .filter(
            status=LifecycleOperationStatus.SUCCEEDED,
            finished_at__lte=now
            - timedelta(days=SOURCE_DATA_DELETION_GRACE_PERIOD_DAYS),
        )
        # The project must still be in the state the operation produced.
        .filter(
            Q(
                type=LifecycleOperationType.COOL,
                project_data__lifecycle_state=LifecycleState.COOL,
            )
            | Q(
                type=LifecycleOperationType.RESTORE,
                project_data__lifecycle_state=LifecycleState.HOT,
            )
        )
        .annotate(has_active_operation=Exists(active_ops))
        .filter(has_active_operation=False)
        .select_related("project_data__project")
    )


def _log_source_data_deletion(
    level: int,
    operation: LifecycleOperation,
    outcome: str,
    detail: str = "",
) -> None:
    logger.log(
        level,
        "Source data deletion scheduler project=%s slug=%s operation=%s type=%s outcome=%s detail=%s",  # pylint: disable=line-too-long
        operation.project_data.project_id,
        operation.project_data.project.slug,
        operation.operation_id,
        operation.type,
        outcome,
        detail,
    )


def run_source_data_deletion_scheduler(
    *,
    limit: int = SOURCE_DATA_DELETION_BATCH_LIMIT,
) -> int:
    """Request source data deletion for completed lifecycle operations.

    Only the latest operation of each project is considered, once it has
    succeeded for at least ``SOURCE_DATA_DELETION_GRACE_PERIOD_DAYS`` and while
    no other operation is active. Operations whose deletion previously failed
    are never retried automatically: a failure usually means the tools API
    found a mismatch on the retained copy, which needs a human. They are logged
    and left for the admin action.
    """
    logger.info("Source data deletion scheduler run started.")
    enabled = _is_source_data_deletion_enabled()
    logger.info("Source data deletion scheduler enabled: %s", enabled)
    if not enabled:
        logger.info("Source data deletion scheduler run ended.")
        return 0

    candidates = _source_data_deletion_candidates(timezone.now())

    for operation in candidates.filter(
        from_data_deletion_status=FromDataDeletionStatus.FAILED
    ).order_by("finished_at", "pk"):
        _log_source_data_deletion(
            logging.WARNING,
            operation,
            "skipped",
            "previous deletion failed, use the admin action after review",
        )

    selected = list(
        candidates.filter(
            from_data_deletion_status=FromDataDeletionStatus.NOT_REQUESTED
        ).order_by("finished_at", "pk")[:limit]
    )
    logger.info("Source data deletion scheduler processing: %s", len(selected))

    triggered_count = 0
    for operation in selected:
        try:
            trigger_from_data_deletion(operation.operation_id, allow_failed=False)
        except FromDataDeletionNotAllowedError as error:
            _log_source_data_deletion(
                logging.INFO, operation, "skipped", str(error.detail)
            )
            continue
        except FromDataDeletionStartError as error:
            _log_source_data_deletion(
                logging.ERROR, operation, "failed", str(error.detail)
            )
            continue
        _log_source_data_deletion(logging.INFO, operation, "triggered")
        triggered_count += 1

    logger.info("Source data deletion scheduler triggered: %s", triggered_count)
    logger.info("Source data deletion scheduler run ended.")
    return triggered_count
