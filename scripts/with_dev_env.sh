#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' 'Legacy dotenv startup is disabled. Use Run-ProductFlow.ps1 or scripts/environment.py with an explicit state root and environment ID.' >&2
exit 2
