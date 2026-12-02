#!/usr/bin/env bash
set -euo pipefail
project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ ! -x "$project_dir/.venv/bin/rednote-creator" ]]; then
  printf '请先运行 ./scripts/install.sh\n' >&2
  exit 1
fi
exec "$project_dir/.venv/bin/rednote-creator" serve "$@"
