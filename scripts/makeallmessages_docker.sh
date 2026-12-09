#!/usr/bin/env bash
# Run makeallmessages.sh with the gettext version used in CI (0.21, as on the
# ubuntu-22.04 runner). Newer local gettext versions add flags such as
# "#, python-brace-format" that CI does not generate, which makes the CI
# translation check fail.
#
# Only dummy settings are passed to the container: makemessages does not need
# real credentials. Requires Docker.
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON_VERSION="$(sed -n 's/^ *PYTHON_VERSION: *//p' "$PROJECT_DIR/.github/workflows/test.yaml")"
REQUIREMENTS_HASH="$(cat "$PROJECT_DIR/requirements.txt" "$PROJECT_DIR/requirements-dev.txt" | shasum | cut -c1-12)"
IMAGE="euphrosyne-makemessages:py${PYTHON_VERSION}-${REQUIREMENTS_HASH}"

if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
  # Debian bookworm ships gettext 0.21, the same version as ubuntu-22.04.
  docker build -t "$IMAGE" -f - "$PROJECT_DIR" <<DOCKERFILE
FROM python:${PYTHON_VERSION}-slim-bookworm
RUN apt-get update \
    && apt-get install -y --no-install-recommends gettext openssl libpq-dev build-essential \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt requirements-dev.txt /tmp/
RUN pip install --no-cache-dir -r /tmp/requirements-dev.txt
DOCKERFILE
fi

docker run --rm \
  --user "$(id -u):$(id -g)" \
  -v "$PROJECT_DIR:/app" -w /app \
  -e HOME=/tmp \
  -e DJANGO_SETTINGS_MODULE=euphrosyne.settings \
  -e DJANGO_SECRET_KEY=makemessages \
  -e CORS_ALLOWED_ORIGINS=http://localhost \
  -e SITE_URL=http://localhost:8000 \
  -e EUPHROSYNE_TOOLS_API_URL=http://localhost:8001 \
  -e EMAIL_HOST=localhost -e EMAIL_PORT=1025 \
  -e EMAIL_HOST_USER= -e EMAIL_HOST_PASSWORD= \
  -e DEFAULT_FROM_EMAIL=h@ll.o \
  -e EROS_HTTP_TOKEN=token \
  -e RADIATION_PROTECTION_TALLY_SECRET_KEY=secret \
  -e RADIATION_PROTECTION_RISK_ADVISOR_EMAIL=test@test.com \
  -e "RADIATION_PROTECTION_RISK_ADVISOR_FULLNAME=Risk Advisor" \
  -e GOODFLAG_API_BASE=https://example.com/ -e GOODFLAG_API_TOKEN=token \
  -e GOODFLAG_USER_ID=user_id -e GOODFLAG_SIGNATURE_CONSENT_PAGE_ID=page_id \
  -e GOODFLAG_SIGNATURE_PROFILE_ID=profile_id -e GOODFLAG_TEMPLATE_ID=template_id \
  "$IMAGE" \
  bash -c 'IDP_OIDC_PRIVATE_KEY="$(openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 2>/dev/null)" \
    && export IDP_OIDC_PRIVATE_KEY && xgettext --version | head -1 && scripts/makeallmessages.sh'
