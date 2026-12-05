#!/bin/bash
set -euo pipefail
project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$project_root"
exec .venv/bin/python -m host --bind "${FOCUS_BIND:-127.0.0.1}" --port "${FOCUS_PORT:-8333}" "$@"
