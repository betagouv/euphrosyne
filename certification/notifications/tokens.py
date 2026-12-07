"""Signed token identifying the account a quiz invitation was sent to.

The token is added to the quiz link and sent back by the quiz provider in a hidden
field: the result is attributed to that account, whatever the respondent typed.
"""

from django.core import signing

SALT = "certification.notifications.quiz-invitation"


def make_quiz_token(notification) -> str:
    return signing.dumps(
        {"user": notification.user_id, "notification": notification.id}, salt=SALT
    )


def get_invited_user(token: str | None, certification_name: str):
    """Return the user the invitation behind `token` was sent to, for this
    certification, or None if the token is missing, altered or does not match."""
    # pylint: disable=import-outside-toplevel
    from .models import CertificationNotification

    if not token:
        return None
    try:
        payload = signing.loads(token, salt=SALT)
        notification_id, user_id = payload["notification"], payload["user"]
    except (signing.BadSignature, KeyError, TypeError):
        return None
    notification = (
        CertificationNotification.objects.filter(
            id=notification_id,
            user_id=user_id,
            certification__name=certification_name,
        )
        .select_related("user")
        .first()
    )
    return notification.user if notification else None
