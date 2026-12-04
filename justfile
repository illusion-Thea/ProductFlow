set dotenv-load := false

runtime-start state_root environment:
    python scripts/environment.py --state-root {{quote(state_root)}} start {{quote(environment)}}

runtime-stop state_root environment:
    python scripts/environment.py --state-root {{quote(state_root)}} stop {{quote(environment)}}

runtime-status state_root environment:
    python scripts/environment.py --state-root {{quote(state_root)}} status {{quote(environment)}}

backend-install:
    uv sync --directory backend --extra dev

backend-run:
    bash scripts/with_dev_env.sh

backend-run-prod:
    bash scripts/with_dev_env.sh

backend-worker:
    bash scripts/with_dev_env.sh

backend-migrate state_root environment:
    python scripts/environment.py --state-root {{quote(state_root)}} migrate {{quote(environment)}}

backend-migrate-prod:
    bash scripts/with_dev_env.sh

backend-worker-prod:
    bash scripts/with_dev_env.sh

backend-test:
    uv run --directory backend pytest

web-install:
    pnpm --dir web install

web-dev:
    bash scripts/with_dev_env.sh

web-preview-prod:
    bash scripts/with_dev_env.sh

web-build:
    pnpm --dir web build
release:
    bash scripts/release.sh

release-dry-run:
    DRY_RUN=1 bash scripts/release.sh
