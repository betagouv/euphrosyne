# pylint: disable=protected-access
import logging
from unittest import mock

import pytest
import requests
from django.conf import settings

from ...models import Era, ObjectGroup
from ...providers import (
    ObjectProviderError,
    construct_image_url,
    fetch_full_objectgroup,
    fetch_partial_objectgroup,
)
from ...providers.eros import ErosProvider

EROS_RESPONSE = {
    "ctechnique": "majolique lustrée",
    "dtfrom": "1500",
    "dtto": "1600",
    "inv": "ODUT 01107",
    "local": "France, Paris, musée du Petit Palais",
    "owner": "France, Paris, ville",
    "support": "terre cuite",
    "technique": "glaçure",
    "title": "Majolique",
    "worknbr": "C2RMF65980",
}


@mock.patch(
    "lab.objects.providers.eros.ErosProvider._fetch_raw_data",
    return_value=EROS_RESPONSE,
)
def test_fetch_partial_objectgroup_from_c2rmf(_):
    assert fetch_partial_objectgroup("eros", "C2RMF65980") == {
        "label": "Majolique",
    }


@mock.patch(
    "lab.objects.providers.eros.ErosProvider._fetch_raw_data",
    return_value=EROS_RESPONSE,
)
def test_fetch_full_objectgroup_from_c2rmf(_):
    og = fetch_full_objectgroup("eros", "C2RMF65980")
    assert isinstance(og, ObjectGroup)
    assert og.object_count == 1
    assert og.label == "Majolique"
    assert isinstance(og.dating_era, Era)
    assert og.dating_era.label == "1500"
    assert og.inventory == "ODUT 01107"
    assert og.materials == ["terre cuite"]


@mock.patch("lab.objects.providers.eros.settings")
def test_construct_image_url_from_eros_path(mock_settings):

    mock_settings.EROS_BASE_IMAGE_URL = "http://example.com"
    mock_settings.EUPHROSYNE_TOOLS_API_URL = "http://tools.example.com"

    path = "C2RMF12345/67890"
    expected_url = "http://example.com/iiif/pyr-C2RMF1/C2RMF12345/67890.tif/full/500,/0/default.jpg?token="  # pylint: disable=line-too-long
    assert construct_image_url("eros", path).startswith(expected_url)

    path = "F12345/67890"
    expected_url = (
        "http://example.com/iiif/pyr-F1/F12345/67890.tif/full/500,/0/default.jpg?token="
    )
    assert construct_image_url("eros", path).startswith(expected_url)

    path = "Z12345/67890"
    expected_url = (
        "http://example.com/iiif/pyr-FZ/Z12345/67890.tif/full/500,/0/default.jpg?token="
    )
    assert construct_image_url("eros", path).startswith(expected_url)

    # Euphro tools token when EROS_BASE_IMAGE_URL is None
    mock_settings.EROS_BASE_IMAGE_URL = None
    path = "C2RMF12345/67890"
    expected_url = "http://tools.example.com/eros/iiif/pyr-C2RMF1/C2RMF12345/67890.tif/full/500,/0/default.jpg?token="  # pylint: disable=line-too-long
    assert construct_image_url("eros", path).startswith(expected_url)


@pytest.fixture(name="eros_provider")
def eros_provider_fixture(monkeypatch):
    monkeypatch.setenv("EROS_HTTP_TOKEN", "secret-token")
    ErosProvider._fetch_raw_data.cache_clear()
    yield ErosProvider()
    ErosProvider._fetch_raw_data.cache_clear()


def test_default_eros_base_url_uses_https():
    assert settings.EROS_BASE_URL == "https://eros.c2rmf.cnrs.fr"


@mock.patch("lab.objects.providers.eros.requests.get")
def test_fetch_raw_data_calls_eros_over_https(get_mock, eros_provider):
    get_mock.return_value.status_code = 200
    get_mock.return_value.json.return_value = EROS_RESPONSE

    assert eros_provider._fetch_raw_data("C2RMF65980") == EROS_RESPONSE

    get_mock.assert_called_once_with(
        "https://eros.c2rmf.cnrs.fr/rails/oeuvres/C2RMF65980.json",
        params={"token": "secret-token"},
        timeout=5,
    )


@pytest.mark.parametrize(
    "error",
    [
        requests.ConnectTimeout("connect timeout ?token=secret-token"),
        requests.ReadTimeout("read timeout ?token=secret-token"),
        requests.ConnectionError("Max retries exceeded ?token=secret-token"),
    ],
)
@mock.patch("lab.objects.providers.eros.requests.get")
def test_fetch_raw_data_unreachable_logs_warning(
    get_mock, error, eros_provider, caplog
):
    get_mock.side_effect = error

    with caplog.at_level(logging.DEBUG, logger="ErosProvider"):
        with pytest.raises(ObjectProviderError) as exc_info:
            eros_provider._fetch_raw_data("C2RMF65980")

    assert exc_info.value.__cause__ is error
    assert [record.levelno for record in caplog.records] == [logging.WARNING]
    assert "secret-token" not in caplog.text


@mock.patch("lab.objects.providers.eros.requests.get")
def test_fetch_raw_data_http_error_logs_error(get_mock, eros_provider, caplog):
    response = requests.Response()
    response.status_code = 500
    get_mock.return_value.raise_for_status.side_effect = requests.HTTPError(
        "500 Server Error for url: https://eros/x.json?token=secret-token",
        response=response,
    )

    with caplog.at_level(logging.DEBUG, logger="ErosProvider"):
        with pytest.raises(ObjectProviderError):
            eros_provider._fetch_raw_data("C2RMF65980")

    assert [record.levelno for record in caplog.records] == [logging.ERROR]
    assert "status 500" in caplog.text
    assert "secret-token" not in caplog.text


@mock.patch("lab.objects.providers.eros.requests.get")
def test_fetch_raw_data_invalid_json_logs_error(get_mock, eros_provider, caplog):
    get_mock.return_value.status_code = 200
    get_mock.return_value.json.side_effect = ValueError("invalid json")

    with caplog.at_level(logging.DEBUG, logger="ErosProvider"):
        with pytest.raises(ObjectProviderError):
            eros_provider._fetch_raw_data("C2RMF65980")

    assert [record.levelno for record in caplog.records] == [logging.ERROR]
