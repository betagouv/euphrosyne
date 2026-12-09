from rest_framework.throttling import UserRateThrottle


class FeedbackRateThrottle(UserRateThrottle):
    """Limits the feedback messages one user can send."""

    scope = "feedback"
