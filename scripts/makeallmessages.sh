#!/usr/bin/env bash
# Regenerate the translation catalogs. CI runs this script and fails if the
# result differs from the committed .po files, so use it (or
# makeallmessages_docker.sh, which pins CI's gettext version) to update them.
set -e

SCRIPTS_DIR="$(dirname "$0")"
PROJECT_DIR="$(dirname "$SCRIPTS_DIR")"
IGNORES=(--ignore 'node_modules/*' --ignore 'venv/*' --ignore '.venv/*')

python "$PROJECT_DIR"/manage.py makemessages --all --verbosity 0 --no-location --no-obsolete "${IGNORES[@]}"
python "$PROJECT_DIR"/manage.py makemessages --all --verbosity 0 --no-location --no-obsolete -d djangojs "${IGNORES[@]}" --ignore 'euphrosyne/assets/dist/*' -e js,tsx,ts,jsx
