import hashlib

from rest_framework.throttling import ScopedRateThrottle, SimpleRateThrottle


class DataRequestRateThrottle(ScopedRateThrottle):
    """Limits the data requests created from one client address.

    Only submissions count: CORS preflight requests precede each of them.
    """

    def allow_request(self, request, view):
        if request.method != "POST":
            return True
        return super().allow_request(request, view)


class DataRequestRecipientRateThrottle(SimpleRateThrottle):
    """Limits data requests, and so emails, sent to one email address."""

    scope = "data_request_recipient"

    def get_cache_key(self, request, view):
        if request.method != "POST":
            return None
        email = request.data.get("user_email")
        if not isinstance(email, str) or not email.strip():
            return None
        ident = hashlib.sha256(email.strip().lower().encode()).hexdigest()
        return self.cache_format % {"scope": self.scope, "ident": ident}
