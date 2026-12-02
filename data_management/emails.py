"""Emails sent by the data management app."""

from __future__ import annotations

import logging

from django.conf import settings
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from euphro_auth.models import User
from shared.email_utils import send_email_with_language, use_user_language

from .models import LifecycleOperation

logger = logging.getLogger(__name__)

DATA_MONITORING_GROUP_NAME = "data monitoring"


def send_lifecycle_operation_failed_email(operation: LifecycleOperation) -> None:
    """Alert the ``data monitoring`` group, in each recipient's language."""
    recipients = list(
        User.objects.filter(groups__name=DATA_MONITORING_GROUP_NAME).exclude(email="")
    )
    if not recipients:
        logger.warning(
            "No user in group %r: no alert sent for failed lifecycle operation=%s",
            DATA_MONITORING_GROUP_NAME,
            operation.operation_id,
        )
        return

    project = operation.project_data.project
    context = {
        "project_name": project.name,
        "operation_id": str(operation.operation_id),
        "operation_type": operation.type,
        "error_message": operation.error_message,
        "operation_url": settings.SITE_URL
        + reverse(
            "admin:data_management_lifecycleoperation_change",
            args=[operation.operation_id],
        ),
    }

    for user in recipients:
        with use_user_language(user=user):
            subject = _(
                "[Euphrosyne] Alert: data lifecycle operation failed for project %s"
            ) % (project.name,)

        send_email_with_language(
            subject=subject,
            template_name="lifecycle_operation_failed_email",
            context=context,
            to_emails=[user.email],
            user=user,
        )
