#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$repo_root"

# Keep local backend verification aligned with the Backend job in governance-ci.yml.
export APP_ENV="${APP_ENV:-test}"
export TEXT_PROVIDER_KIND="${TEXT_PROVIDER_KIND:-mock}"
export IMAGE_PROVIDER_KIND="${IMAGE_PROVIDER_KIND:-mock}"
export PYTHONUTF8="${PYTHONUTF8:-1}"
export ADMIN_ACCESS_KEY="${ADMIN_ACCESS_KEY:-ci-unit-tests-only}"
export SETTINGS_ACCESS_TOKEN="${SETTINGS_ACCESS_TOKEN:-ci-unit-tests-settings-only}"
export SESSION_SECRET="${SESSION_SECRET:-ci-unit-tests-session-secret-not-deployed}"
export REDIS_URL="${REDIS_URL:-redis://127.0.0.1:1/0}"

test_root="${PRODUCTFLOW_TEST_ROOT:-$(mktemp -d "${TMPDIR:-/tmp}/productflow-backend-test.XXXXXX")}"
mkdir -p "$test_root"
export DATABASE_URL="${DATABASE_URL:-sqlite:///$test_root/productflow-ci.db}"
export STORAGE_ROOT="${STORAGE_ROOT:-$test_root/productflow-storage}"
export LOG_DIR="${LOG_DIR:-$test_root/productflow-logs}"
export SESSION_COOKIE_SECURE="${SESSION_COOKIE_SECURE:-false}"
export PROTOTYPE_EXECUTION_ENABLED="${PROTOTYPE_EXECUTION_ENABLED:-false}"
export PYTHONPATH="$repo_root/backend/src${PYTHONPATH:+:$PYTHONPATH}"

if command -v uv >/dev/null 2>&1; then
  uv_cmd=(uv)
elif command -v python >/dev/null 2>&1; then
  uv_cmd=(python -m uv)
else
  echo "uv or Python is required to run backend tests" >&2
  exit 1
fi

"${uv_cmd[@]}" sync --directory backend --python 3.12 --extra dev --frozen --no-install-project
"${uv_cmd[@]}" run --directory backend --no-sync ruff check .
"${uv_cmd[@]}" run --directory backend --no-sync ruff check \
  --config pyproject.toml ../scripts/governance.py ../scripts/git_governance ../tests/governance
"${uv_cmd[@]}" run --directory backend --no-sync pytest
