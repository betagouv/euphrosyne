from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.module_loading import import_string
from django.utils.translation import gettext_lazy as _

from lab.validators import valid_filename
from shared.models import TimestampedModel

# Dynamically import the configured method model based on settings
MethodModelClass = import_string(settings.METHOD_MODEL_CLASS)
RunMetadataModelClass = import_string(settings.RUN_METADATA_MODEL_CLASS)


class RunManager(models.Manager):
    def only_finished(self):
        return super().get_queryset().filter(end_date__lt=timezone.now())

    def only_not_embargoed(self):
        return super().get_queryset().filter(embargo_date__lte=timezone.now())

    def only_public_data(self):
        """Runs whose data can be shared outside the project.

        Same rule as the catalog: the project is public (not confidential, leader
        has accepted the terms of use) and the run embargo has ended.
        """
        # pylint: disable=import-outside-toplevel
        from lab.projects.models import Project

        return self.only_not_embargoed().filter(
            project__in=Project.objects.only_public()
        )


class Run(TimestampedModel, MethodModelClass, RunMetadataModelClass):  # type: ignore
    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["label", "project"], name="label_project_unique"
            )
        ]

    class Status(models.IntegerChoices):
        CREATED = 1, _("Created")
        ASK_FOR_EXECUTION = 11, _("Ask for execution")
        ONGOING = 21, _("Ongoing")
        FINISHED = 31, _("Finished")

    objects = RunManager()

    project = models.ForeignKey(
        "lab.Project",
        null=False,
        on_delete=models.PROTECT,
        related_name="runs",
        verbose_name=_("Project"),
    )
    label = models.CharField(
        _("Run label"), max_length=255, validators=[valid_filename]
    )

    status = models.IntegerField(
        _("Run status"),
        choices=Status.choices,
        default=Status.CREATED,
    )

    start_date = models.DateTimeField(_("Start date"), null=True, blank=True)
    end_date = models.DateTimeField(_("End date"), null=True, blank=True)
    embargo_date = models.DateField(_("Embargo date"), null=True, blank=True)

    run_object_groups = models.ManyToManyField(
        "lab.ObjectGroup",
        verbose_name=_("Object groups"),
        related_name="runs",
        through="lab.RunObjectGroup",
    )

    def __str__(self):
        return self.label

    def next_status(self) -> Status:
        if self.status is None:
            return list(Run.Status)[0]
        idx = Run.Status.values.index(self.status)
        try:
            next_status = list(Run.Status)[idx + 1]
        except IndexError as exception:
            raise AttributeError("Run has no next status") from exception
        return next_status

    @property
    def is_data_embargoed(self):
        return self.embargo_date is None or self.embargo_date > timezone.now().date()
