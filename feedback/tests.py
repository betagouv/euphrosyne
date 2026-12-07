from unittest import mock

import pytest
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from rest_framework import status

from euphro_auth.tests.factories import StaffUserFactory

from . import api_views
from .throttles import FeedbackRateThrottle

FORM_DATA = {
    "email": "user@example.com",
    "message": "This is a feedback message.",
    "name": "User",
}


def _image(name="screenshot.png", content=b"png-content", content_type="image/png"):
    return SimpleUploadedFile(name, content, content_type=content_type)


@pytest.fixture(name="feedback_settings")
def feedback_settings_fixture(settings):
    settings.DEFAULT_FROM_EMAIL = "no-reply@example.com"
    settings.FEEDBACK_EMAILS = ["feedback@example.com"]
    return settings


@pytest.fixture(name="user_client")
def user_client_fixture(db):  # pylint: disable=unused-argument
    client = Client()
    client.force_login(StaffUserFactory(email="account@example.com"))
    return client


@pytest.mark.usefixtures("feedback_settings")
def test_feedback_view_send_mail_with_attachment(user_client):
    response = user_client.post(
        "/api/feedback/", {**FORM_DATA, "attachments": [_image()]}
    )

    assert response.status_code == status.HTTP_200_OK
    assert len(mail.outbox) == 1
    message = mail.outbox[0]
    assert message.to == ["feedback@example.com"]
    assert message.reply_to == ["user@example.com"]
    assert "account@example.com" in message.body
    assert message.attachments == [("screenshot.png", b"png-content", "image/png")]


@pytest.mark.django_db
@pytest.mark.usefixtures("feedback_settings")
def test_feedback_view_requires_authentication():
    response = Client().post("/api/feedback/", FORM_DATA)

    assert response.status_code in (
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_403_FORBIDDEN,
    )
    assert not mail.outbox


@pytest.mark.usefixtures("feedback_settings")
def test_feedback_view_invalid_data_blank_message(user_client):
    response = user_client.post("/api/feedback/", {**FORM_DATA, "message": ""})

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert not mail.outbox


@pytest.mark.usefixtures("feedback_settings")
def test_feedback_view_rejects_non_image_attachment(user_client):
    response = user_client.post(
        "/api/feedback/",
        {
            **FORM_DATA,
            "attachments": [_image("file.html", b"<html>", "text/html")],
        },
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "attachments" in response.json()
    assert not mail.outbox


@pytest.mark.usefixtures("feedback_settings")
def test_feedback_view_rejects_files_outside_attachments_field(user_client):
    response = user_client.post("/api/feedback/", {**FORM_DATA, "other": _image()})

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert not mail.outbox


@pytest.mark.usefixtures("feedback_settings")
def test_feedback_view_rejects_too_many_attachments(user_client):
    response = user_client.post(
        "/api/feedback/",
        {**FORM_DATA, "attachments": [_image(f"{i}.png") for i in range(4)]},
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert not mail.outbox


@pytest.mark.usefixtures("feedback_settings")
def test_feedback_view_rejects_attachment_over_max_size_without_reading_it(
    user_client, monkeypatch
):
    monkeypatch.setattr("feedback.serializers.MAX_ATTACHMENT_SIZE", 10)
    with mock.patch("feedback.api_views.EmailMessage") as email_message_mock:
        response = user_client.post(
            "/api/feedback/",
            {**FORM_DATA, "attachments": [_image(content=b"x" * 11)]},
        )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "attachments" in response.json()
    email_message_mock.assert_not_called()


@pytest.mark.usefixtures("feedback_settings")
def test_feedback_view_rejects_large_body_before_parsing(user_client, monkeypatch):
    monkeypatch.setattr(api_views, "MAX_REQUEST_SIZE", 100)
    with mock.patch(
        "rest_framework.request.Request._load_data_and_files"
    ) as parse_mock:
        response = user_client.post(
            "/api/feedback/",
            {**FORM_DATA, "attachments": [_image(content=b"x" * 200)]},
        )

    assert response.status_code == status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
    parse_mock.assert_not_called()
    assert not mail.outbox


@pytest.mark.usefixtures("feedback_settings")
def test_feedback_view_is_rate_limited(user_client, monkeypatch):
    monkeypatch.setattr(FeedbackRateThrottle, "THROTTLE_RATES", {"feedback": "2/hour"})

    statuses = [
        user_client.post("/api/feedback/", FORM_DATA).status_code for _ in range(3)
    ]

    assert statuses == [
        status.HTTP_200_OK,
        status.HTTP_200_OK,
        status.HTTP_429_TOO_MANY_REQUESTS,
    ]
    assert len(mail.outbox) == 2
