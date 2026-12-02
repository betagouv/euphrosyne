from __future__ import annotations

import logging
from io import StringIO
from unittest import mock

import pytest
import requests
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import Client
from django.utils import timezone

from data_management.emails import (
    DATA_MONITORING_GROUP_NAME,
    send_lifecycle_operation_failed_email,
)
from data_management.failures import mark_operation_failed
from data_management.models import (
    LifecycleOperation,
    LifecycleOperationStatus,
    LifecycleOperationType,
    LifecycleState,
)
from euphro_auth.tests.factories import StaffUserFactory
from euphro_auth.tests.oidc import tools_api_backend_token

from .factories import ProjectDataFactory


def _operation(lifecycle_state: str = LifecycleState.COOLING) -> LifecycleOperation:
    return LifecycleOperation.objects.create(
        project_data=ProjectDataFactory(lifecycle_state=lifecycle_state),
        type=LifecycleOperationType.COOL,
        status=LifecycleOperationStatus.RUNNING,
        started_at=timezone.now(),
    )


def _data_monitoring_user(**kwargs):
    user = StaffUserFactory(**kwargs)
    user.groups.add(Group.objects.get(name=DATA_MONITORING_GROUP_NAME))
    return user


@pytest.fixture(name="alert_mock")
def alert_mock_fixture():
    with mock.patch(
        "data_management.failures.send_lifecycle_operation_failed_email"
    ) as alert:
        yield alert


@pytest.mark.django_db
def test_alert_sent_once_after_commit(django_capture_on_commit_callbacks, alert_mock):
    operation = _operation()

    with django_capture_on_commit_callbacks(execute=True):
        mark_operation_failed(operation, error_message="Boom.")
        assert not alert_mock.called

    alert_mock.assert_called_once_with(operation)


@pytest.mark.django_db
def test_failing_alert_does_not_propagate(
    django_capture_on_commit_callbacks, alert_mock, caplog
):
    alert_mock.side_effect = RuntimeError("SMTP down")
    operation = _operation()

    with django_capture_on_commit_callbacks(execute=True):
        mark_operation_failed(operation, error_message="Boom.")

    alert_mock.assert_called_once()
    assert "SMTP down" in caplog.text
    operation.refresh_from_db()
    assert operation.status == LifecycleOperationStatus.FAILED


@pytest.mark.django_db
def test_failure_alerts_data_monitoring_group_in_their_language(mailoutbox):
    english = _data_monitoring_user(preferred_language="en")
    french = _data_monitoring_user(preferred_language="fr")
    StaffUserFactory()  # not in the group
    operation = _operation()
    operation.error_message = "Tools API exploded."

    send_lifecycle_operation_failed_email(operation)

    emails = {email.to[0]: email for email in mailoutbox}
    assert len(mailoutbox) == 2
    assert set(emails) == {english.email, french.email}
    assert emails[english.email].subject == (
        "[Euphrosyne] Alert: data lifecycle operation failed for project "
        f"{operation.project_data.project.name}"
    )
    assert "Tools API exploded." in emails[english.email].body
    assert (
        f"/data_management/lifecycleoperation/{operation.operation_id}/change/"
        in emails[english.email].body
    )
    assert emails[french.email].subject.startswith("[Euphrosyne] Alerte : échec")
    assert "a échoué pour le projet" in emails[french.email].body


@pytest.mark.django_db
def test_no_alert_when_data_monitoring_group_is_empty(mailoutbox, caplog):
    operation = _operation()

    with caplog.at_level(logging.WARNING, logger="data_management.emails"):
        send_lifecycle_operation_failed_email(operation)

    assert not mailoutbox
    assert "No user in group 'data monitoring'" in caplog.text


@pytest.mark.django_db
def test_cool_project_dispatch_failure_alerts_once(
    django_capture_on_commit_callbacks, alert_mock
):
    project_data = ProjectDataFactory(lifecycle_state=LifecycleState.HOT)

    with mock.patch(
        "data_management.scheduler.post_cool_project",
        side_effect=requests.ConnectionError("unreachable"),
    ):
        with django_capture_on_commit_callbacks(execute=True):
            call_command("cool_project", project_data.project.slug, stdout=StringIO())

    operation = LifecycleOperation.objects.get(project_data=project_data)
    assert operation.status == LifecycleOperationStatus.FAILED
    assert operation.error_message == "Tools API request failed."
    assert operation.finished_at is not None
    alert_mock.assert_called_once()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "lifecycle_state,payload,error_message",
    [
        (
            LifecycleState.COOLING,
            {"status": "FAILED", "error_message": "AzCopy job failed."},
            "AzCopy job failed.",
        ),
        (
            # Verified copy, but the project cannot move from HOT to COOL.
            LifecycleState.HOT,
            {
                "status": "SUCCEEDED",
                "bytes_total": 10,
                "files_total": 2,
                "bytes_copied": 10,
                "files_copied": 2,
            },
            "Project lifecycle transition failed.",
        ),
    ],
)
def test_callback_failures_alert_once(
    lifecycle_state,
    payload,
    error_message,
    django_capture_on_commit_callbacks,
    alert_mock,
):
    operation = _operation(lifecycle_state)

    with django_capture_on_commit_callbacks(execute=True):
        response = Client().post(
            "/api/data-management/operations/callback",
            data={"operation_id": str(operation.operation_id), **payload},
            headers={"Authorization": f"Bearer {tools_api_backend_token()}"},
            content_type="application/json",
        )

    assert response.status_code == 200
    operation.refresh_from_db()
    assert operation.status == LifecycleOperationStatus.FAILED
    assert operation.error_message == error_message
    assert operation.bytes_copied == payload.get("bytes_copied")
    assert operation.files_copied == payload.get("files_copied")
    alert_mock.assert_called_once()
