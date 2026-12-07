import pytest
from django.test import Client

from euphro_auth.tests.factories import LabAdminUserFactory
from lab.measuring_points.models import MeasuringPoint, MeasuringPointImage
from lab.models import ObjectGroup
from lab.objects.models import RunObjectGroup, RunObjetGroupImage
from lab.tests import factories


@pytest.mark.parametrize("method", ["get", "post"])
def test_run_object_group_image_permissions(project_api_context, method):
    context = project_api_context
    group = RunObjectGroup.objects.create(
        run=context.run, objectgroup=factories.ObjectGroupFactory()
    )
    image = RunObjetGroupImage.objects.create(run_object_group=group, path="old.jpg")
    other_group = RunObjectGroup.objects.create(
        run=factories.RunFactory(), objectgroup=group.objectgroup
    )
    RunObjetGroupImage.objects.create(run_object_group=other_group, path="other.jpg")
    response = getattr(context.client, method)(
        f"/api/lab/run_objectgroups/{group.id}/images",
        (
            {"path": "new.jpg", "transform": {"width": 100, "height": 100}}
            if method == "post"
            else {}
        ),
        content_type="application/json",
    )
    assert response.status_code == (
        (201 if method == "post" else 200) if context.can_access_project else 403
    )
    if method == "get" and context.can_access_project:
        assert [item["id"] for item in response.json()] == [image.id]
    assert RunObjetGroupImage.objects.filter(run_object_group=group).count() == (
        2 if method == "post" and context.can_access_project else 1
    )


def test_object_group_create_permissions(project_api_context):
    context = project_api_context
    allowed = bool(context.user and context.user.is_staff)
    response = context.client.post(
        "/api/lab/objectgroups",
        {"label": "New object"},
        content_type="application/json",
    )
    assert response.status_code == (201 if allowed else 403)
    assert ObjectGroup.objects.filter(label="New object").exists() == allowed


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("get", "/api/lab/projects/99999999/participations/remote"),
        ("get", "/api/lab/projects/99999999/participations/on-premises"),
        ("get", "/api/lab/runs/99999999/measuring-points"),
        ("patch", "/api/lab/measuring-points/99999999/image"),
        ("get", "/api/lab/run_objectgroups/99999999/images"),
        ("get", "/api/standard/runs/99999999"),
        ("post", "/api/standard/measuring-points/99999999/standard"),
        ("patch", "/api/notebook/run-notebook/99999999"),
    ],
)
def test_missing_project_resources_return_not_found(method, url):
    client = Client()
    client.force_login(LabAdminUserFactory())
    response = getattr(client, method)(url, {}, content_type="application/json")
    assert response.status_code == 404


@pytest.mark.parametrize("project_api_context", ["member", "lab_admin"], indirect=True)
@pytest.mark.parametrize("source", ["other_project", "same_project", "orphan"])
def test_run_object_group_create_scopes_object_group(project_api_context, source):
    context = project_api_context
    object_group = factories.ObjectGroupFactory()
    if source == "other_project":
        object_group.runs.add(factories.RunFactory())
    elif source == "same_project":
        object_group.runs.add(factories.RunFactory(project=context.project))
    response = context.client.post(
        f"/api/lab/runs/{context.run.id}/objectgroups",
        {"objectgroup": object_group.id},
        content_type="application/json",
    )
    allowed = source != "other_project" or context.role == "lab_admin"
    assert response.status_code == (201 if allowed else 400)
    assert context.run.run_object_groups.filter(id=object_group.id).exists() == (
        allowed
    )


@pytest.mark.parametrize("project_api_context", ["member"], indirect=True)
@pytest.mark.parametrize("same_run", [True, False])
def test_measuring_point_image_scoped_to_point_run(project_api_context, same_run):
    context = project_api_context
    point = MeasuringPoint.objects.create(run=context.run, name="Point")
    image_run = (
        context.run if same_run else factories.RunFactory(project=context.project)
    )
    group = RunObjectGroup.objects.create(
        run=image_run, objectgroup=factories.ObjectGroupFactory()
    )
    image = RunObjetGroupImage.objects.create(
        run_object_group=group, path="images/test.jpg"
    )
    response = context.client.post(
        f"/api/lab/measuring-points/{point.id}/image",
        {"run_object_group_image": image.id, "point_location": {"x": 2}},
        content_type="application/json",
    )
    assert response.status_code == (201 if same_run else 400)
    assert MeasuringPointImage.objects.filter(measuring_point=point).exists() == (
        same_run
    )


@pytest.mark.parametrize("project_api_context", ["member"], indirect=True)
@pytest.mark.parametrize("in_run", [True, False])
def test_measuring_point_object_group_scoped_to_run(project_api_context, in_run):
    context = project_api_context
    object_group = factories.ObjectGroupFactory()
    object_group.runs.add(
        context.run if in_run else factories.RunFactory(project=context.project)
    )
    response = context.client.post(
        f"/api/lab/runs/{context.run.id}/measuring-points",
        {"name": "Point", "object_group": object_group.id},
        content_type="application/json",
    )
    assert response.status_code == (201 if in_run else 400)
    assert MeasuringPoint.objects.filter(
        run=context.run, object_group=object_group
    ).exists() == (in_run)


@pytest.mark.parametrize("project_api_context", ["member"], indirect=True)
def test_measuring_point_keeps_detached_object_group(project_api_context):
    context = project_api_context
    object_group = factories.ObjectGroupFactory()
    point = MeasuringPoint.objects.create(
        run=context.run, name="Point", object_group=object_group
    )
    response = context.client.put(
        f"/api/lab/runs/{context.run.id}/measuring-points/{point.id}",
        {"name": "Renamed", "object_group": object_group.id},
        content_type="application/json",
    )
    assert response.status_code == 200
