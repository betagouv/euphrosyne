"""Object group popups only attach object groups to runs the user can access."""

from unittest import mock
from urllib.parse import urlencode

import pytest
from django.contrib.admin.options import IS_POPUP_VAR
from django.urls import reverse

from euphro_auth.tests import factories as auth_factories
from lab.tests import factories

from ..models import ObjectGroup

ADD_FORM_DATA = {
    "label": "Popup object group",
    "object_count": "1",
    "object_set-TOTAL_FORMS": "0",
    "object_set-INITIAL_FORMS": "0",
    "objectgroupthumbnail_set-TOTAL_FORMS": "0",
    "objectgroupthumbnail_set-INITIAL_FORMS": "0",
    IS_POPUP_VAR: "1",
}


def _add_url(run_id) -> str:
    return (
        reverse("admin:lab_objectgroup_add")
        + "?"
        + urlencode({"run": run_id, IS_POPUP_VAR: "1"})
    )


def _import_url(run_id) -> str:
    return (
        reverse("admin:lab_objectgroup_erosimport")
        + "?"
        + urlencode({"run": run_id, IS_POPUP_VAR: "1"})
    )


@pytest.fixture(name="other_run")
def other_run_fixture(db):  # pylint: disable=unused-argument
    return factories.RunFactory(project=factories.ProjectWithLeaderFactory())


@pytest.fixture(name="member")
def member_fixture(db):  # pylint: disable=unused-argument
    return factories.ProjectWithLeaderFactory().leader.user


@pytest.mark.django_db
@pytest.mark.parametrize("method", ["get", "post"])
def test_add_popup_refuses_run_of_another_project(client, member, other_run, method):
    client.force_login(member)
    response = getattr(client, method)(
        _add_url(other_run.id), ADD_FORM_DATA if method == "post" else None
    )
    assert response.status_code == 403
    assert not other_run.run_object_groups.exists()
    assert not ObjectGroup.objects.filter(label="Popup object group").exists()


@pytest.mark.django_db
@pytest.mark.parametrize("is_lab_admin", [False, True])
def test_add_popup_attaches_accessible_run(client, is_lab_admin):
    run = factories.RunFactory(project=factories.ProjectWithLeaderFactory())
    user = (
        auth_factories.LabAdminUserFactory()
        if is_lab_admin
        else run.project.leader.user
    )
    client.force_login(user)
    response = client.get(_add_url(run.id))
    assert response.status_code == 200
    assert response.context["objectgroup_run"] == {"id": run.id, "label": run.label}

    response = client.post(_add_url(run.id), ADD_FORM_DATA)
    assert response.status_code == 200
    assert run.run_object_groups.filter(label="Popup object group").exists()


@pytest.mark.django_db
@pytest.mark.parametrize("method", ["get", "post"])
def test_import_popup_refuses_run_of_another_project(client, member, other_run, method):
    client.force_login(member)
    with mock.patch("lab.objects.forms.fetch_partial_objectgroup") as fetch:
        fetch.return_value = {"label": "Imported object"}
        response = getattr(client, method)(
            _import_url(other_run.id),
            (
                {"provider_object_id": "abc", "label": "x", IS_POPUP_VAR: "1"}
                if method == "post"
                else None
            ),
        )
    assert response.status_code == 403
    assert not other_run.run_object_groups.exists()
    assert not ObjectGroup.objects.filter(label="Imported object").exists()


@pytest.mark.django_db
def test_import_popup_attaches_accessible_run(client):
    run = factories.RunFactory(project=factories.ProjectWithLeaderFactory())
    client.force_login(run.project.leader.user)
    with mock.patch("lab.objects.forms.fetch_partial_objectgroup") as fetch:
        fetch.return_value = {"label": "Imported object"}
        response = client.post(
            _import_url(run.id),
            {"provider_object_id": "abc", "label": "x", IS_POPUP_VAR: "1"},
        )
    assert response.status_code == 200
    assert run.run_object_groups.filter(label="Imported object").exists()
