import logging

import pytest
import sentry_sdk
from django.test import Client, override_settings
from django.urls import path
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport
from sentry_sdk.types import Event

from euphrosyne.sentry import (
    FILTERED,
    get_sentry_options,
    scrub_breadcrumb,
    scrub_event,
)

SECRET = "s3cr3t-T0ken"
URL = f"https://eros.c2rmf.cnrs.fr/rails/oeuvres/C2RMF1.json?token={SECRET}"


def test_scrub_event_masks_token_everywhere():
    event = {
        "message": f"HTTP error for url: {URL}",
        "logentry": {
            "message": "HTTP error when fetching object %s: %s",
            "params": ["C2RMF1", f"Max retries exceeded with url: {URL}"],
        },
        "exception": {
            "values": [
                {
                    "type": "MaxRetryError",
                    "value": f"HTTPSConnectionPool: Max retries exceeded with url: "
                    f"/rails/oeuvres/C2RMF1.json?token={SECRET} (Caused by ...)",
                    "stacktrace": {"frames": [{"vars": {"url": f"'{URL}'"}}]},
                },
                {"type": "ObjectProviderError", "value": ""},
            ]
        },
        "request": {
            "url": URL,
            "query_string": f"a=1&token={SECRET}&b=2",
        },
        "breadcrumbs": {
            "values": [
                {"category": "httplib", "data": {"url": URL, "method": "GET"}},
                {"message": f"Starting new HTTPS connection: {URL}"},
            ]
        },
        "extra": {"tuple": (f"access_token={SECRET}",), "count": 3},
    }

    scrubbed = scrub_event(event, {})

    assert SECRET not in repr(scrubbed)
    assert scrubbed["request"]["query_string"] == f"a=1&token={FILTERED}&b=2"
    assert scrubbed["request"]["url"] == (
        f"https://eros.c2rmf.cnrs.fr/rails/oeuvres/C2RMF1.json?token={FILTERED}"
    )
    assert scrubbed["exception"]["values"][0]["value"].endswith(
        f"?token={FILTERED} (Caused by ...)"
    )
    assert scrubbed["extra"]["count"] == 3


def test_scrub_event_keeps_events_without_token():
    event = {"message": "Nothing to hide", "tags": {"level": "error"}}
    assert scrub_event(event, {}) == event


def test_scrub_breadcrumb_masks_token():
    crumb = {"category": "httplib", "data": {"url": URL}}
    assert SECRET not in repr(scrub_breadcrumb(crumb, {}))


def test_sentry_client_uses_scrubbing_hooks():
    options = sentry_sdk.get_client().options
    assert options["before_send"] is scrub_event
    assert options["before_breadcrumb"] is scrub_breadcrumb


def test_sentry_client_uses_restrictive_data_collection():
    data_collection = sentry_sdk.get_client().options["data_collection"]
    assert data_collection["user_info"] is False
    assert data_collection["cookies"] == {"mode": "off"}
    assert data_collection["http_bodies"] == []
    assert data_collection["database_query_data"] is False
    assert data_collection["stack_frame_variables"]["mode"] == "denylist"
    assert data_collection["http_headers"]["request"]["mode"] == "denylist"


class _CapturingTransport(Transport):
    def __init__(self, options: dict | None = None) -> None:
        super().__init__(options)
        self.envelopes: list[Envelope] = []

    def capture_envelope(self, envelope: Envelope) -> None:
        self.envelopes.append(envelope)

    @property
    def events(self) -> list[Event]:
        return [
            event
            for event in (envelope.get_event() for envelope in self.envelopes)
            if event is not None
        ]


@pytest.fixture(name="sentry_events")
def sentry_events_fixture():
    """Swap in a client built from the production options that keeps events
    in memory instead of sending them."""
    previous_client = sentry_sdk.get_client()
    transport = _CapturingTransport()
    sentry_sdk.init(
        dsn="https://public@sentry.invalid/1",
        transport=transport,
        traces_sample_rate=0,
        **{
            key: value
            for key, value in get_sentry_options().items()
            if key != "traces_sample_rate"
        },
    )
    yield transport
    sentry_sdk.flush()
    sentry_sdk.get_global_scope().set_client(previous_client)


def test_logger_error_creates_event(sentry_events):
    logging.getLogger("lab.eros").error("EROS is down for %s", "C2RMF1")
    logging.getLogger("lab.eros").info("not an event")
    sentry_sdk.flush()

    messages = [
        event.get("logentry", {}).get("formatted") or event.get("message")
        for event in sentry_events.events
    ]
    assert messages == ["EROS is down for C2RMF1"]
    assert not any(
        item.data_category == "log"
        for envelope in sentry_events.envelopes
        for item in envelope.items
    )


def _failing_view(request):
    # Local variables whose values must not reach Sentry.
    # pylint: disable=unused-variable
    email = "someone@example.com"  # noqa: F841
    remote_addr = request.META["REMOTE_ADDR"]  # noqa: F841
    raise RuntimeError("boom")


urlpatterns = [path("sentry-boom/", _failing_view)]


@pytest.mark.django_db
@override_settings(ROOT_URLCONF=__name__)
def test_request_event_has_no_personal_data(sentry_events):
    client = Client(raise_request_exception=False)
    client.cookies["sessionid"] = "session-value"
    client.cookies["other"] = "cookie-value"

    client.post(
        "/sentry-boom/?token=" + SECRET,
        data={"name": "Jane Doe"},
        HTTP_X_FORWARDED_FOR="203.0.113.7",
        HTTP_X_REAL_IP="203.0.113.8",
        REMOTE_ADDR="203.0.113.9",
    )
    sentry_sdk.flush()

    (event,) = [e for e in sentry_events.events if e.get("exception")]
    raw = repr(event)
    request = event["request"]
    assert "user" not in event or not event["user"].get("ip_address")
    assert "cookies" not in request
    assert "data" not in request
    assert "env" not in request or "REMOTE_ADDR" not in request["env"]
    for value in ("203.0.113.7", "203.0.113.8", "203.0.113.9"):
        assert value not in raw
    for value in ("session-value", "cookie-value", "Jane Doe", SECRET):
        assert value not in raw
    (view_frame,) = [
        frame
        for frame in event["exception"]["values"][-1]["stacktrace"]["frames"]
        if frame["function"] == "_failing_view"
    ]
    assert FILTERED in view_frame["vars"]["email"]
    assert FILTERED in view_frame["vars"]["remote_addr"]
