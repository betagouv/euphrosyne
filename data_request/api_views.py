from rest_framework import generics, serializers
from rest_framework.permissions import IsAuthenticated

from data_request.emails import send_data_request_created_email
from euphro_auth.jwt.authentication import EuphrosyneBackendAuthentication
from lab.runs.models import Run

from .models import DataAccessEvent, DataRequest
from .permissions import DataRequestOriginPermission
from .throttles import DataRequestRateThrottle, DataRequestRecipientRateThrottle


class PublicDataRunField(serializers.PrimaryKeyRelatedField):
    """Run whose data can be requested, evaluated at each request."""

    def get_queryset(self):
        return Run.objects.only_public_data()


class DataRequestSerializer(serializers.ModelSerializer):
    runs = PublicDataRunField(many=True, allow_empty=False)

    class Meta:
        model = DataRequest
        fields = [
            "user_email",
            "user_first_name",
            "user_last_name",
            "user_institution",
            "description",
            "runs",
        ]


class DataRequestCreateAPIView(generics.CreateAPIView):
    queryset = DataRequest.objects.all()
    serializer_class = DataRequestSerializer
    permission_classes = [DataRequestOriginPermission]
    throttle_classes = [DataRequestRateThrottle, DataRequestRecipientRateThrottle]
    throttle_scope = "data_request"

    def perform_create(self, serializer: DataRequestSerializer):
        super().perform_create(serializer)
        send_data_request_created_email(serializer.instance.user_email)


class DataAccessEventSerializer(serializers.ModelSerializer):
    data_request = serializers.PrimaryKeyRelatedField(
        queryset=DataRequest.objects.all(),
        allow_empty=False,
    )

    class Meta:
        model = DataAccessEvent
        fields = ["data_request", "path"]


class DataAccessEventCreateAPIView(generics.CreateAPIView):
    queryset = DataAccessEvent.objects.all()
    serializer_class = DataAccessEventSerializer
    authentication_classes = [EuphrosyneBackendAuthentication]
    permission_classes = [IsAuthenticated]
