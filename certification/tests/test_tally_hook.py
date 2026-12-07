import base64
import hashlib
import hmac
import json
from unittest import mock

from django.test import TestCase

from certification.certifications.models import (
    Certification,
    CertificationType,
    QuizCertification,
    QuizResult,
)
from certification.notifications.models import (
    CertificationNotification,
    NotificationType,
)
from certification.notifications.tokens import make_quiz_token
from lab.tests.factories import StaffUserFactory

from ..providers.tally.hooks import _validate_signature
from ..providers.tally.tests._mock import get_tally_data

PASSING_SCORE = 10


class TestTallyHook(TestCase):
    def setUp(self):
        self.certification = Certification.objects.create(
            name="test", type_of=CertificationType.QUIZ
        )
        QuizCertification.objects.create(
            certification=self.certification,
            passing_score=PASSING_SCORE,
            url="http://test.test",
        )
        self.user = StaffUserFactory()
        self.token = self._invite(self.user)

    def _invite(self, user):
        return make_quiz_token(
            CertificationNotification.objects.create(
                user=user,
                certification=self.certification,
                type_of=NotificationType.INVITATION_TO_COMPLETE,
            )
        )

    def test_validate_signature(self):
        request = mock.MagicMock()
        request.body = b"test"

        digest = hmac.new(
            "test".encode("utf-8"), request.body, digestmod=hashlib.sha256
        ).digest()
        computed_hmac = base64.b64encode(digest)

        request.headers = {"Tally-Signature": computed_hmac.decode("utf-8")}
        self.assertTrue(_validate_signature(request, "test"))

    @mock.patch(
        "certification.providers.tally.hooks._validate_signature",
        lambda _request, _secret_key: False,
    )
    def test_validate_signature_invalid(self):
        response = self.client.post(
            "/certification/hooks/tally", data=b"test", content_type="application/json"
        )

        assert response.status_code == 403

    @mock.patch(
        "certification.providers.tally.hooks._validate_signature",
        lambda _request, _secret_key: True,
    )
    def test_hook_when_no_certification(self):
        response = self.client.post(
            "/certification/hooks/tally", data=b"test", content_type="application/json"
        )
        assert response.status_code == 400
        assert response.json() == {"error": "Certificate name is required"}

    @mock.patch(
        "certification.providers.tally.hooks._validate_signature",
        lambda _request, _secret_key: True,
    )
    @mock.patch("certification.providers.tally.hooks.TallyWebhookData.from_tally_data")
    def test_hook_when_no_token(self, mock_from_tally_data: mock.MagicMock):
        mock_from_tally_data.return_value.quiz_token = None
        response = self.client.post(
            "/certification/hooks/tally",
            data=b'{"data": {"user_email": null, "score": "test"}}',
            content_type="application/json",
            headers={
                "Euphrosyne-Certification": self.certification.name,
                "Euphrosyne-QuizUrl": "http://test.test",
            },
        )
        assert response.status_code == 400
        assert response.json() == {"error": "Invalid quiz token"}

    @mock.patch(
        "certification.providers.tally.hooks._validate_signature",
        lambda _request, _secret_key: True,
    )
    @mock.patch("certification.providers.tally.hooks.TallyWebhookData.from_tally_data")
    def test_hook_when_no_score(self, mock_from_tally_data: mock.MagicMock):
        mock_from_tally_data.return_value.quiz_token = self.token
        mock_from_tally_data.return_value.score = None
        response = self.client.post(
            "/certification/hooks/tally",
            data=b'{"data": {"user_email": null, "score": "test"}}',
            content_type="application/json",
            headers={
                "Euphrosyne-Certification": self.certification.name,
                "Euphrosyne-QuizUrl": "http://test.test",
            },
        )
        assert response.status_code == 400
        assert response.json() == {"error": "Score is required"}

    @mock.patch(
        "certification.providers.tally.hooks._validate_signature",
        lambda _request, _secret_key: True,
    )
    @mock.patch("certification.providers.tally.hooks.TallyWebhookData.from_tally_data")
    def test_hook_when_score_is_zero(self, mock_from_tally_data: mock.MagicMock):
        mock_from_tally_data.return_value.quiz_token = self.token
        mock_from_tally_data.return_value.score = 0
        response = self.client.post(
            "/certification/hooks/tally",
            data=b'{"data": {"user_email": null, "score": 0}}',
            content_type="application/json",
            headers={
                "Euphrosyne-Certification": self.certification.name,
                "Euphrosyne-QuizUrl": "http://test.test",
            },
        )
        assert response.status_code == 200

    @mock.patch(
        "certification.providers.tally.hooks._validate_signature",
        lambda _request, _secret_key: True,
    )
    @mock.patch(
        "certification.providers.tally.hooks.create_quiz_result",
        mock.MagicMock(side_effect=Certification.DoesNotExist),
    )
    @mock.patch(
        "certification.providers.tally.hooks.get_invited_user",
        mock.MagicMock(return_value=mock.sentinel.user),
    )
    @mock.patch("certification.providers.tally.hooks.TallyWebhookData.from_tally_data")
    def test_hook_when_certification_do_not_exist(
        self, mock_from_tally_data: mock.MagicMock
    ):
        mock_from_tally_data.return_value.quiz_token = "token"
        mock_from_tally_data.return_value.score = 11.0
        response = self.client.post(
            "/certification/hooks/tally",
            data=b"{}",
            content_type="application/json",
            headers={
                "Euphrosyne-Certification": "wrongcertification",
                "Euphrosyne-QuizUrl": "http://test.test",
            },
        )
        assert response.status_code == 400
        assert response.json() == {"error": "Certification not found"}

    @mock.patch(
        "certification.providers.tally.hooks._validate_signature",
        lambda _request, _secret_key: True,
    )
    def test_tally_webhook_valid_when_passing_score(self):
        user = self.user
        success_score = PASSING_SCORE + 1
        response = self.client.post(
            "/certification/hooks/tally",
            data=json.dumps(get_tally_data(user.email, success_score, self.token)),
            content_type="application/json",
            headers={
                "Euphrosyne-Certification": self.certification.name,
                "Euphrosyne-QuizUrl": "http://test.test",
            },
        )

        assert response.status_code == 200

        quiz_result_qs = QuizResult.objects.filter(
            user=user, score=success_score, is_passed=True
        )
        assert quiz_result_qs.exists()
        assert CertificationNotification.objects.filter(
            user=user,
            certification=self.certification,
            type_of=NotificationType.SUCCESS,
            quiz_result=quiz_result_qs.first(),
        ).exists()

    @mock.patch(
        "certification.providers.tally.hooks._validate_signature",
        lambda _request, _secret_key: True,
    )
    def test_tally_webhook_valid_when_not_passing_score(self):
        user = self.user
        failed_score = PASSING_SCORE - 1
        response = self.client.post(
            "/certification/hooks/tally",
            data=json.dumps(get_tally_data(user.email, failed_score, self.token)),
            content_type="application/json",
            headers={
                "Euphrosyne-Certification": self.certification.name,
                "Euphrosyne-QuizUrl": "http://test.test",
            },
        )

        assert response.status_code == 200

        quiz_result_qs = QuizResult.objects.filter(
            user=user, score=failed_score, is_passed=False
        )
        assert quiz_result_qs.exists()
        assert not CertificationNotification.objects.filter(
            user=user,
            certification=self.certification,
            type_of=NotificationType.SUCCESS,
            quiz_result=quiz_result_qs.first(),
        ).exists()

    @mock.patch(
        "certification.providers.tally.hooks._validate_signature",
        lambda _request, _secret_key: True,
    )
    @mock.patch("certification.providers.tally.hooks.TallyWebhookData.from_tally_data")
    def test_hook_when_score_when_no_quiz_url(
        self, mock_from_tally_data: mock.MagicMock
    ):
        mock_from_tally_data.return_value.quiz_token = self.token
        mock_from_tally_data.return_value.score = 0
        response = self.client.post(
            "/certification/hooks/tally",
            data=b'{"data": {"user_email": "test@test.com", "score": 8}}',
            content_type="application/json",
            headers={
                "Euphrosyne-Certification": self.certification.name,
            },
        )
        assert response.status_code == 400
        assert response.json() == {"error": "quiz url is required"}

    @mock.patch(
        "certification.providers.tally.hooks._validate_signature",
        lambda _request, _secret_key: True,
    )
    @mock.patch("certification.providers.tally.hooks.TallyWebhookData.from_tally_data")
    def test_hook_when_invalid_quiz_url(self, mock_from_tally_data: mock.MagicMock):
        mock_from_tally_data.return_value.quiz_token = self.token
        mock_from_tally_data.return_value.score = 0
        response = self.client.post(
            "/certification/hooks/tally",
            data=b'{"data": {"user_email": null, "score": 0}}',
            content_type="application/json",
            headers={
                "Euphrosyne-Certification": self.certification.name,
                "Euphrosyne-QuizUrl": "http://invalid.test",
            },
        )
        assert response.status_code == 400
        assert response.json() == {"error": "Quiz with url not found"}

    def _post_result(self, payload, certification_name=None):
        return self.client.post(
            "/certification/hooks/tally",
            data=json.dumps(payload),
            content_type="application/json",
            headers={
                "Euphrosyne-Certification": certification_name
                or self.certification.name,
                "Euphrosyne-QuizUrl": "http://test.test",
            },
        )

    @mock.patch(
        "certification.providers.tally.hooks._validate_signature",
        lambda _request, _secret_key: True,
    )
    def test_result_is_attributed_to_invited_account_not_typed_email(self):
        other_user = StaffUserFactory()

        response = self._post_result(
            get_tally_data(other_user.email, PASSING_SCORE + 1, self.token)
        )

        assert response.status_code == 200
        assert QuizResult.objects.filter(user=self.user, is_passed=True).exists()
        assert not QuizResult.objects.filter(user=other_user).exists()

    @mock.patch(
        "certification.providers.tally.hooks._validate_signature",
        lambda _request, _secret_key: True,
    )
    def test_result_without_token_is_refused(self):
        response = self._post_result(get_tally_data(self.user.email, PASSING_SCORE))

        assert response.status_code == 400
        assert response.json() == {"error": "Invalid quiz token"}
        assert not QuizResult.objects.exists()

    @mock.patch(
        "certification.providers.tally.hooks._validate_signature",
        lambda _request, _secret_key: True,
    )
    def test_result_with_altered_token_is_refused(self):
        other_user = StaffUserFactory()
        other_token = self._invite(other_user)
        # Signed payload of one invitation with the signature of another.
        forged_token = f"{self.token.rsplit(':', 1)[0]}:{other_token.rsplit(':', 1)[1]}"

        for token in (forged_token, self.token + "x", "not-a-token"):
            response = self._post_result(
                get_tally_data(self.user.email, PASSING_SCORE, token)
            )
            assert response.status_code == 400

        assert not QuizResult.objects.exists()

    @mock.patch(
        "certification.providers.tally.hooks._validate_signature",
        lambda _request, _secret_key: True,
    )
    def test_result_with_token_of_another_certification_is_refused(self):
        other_certification = Certification.objects.create(
            name="other", type_of=CertificationType.QUIZ
        )
        QuizCertification.objects.create(
            certification=other_certification,
            passing_score=PASSING_SCORE,
            url="http://test.test",
        )

        response = self._post_result(
            get_tally_data(self.user.email, PASSING_SCORE, self.token),
            certification_name=other_certification.name,
        )

        assert response.status_code == 400
        assert not QuizResult.objects.exists()

    @mock.patch(
        "certification.providers.tally.hooks._validate_signature",
        lambda _request, _secret_key: True,
    )
    def test_result_does_not_change_existing_names(self):
        self.user.first_name, self.user.last_name = "Ada", "Lovelace"
        self.user.save()
        payload = get_tally_data(self.user.email, PASSING_SCORE, self.token)
        payload["data"]["fields"] += [
            {"key": "f", "label": "First name", "type": "INPUT_TEXT", "value": "X"},
            {"key": "l", "label": "Last name", "type": "INPUT_TEXT", "value": "Y"},
        ]

        assert self._post_result(payload).status_code == 200

        self.user.refresh_from_db()
        assert (self.user.first_name, self.user.last_name) == ("Ada", "Lovelace")

    @mock.patch(
        "certification.providers.tally.hooks._validate_signature",
        lambda _request, _secret_key: True,
    )
    def test_result_fills_missing_names_of_invited_account(self):
        self.user.first_name, self.user.last_name = "", ""
        self.user.save()
        payload = get_tally_data(self.user.email, PASSING_SCORE, self.token)
        payload["data"]["fields"] += [
            {"key": "f", "label": "First name", "type": "INPUT_TEXT", "value": "Ada"},
            {
                "key": "l",
                "label": "Last name",
                "type": "INPUT_TEXT",
                "value": "Lovelace",
            },
        ]

        assert self._post_result(payload).status_code == 200

        self.user.refresh_from_db()
        assert (self.user.first_name, self.user.last_name) == ("Ada", "Lovelace")
