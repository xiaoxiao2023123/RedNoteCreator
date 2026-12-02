#!/usr/bin/env bash
set -euo pipefail
project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$project_dir"
python3 -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11+ required"'
node -e 'const [major,minor]=process.versions.node.split(".").map(Number); if(major<22||(major===22&&minor<18))throw new Error("Node.js 22.18+ required")'
python3 -m venv .venv
.venv/bin/python -m pip install -e .
npm --prefix extension ci
npm --prefix extension run build
printf '\n安装完成。运行 ./scripts/start.sh，并在 Chrome 加载：\n%s/extension\n' "$project_dir"
