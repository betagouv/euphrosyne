import re
import subprocess

from django.conf import settings

# Since Django 6.1, the admin forms.css styles .flex-container as a column,
# which overrides our own row utility on admin pages. Use .flex-row instead.
ADMIN_FLEX_CONTAINER = re.compile(r"\bflex-container\b")


def test_templates_and_components_do_not_use_admin_flex_container():
    tracked_files = subprocess.run(
        ["git", "ls-files", "*.html", "*.tsx", "*.ts", "*.js", "*.py", "*.css"],
        cwd=settings.BASE_DIR,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    this_file = "euphrosyne/tests/test_css_class_names.py"

    offenders = [
        path
        for path in tracked_files
        if path != this_file
        and "/tests/" not in path
        and ADMIN_FLEX_CONTAINER.search(
            # Comments may explain the clash: only class usages count.
            re.sub(
                r"\{% comment %\}.*?\{% endcomment %\}",
                "",
                (settings.BASE_DIR / path).read_text(encoding="utf-8"),
                flags=re.S,
            )
        )
    ]

    assert not offenders
