import os
import time

import requests
import sentry_sdk
from django.apps import apps
from django.core.management.base import BaseCommand

from euphro_auth.jwt.signing import tools_api_backend_token

from ...models import Project

# The Tools API asks Euphrosyne for a token and the project lifecycle before
# reading the storage, retrying on failure: its answer can take more than 10s.
REQUEST_TIMEOUT_SECONDS = 30
# Projects that failed are checked once more after this pause, so that a
# short unavailability of the Tools API or of Euphrosyne is not reported.
RETRY_DELAY_SECONDS = 30


class Command(BaseCommand):
    help = "Check if data is available for projects with finished status."

    def handle(self, *args, **options):
        projects = Project.objects.only_finished().filter(is_data_available=False)

        # If cooling project data is enable, we just check HOT projects
        # because euphro-tools can call write methods during this check
        # whick is not permited for non HOT data
        if apps.is_installed("data_management"):
            # pylint: disable=import-outside-toplevel
            from data_management.models import (
                LifecycleState,
            )

            projects = projects.filter(project_data__lifecycle_state=LifecycleState.HOT)
        if not projects:
            return

        failures = self._check_projects(list(projects))
        if failures:
            time.sleep(RETRY_DELAY_SECONDS)
            failures = self._check_projects(list(failures))
        if failures:
            # One event per run, whatever the number of projects that failed.
            with sentry_sdk.new_scope() as scope:
                scope.set_extra(
                    "failures",
                    {project.slug: reason for project, reason in failures.items()},
                )
                sentry_sdk.capture_message(
                    "Failed to check project data availability",
                    level="error",
                )

        self.stdout.write(
            self.style.SUCCESS(
                "[data availability] Checked %s projects" % len(projects)
            )
        )

    def _check_projects(self, projects: list[Project]) -> dict[Project, str]:
        """Check each project and return the reason of each failure."""
        failures = {}
        for project in projects:
            reason = self._check_project(project)
            if reason:
                self.stderr.write(
                    "[data availability] Failed to check project %s.\n\tReason : %s"
                    % (project.slug, reason),
                    self.style.WARNING,
                )
                failures[project] = reason
        return failures

    def _check_project(self, project: Project) -> str | None:
        """Check a project and return the reason of the failure, if any."""
        self.stdout.write(
            "[data availability] Checking project %s" % project.slug,
        )
        try:
            response = requests.get(
                os.environ["EUPHROSYNE_TOOLS_API_URL"]
                + f"/data/available/{project.slug}",
                timeout=REQUEST_TIMEOUT_SECONDS,
                headers={"Authorization": f"Bearer {tools_api_backend_token()}"},
            )
        except requests.RequestException as error:
            return repr(error)
        if not response.ok:
            return "[%s] %s" % (response.status_code, response.text)
        try:
            available = response.json()["available"]
        except (ValueError, KeyError):
            return "Invalid response: %s" % response.text
        if available:
            project.is_data_available = True
            project.save()
        return None
