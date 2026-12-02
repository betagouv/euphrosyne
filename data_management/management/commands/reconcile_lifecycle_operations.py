from django.core.management.base import BaseCommand

from data_management.reconciliation import fail_stale_lifecycle_operations


class Command(BaseCommand):
    help = "Fail lifecycle operations that never received a completion callback."

    def handle(self, *args, **options) -> None:
        count = fail_stale_lifecycle_operations()
        self.stdout.write(f"Failed {count} stale lifecycle operation(s).")
