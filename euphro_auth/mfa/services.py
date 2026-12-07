"""Multi-factor authentication (TOTP, allauth.mfa) for lab administrators."""

import logging

from allauth.account.internal.flows.login import (
    AUTHENTICATION_METHODS_SESSION_KEY,
    get_authentication_records,
)
from allauth.mfa.models import Authenticator
from django.conf import settings
from django.contrib.auth import SESSION_KEY
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.models import Session
from django.http import HttpRequest
from django.utils import timezone

from lab.permissions import is_lab_admin

from ..models import User
from .adapter import is_readable

logger = logging.getLogger(__name__)


def is_mfa_required(user: User | AnonymousUser) -> bool:
    """Whether a second factor is enforced for this user."""
    return bool(
        settings.MFA_ADMIN_REQUIRED and user.is_authenticated and is_lab_admin(user)
    )


def has_totp(user: User) -> bool:
    return Authenticator.objects.filter(
        user_id=user.pk, type=Authenticator.Type.TOTP
    ).exists()


def is_session_verified(request: HttpRequest, user: User | AnonymousUser) -> bool:
    """Whether this session went through a second factor for this user.

    allauth records, in the session, each authentication method used: a second
    factor is only recorded at sign-in (AuthenticateStage), a signed-in session
    never becomes verified (see AccountGatesMiddleware). Removing
    a factor, or a reset by a superuser, ends the user's other sessions and
    forgets the second factor of the current one (end_sessions,
    forget_verification), so the records alone are enough."""
    if not user.is_authenticated:
        return False
    return any(
        record.get("method") == "mfa"
        for record in get_authentication_records(request, user)
    )


def forget_verification(request: HttpRequest) -> None:
    """Drop the second-factor records of the current session."""
    records = request.session.get(AUTHENTICATION_METHODS_SESSION_KEY, [])
    request.session[AUTHENTICATION_METHODS_SESSION_KEY] = [
        record for record in records if record.get("method") != "mfa"
    ]


def end_sessions(user: User, keep: str | None = None) -> int:
    """Delete the user's sessions, except the one whose key is ``keep``.

    Sessions are not indexed by user: this decodes every unexpired session, which
    is fine for a rare event such as a factor removal or reset."""
    ended = 0
    sessions = Session.objects.filter(expire_date__gt=timezone.now())
    if keep:
        sessions = sessions.exclude(session_key=keep)
    for session in sessions.iterator():
        if session.get_decoded().get(SESSION_KEY) == str(user.pk):
            session.delete()
            ended += 1
    return ended


def has_unreadable_factor(user: User) -> bool:
    """Whether a TOTP secret of the user can no longer be decrypted, after a
    SECRET_KEY change. The factor is kept: sign-in is refused until a
    superuser resets it (admin or ``reset_mfa``)."""
    for authenticator in Authenticator.objects.filter(
        user_id=user.pk, type=Authenticator.Type.TOTP
    ):
        if not is_readable(authenticator.data["secret"]):
            logger.warning(
                "Sign-in of user %s refused: their MFA TOTP secret cannot be "
                "decrypted with the current SECRET_KEY",
                user.pk,
            )
            return True
    return False


def remove_factors(user: User) -> int:
    """Superuser reset: remove the user's factors and sign them out everywhere."""
    count, _ = Authenticator.objects.filter(user_id=user.pk).delete()
    end_sessions(user)
    return count
