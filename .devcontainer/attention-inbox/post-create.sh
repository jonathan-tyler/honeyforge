#!/usr/bin/env bash
set -euo pipefail

project="$(dirname -- "${BASH_SOURCE[0]}")/../.."

cd -- "$project"

# Set up locked dependencies without building or installing the application.
uv sync --locked --no-install-project
.venv/bin/pyright --version
