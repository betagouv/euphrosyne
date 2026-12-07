import sentry_sdk

from euphrosyne.sentry import FILTERED, scrub_breadcrumb, scrub_event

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
