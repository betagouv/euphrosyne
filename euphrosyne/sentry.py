"""Sentry hooks that keep secrets passed in URL query strings out of events.

Some upstream services (EROS for instance) authenticate with a ``token`` query
parameter. That URL ends up in log messages, exception values (urllib3 retries,
timeouts), request data and breadcrumbs, so every string of the event is
scrubbed before it leaves the process.
"""

import re
import typing

FILTERED = "[Filtered]"

# Matches ``token=<value>`` as well as ``access_token=``, ``csrf_token=``, etc.,
# in query strings, URL-encoded bodies or free text.
_TOKEN_PARAM_RE = re.compile(r"(?i)(token=)[^&\s'\"#<>,;)\]]+")


def scrub_string(value: str) -> str:
    return _TOKEN_PARAM_RE.sub(rf"\g<1>{FILTERED}", value)


def _scrub(value: typing.Any) -> typing.Any:
    if isinstance(value, str):
        return scrub_string(value)
    if isinstance(value, dict):
        return {key: _scrub(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_scrub(item) for item in value)
    return value


def scrub_event(event: dict, _hint: dict | None = None) -> dict:
    """``before_send`` hook: mask token query parameters anywhere in the event
    (message, log entry params, exception values, request URL and query string,
    breadcrumbs, frame variables)."""
    return _scrub(event)


def scrub_breadcrumb(crumb: dict, _hint: dict | None = None) -> dict:
    """``before_breadcrumb`` hook: mask token query parameters (``httplib``
    breadcrumbs record the full request URL)."""
    return _scrub(crumb)
