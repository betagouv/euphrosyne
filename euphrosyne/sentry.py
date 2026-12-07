"""Sentry hooks that keep secrets passed in URL query strings out of events.

Some upstream services (EROS for instance) authenticate with a ``token`` query
parameter. That URL ends up in log messages, exception values (urllib3 retries,
timeouts), request data and breadcrumbs, so every string of the event is
scrubbed before it leaves the process.
"""

import logging
import re
import typing

from sentry_sdk.integrations.django import DjangoIntegration
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.types import Breadcrumb, BreadcrumbHint, Event, Hint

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


def scrub_event(event: Event, _hint: Hint) -> Event | None:
    """``before_send`` hook: mask token query parameters anywhere in the event
    (message, log entry params, exception values, request URL and query string,
    breadcrumbs, frame variables)."""
    return _scrub(event)


def scrub_breadcrumb(crumb: Breadcrumb, _hint: BreadcrumbHint) -> Breadcrumb | None:
    """``before_breadcrumb`` hook: mask token query parameters (``httplib``
    breadcrumbs record the full request URL)."""
    return _scrub(crumb)


# Client IP addresses and proxy headers: sentry-sdk 2.x dropped them when
# ``send_default_pii`` was False, 3.x only filters its generic secret denylist.
_IP_TERMS = ["ip_address", "remote_addr", "forwarded", "real-ip", "real_ip"]

# What sentry-sdk 3 may collect (the ``data_collection`` option replaced
# ``send_default_pii``; its defaults collect users, IPs, cookies, bodies and
# unfiltered local variables). Keep it no wider than the 2.x configuration:
# no user identity nor IP, no cookies, no HTTP bodies, no SQL parameters
# (2.x only recorded them behind an experiment flag), headers and frame
# variables filtered by key.
DATA_COLLECTION: dict[str, typing.Any] = {
    "user_info": False,
    "cookies": {"mode": "off"},
    "http_headers": {
        "request": {"mode": "denylist", "terms": [*_IP_TERMS, "client-ip"]},
    },
    "http_bodies": [],
    "database_query_data": False,
    "stack_frame_variables": {
        "mode": "denylist",
        "terms": [*_IP_TERMS, "cookie", "email"],
    },
}


def get_sentry_options() -> dict[str, typing.Any]:
    """Options passed to ``sentry_sdk.init`` (besides DSN and environment)."""
    return {
        "integrations": [
            DjangoIntegration(),
            # Not enabled by default anymore in sentry-sdk 3. ``logger.error``
            # calls must keep creating events; ``level=None`` disables Sentry
            # Logs (always on in 3.x), which would ship every INFO record.
            LoggingIntegration(level=None, event_level=logging.ERROR),
        ],
        "traces_sample_rate": 0.1,
        "data_collection": DATA_COLLECTION,
        "before_send": scrub_event,
        "before_breadcrumb": scrub_breadcrumb,
    }
