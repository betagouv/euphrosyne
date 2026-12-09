from django.core.management.base import BaseCommand

from data_management.scheduler import run_source_data_deletion_scheduler


class Command(BaseCommand):
    help = (
        "Request source data deletion for the latest succeeded lifecycle "
        "operation of each project."
    )

    def handle(self, *args, **options) -> None:
        triggered_count = run_source_data_deletion_scheduler()
        self.stdout.write(
            self.style.SUCCESS(
                "Source data deletion scheduler completed. Triggered %s "
                "operation(s)." % triggered_count
            )
        )
