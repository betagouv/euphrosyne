from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from ...api_views.serializers import RunObjectGroupImageSerializer
from ...objects.models import ObjectGroup, RunObjetGroupImage
from .. import models


class _MeasuringPointRunImageField(serializers.PrimaryKeyRelatedField):
    """Images of the object groups attached to the measuring point's run."""

    def get_queryset(self):
        return RunObjetGroupImage.objects.filter(
            run_object_group__run__measuring_points__id=self.context["view"].kwargs[
                "measuring_point_id"
            ]
        )


class MeasuringPointImageSerializer(serializers.ModelSerializer):
    run_object_group_image = _MeasuringPointRunImageField()

    class Meta:
        model = models.MeasuringPointImage
        fields = ("id", "point_location", "run_object_group_image")

        read_only_fields = ("id",)


class MeasuringPointImageReadonlySerializer(serializers.ModelSerializer):
    run_object_group_image = RunObjectGroupImageSerializer()

    class Meta:
        model = models.MeasuringPointImage
        fields = ("id", "point_location", "run_object_group_image")

        read_only_fields = ("id", "point_location", "run_object_group_image")


class MeasuringPointsSerializer(serializers.ModelSerializer):
    image = MeasuringPointImageReadonlySerializer(read_only=True)

    def validate_object_group(self, value: ObjectGroup | None) -> ObjectGroup | None:
        """Only accept object groups attached to the measuring point's run.
        The current value is kept even if it was detached from the run since."""
        if value is None or (self.instance and self.instance.object_group == value):
            return value
        if not value.runs.filter(id=self.context["view"].kwargs["run_id"]).exists():
            raise serializers.ValidationError(
                _("This object group is not part of the run.")
            )
        return value

    class Meta:
        model = models.MeasuringPoint
        fields = ("id", "name", "run", "object_group", "comments", "image")
        read_only_fields = ("run", "image")
