import os
from io import StringIO
from unittest import mock

import pytest
import requests
from django.core.management import call_command

from data_management.models import LifecycleState
from lab.management.commands.check_project_data_availability import (
    REQUEST_TIMEOUT_SECONDS,
    RETRY_DELAY_SECONDS,
)
from lab.tests.factories import FinishedProject

COMMAND_MODULE = "lab.management.commands.check_project_data_availability"


def _available_response(*, available: bool) -> mock.Mock:
    response = mock.Mock(ok=True)
    response.json.return_value = {"available": available}
    return response


@pytest.mark.django_db
def test_check_project_data_availability_only_checks_hot_projects():
    hot_project = FinishedProject(is_data_available=False)
    cooling_project = FinishedProject(is_data_available=False)

    hot_project.project_data.lifecycle_state = LifecycleState.HOT
    hot_project.project_data.save(update_fields=["lifecycle_state"])
    cooling_project.project_data.lifecycle_state = LifecycleState.COOLING
    cooling_project.project_data.save(update_fields=["lifecycle_state"])

    with (
        mock.patch(
            "lab.management.commands.check_project_data_availability."
            "tools_api_backend_token",
            return_value="fake-token",
        ),
        mock.patch(
            "lab.management.commands.check_project_data_availability.requests.get",
            return_value=_available_response(available=True),
        ) as get_mock,
    ):

        call_command("check_project_data_availability", stdout=StringIO())

    hot_project.refresh_from_db()
    cooling_project.refresh_from_db()

    assert hot_project.is_data_available is True
    assert cooling_project.is_data_available is False
    get_mock.assert_called_once_with(
        os.environ["EUPHROSYNE_TOOLS_API_URL"] + f"/data/available/{hot_project.slug}",
        timeout=REQUEST_TIMEOUT_SECONDS,
        headers={"Authorization": "Bearer fake-token"},
    )


@pytest.mark.django_db
def test_check_project_data_availability_checks_all_projects_without_data_management():
    hot_project = FinishedProject(is_data_available=False)
    cool_project = FinishedProject(is_data_available=False)

    hot_project.project_data.lifecycle_state = LifecycleState.HOT
    hot_project.project_data.save(update_fields=["lifecycle_state"])
    cool_project.project_data.lifecycle_state = LifecycleState.COOL
    cool_project.project_data.save(update_fields=["lifecycle_state"])

    with (
        mock.patch(
            "lab.management.commands.check_project_data_availability."
            "tools_api_backend_token",
            return_value="fake-token",
        ),
        mock.patch(
            "lab.management.commands.check_project_data_availability.apps.is_installed",
            return_value=False,
        ),
        mock.patch(
            "lab.management.commands.check_project_data_availability.requests.get",
            return_value=_available_response(available=False),
        ) as get_mock,
    ):

        call_command("check_project_data_availability", stdout=StringIO())

    requested_urls = {call.args[0] for call in get_mock.call_args_list}

    assert get_mock.call_count == 2
    assert requested_urls == {
        os.environ["EUPHROSYNE_TOOLS_API_URL"] + f"/data/available/{hot_project.slug}",
        os.environ["EUPHROSYNE_TOOLS_API_URL"] + f"/data/available/{cool_project.slug}",
    }
    for call in get_mock.call_args_list:
        assert call.kwargs == {
            "timeout": REQUEST_TIMEOUT_SECONDS,
            "headers": {"Authorization": "Bearer fake-token"},
        }


def _hot_project():
    project = FinishedProject(is_data_available=False)
    project.project_data.lifecycle_state = LifecycleState.HOT
    project.project_data.save(update_fields=["lifecycle_state"])
    return project


def _run_command(get_side_effect):
    with (
        mock.patch(
            f"{COMMAND_MODULE}.tools_api_backend_token", return_value="fake-token"
        ),
        mock.patch(
            f"{COMMAND_MODULE}.requests.get", side_effect=get_side_effect
        ) as get_mock,
        mock.patch(f"{COMMAND_MODULE}.time.sleep") as sleep_mock,
        mock.patch(f"{COMMAND_MODULE}.sentry_sdk.capture_message") as capture_mock,
    ):
        call_command(
            "check_project_data_availability", stdout=StringIO(), stderr=StringIO()
        )
    return get_mock, sleep_mock, capture_mock


@pytest.mark.django_db
def test_check_project_data_availability_retries_failed_project_later():
    slow_project = _hot_project()
    other_project = _hot_project()
    calls: dict[str, int] = {}

    def get(url, **kwargs):
        calls[url] = calls.get(url, 0) + 1
        if url.endswith(slow_project.slug) and calls[url] == 1:
            raise requests.exceptions.ReadTimeout()
        return _available_response(available=True)

    get_mock, sleep_mock, capture_mock = _run_command(get)

    slow_project.refresh_from_db()
    other_project.refresh_from_db()
    assert slow_project.is_data_available is True
    assert other_project.is_data_available is True
    # The failed project is checked again after the others, after a pause.
    assert get_mock.call_args_list[-1].args[0].endswith(slow_project.slug)
    assert get_mock.call_count == 3
    sleep_mock.assert_called_once_with(RETRY_DELAY_SECONDS)
    capture_mock.assert_not_called()


@pytest.mark.django_db
def test_check_project_data_availability_reports_persistent_failures_once():
    unavailable_project = _hot_project()
    unreachable_project = _hot_project()
    checked_project = _hot_project()

    def get(url, **kwargs):
        if url.endswith(unavailable_project.slug):
            return mock.Mock(ok=False, status_code=503, text="unavailable")
        if url.endswith(unreachable_project.slug):
            raise requests.exceptions.ConnectionError()
        return _available_response(available=True)

    get_mock, sleep_mock, capture_mock = _run_command(get)

    checked_project.refresh_from_db()
    assert checked_project.is_data_available is True
    # Each failed project is tried twice, the others once.
    assert get_mock.call_count == 5
    sleep_mock.assert_called_once_with(RETRY_DELAY_SECONDS)
    capture_mock.assert_called_once_with(
        "Failed to check project data availability", level="error"
    )


@pytest.mark.django_db
def test_check_project_data_availability_does_not_wait_without_failure():
    _hot_project()

    _, sleep_mock, capture_mock = _run_command(
        lambda url, **kwargs: _available_response(available=False)
    )

    sleep_mock.assert_not_called()
    capture_mock.assert_not_called()
