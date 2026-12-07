from ..dataclasses import TallyWebhookData
from ._mock import get_tally_data


def test_tally_data():
    email = "test"
    score = 14.0
    data = TallyWebhookData.from_tally_data(get_tally_data(email, score))

    assert data.user_email == email
    assert data.score == score


def test_tally_data_quiz_token():
    assert TallyWebhookData.from_tally_data(get_tally_data("a", 1.0)).quiz_token is None
    data = TallyWebhookData.from_tally_data(get_tally_data("a", 1.0, token="signed"))
    assert data.quiz_token == "signed"
