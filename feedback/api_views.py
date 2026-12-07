from functools import wraps

from django.conf import settings
from django.core.mail import EmailMessage
from django.http import JsonResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.decorators import (
    api_view,
    parser_classes,
    permission_classes,
    throttle_classes,
)
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .serializers import (
    MAX_ATTACHMENT_SIZE,
    MAX_ATTACHMENTS,
    FeedbackFormSerializer,
    validate_attachments,
)
from .throttles import FeedbackRateThrottle

# Attachments plus the text fields and the multipart framing.
MAX_REQUEST_SIZE = MAX_ATTACHMENTS * MAX_ATTACHMENT_SIZE + 1024 * 1024


def reject_large_requests(view):
    """Refuse a request whose declared body exceeds MAX_REQUEST_SIZE.

    Checked before authentication and parsing, so the body is not read.
    """

    @wraps(view)
    def wrapped_view(request, *args, **kwargs):
        try:
            content_length = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            content_length = 0
        if content_length > MAX_REQUEST_SIZE:
            return JsonResponse(
                {"detail": "Request body too large."},
                status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            )
        return view(request, *args, **kwargs)

    return wrapped_view


@reject_large_requests
@extend_schema(
    request={
        "multipart/form-data": inline_serializer(
            "FeedbackFormRequest",
            fields={
                **FeedbackFormSerializer().get_fields(),
                "attachments": serializers.ListField(
                    child=serializers.FileField(),
                    required=False,
                    help_text="Files attached to the feedback email.",
                ),
            },
        )
    },
    responses=OpenApiTypes.OBJECT,
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
@throttle_classes([FeedbackRateThrottle])
@parser_classes([MultiPartParser])
def feedback_view(request):
    serializer = FeedbackFormSerializer(data=request.data)
    if serializer.is_valid():
        try:
            attachments = validate_attachments(request.FILES)
        except serializers.ValidationError as error:
            return Response(
                {"attachments": error.detail}, status=status.HTTP_400_BAD_REQUEST
            )
        data = serializer.validated_data
        email = data["email"]
        message = data["message"]
        name = data["name"]

        # Prepare email
        email_message = EmailMessage(
            subject=f"Feedback from {name}",
            body=f"{message}\n\n--\nSent by account: {request.user.email}",
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=settings.FEEDBACK_EMAILS,
            reply_to=[email],
        )

        # Attach files
        for file in attachments:
            email_message.attach(
                file.name,
                file.file.read(),  # Read the file content
                file.content_type,
            )

        # Send email
        email_message.send()

        return Response({"detail": "feedback sent"}, status=status.HTTP_200_OK)
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
