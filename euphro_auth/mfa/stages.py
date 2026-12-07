from allauth.core.internal.httpkit import headed_redirect_response
from allauth.mfa.stages import AuthenticateStage
from django.contrib import messages
from django.utils.translation import gettext as _

from .services import has_unreadable_factor, is_mfa_required


class AdminAuthenticateStage(AuthenticateStage):
    """Ask for the second factor at sign-in only where MFA is enforced
    (administrators, unless MFA_ADMIN_REQUIRED is off)."""

    def handle(self) -> tuple:
        if is_mfa_required(self.login.user) and has_unreadable_factor(self.login.user):
            # The factor cannot be checked (e.g. after a SECRET_KEY change):
            # refuse the sign-in until a superuser resets the factor.
            messages.error(
                self.request,
                _(
                    "Your two-factor authentication can no longer be verified. "
                    "Contact an administrator to reset it."
                ),
            )
            return headed_redirect_response("account_login"), False
        return super().handle()

    def _should_handle(self, request) -> bool:
        return is_mfa_required(self.login.user) and super()._should_handle(request)
