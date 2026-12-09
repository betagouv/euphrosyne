# pylint: disable=abstract-method
from django.template.defaultfilters import filesizeformat
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

ATTACHMENTS_FIELD = "attachments"
MAX_ATTACHMENTS = 3
MAX_ATTACHMENT_SIZE = 5 * 1024 * 1024  # 5 MB
ALLOWED_ATTACHMENT_CONTENT_TYPES = {
    "image/gif",
    "image/jpeg",
    "image/png",
    "image/webp",
}


class FeedbackAttachmentSerializer(serializers.Serializer):
    content_type = serializers.CharField(max_length=255)
    data = serializers.FileField()  # Change to FileField
    filename = serializers.CharField(max_length=255)


class FeedbackFormSerializer(serializers.Serializer):
    email = serializers.EmailField()
    message = serializers.CharField(max_length=10_000)
    name = serializers.CharField(max_length=255)


def validate_attachments(files):
    """Check the uploaded files before any of them is read.

    Only images sent in the `attachments` field are accepted, within a maximum
    count and size. The size is the one Django measured while storing the upload.
    """
    if any(field != ATTACHMENTS_FIELD for field in files.keys()):
        raise serializers.ValidationError(
            _("Files are only accepted in the %(field)s field.")
            % {"field": ATTACHMENTS_FIELD}
        )
    attachments = files.getlist(ATTACHMENTS_FIELD)
    if len(attachments) > MAX_ATTACHMENTS:
        raise serializers.ValidationError(
            _("At most %(count)d files can be attached.") % {"count": MAX_ATTACHMENTS}
        )
    for attachment in attachments:
        if attachment.size > MAX_ATTACHMENT_SIZE:
            raise serializers.ValidationError(
                _("Attached files must not exceed %(size)s.")
                % {"size": filesizeformat(MAX_ATTACHMENT_SIZE)}
            )
        if attachment.content_type not in ALLOWED_ATTACHMENT_CONTENT_TYPES:
            raise serializers.ValidationError(_("Only images can be attached."))
    return attachments
