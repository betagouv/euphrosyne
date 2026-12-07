import datetime
from unittest import mock

import pytest
from django.utils import timezone
from rest_framework import serializers

from lab.tests import factories

from ..api_views import DataRequestCreateAPIView, DataRequestSerializer


@pytest.mark.django_db
def test_data_request_create_api_view_send_mail():
    data = DataRequestSerializer(
        None,
        {
            "user_email": "dev@euphrosyne.fr",
            "user_first_name": "Dev",
            "user_last_name": "euphrosyne",
            "user_institution": "euphrosyne Institute of Technology",
            "description": "I need this data for my research.",
            "runs": [factories.PublicDataRun().id],
        },
    )
    data.is_valid(raise_exception=True)

    with mock.patch(
        "data_request.api_views.send_data_request_created_email"
    ) as send_mail_mock:
        DataRequestCreateAPIView().perform_create(serializer=data)
        send_mail_mock.assert_called_with("dev@euphrosyne.fr")


@pytest.mark.django_db
def test_data_request_create_api_view_when_embargoed_run():
    data = DataRequestSerializer(
        None,
        {
            "user_email": "dev@euphrosyne.fr",
            "user_first_name": "Dev",
            "user_last_name": "euphrosyne",
            "user_institution": "euphrosyne Institute of Technology",
            "description": "I need this data for my research.",
            "runs": [factories.RunFactory().id],
        },
    )
    with pytest.raises(serializers.ValidationError):
        data.is_valid(raise_exception=True)


def _data_request_serializer(run):
    return DataRequestSerializer(
        None,
        {
            "user_email": "dev@euphrosyne.fr",
            "user_first_name": "Dev",
            "user_last_name": "euphrosyne",
            "user_institution": "euphrosyne Institute of Technology",
            "description": "I need this data for my research.",
            "runs": [run.id],
        },
    )


@pytest.mark.django_db
def test_data_request_serializer_refuses_run_of_confidential_project():
    run = factories.PublicDataRun(project__confidential=True)

    serializer = _data_request_serializer(run)

    assert not serializer.is_valid()
    assert "runs" in serializer.errors


@pytest.mark.django_db
def test_data_request_serializer_refuses_run_of_project_without_leader():
    # Not published in the catalog: no leader has accepted the terms of use.
    run = factories.NotEmbargoedRun()

    serializer = _data_request_serializer(run)

    assert not serializer.is_valid()
    assert "runs" in serializer.errors


@pytest.mark.django_db
def test_data_request_serializer_refuses_run_under_embargo():
    run = factories.PublicDataRun(
        embargo_date=timezone.now().date() + datetime.timedelta(days=1)
    )

    serializer = _data_request_serializer(run)

    assert not serializer.is_valid()
    assert "runs" in serializer.errors
