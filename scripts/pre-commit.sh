#!/bin/bash

# Script to format code, check linting, and run type checking.
# Uses its own isolated venv (.pre-commit-venv) — no need for a project .venv or
# activated environment. Creates/updates the venv on first run or when missing.

set -e

clear_cache() {
    find . -type d -name "ruff_cache" -exec rm -rf {} + 2>/dev/null || true
    find . -type d -name ".mypy_cache" -exec rm -rf {} + 2>/dev/null || true
    find . -type d -name ".ruff_cache" -exec rm -rf {} + 2>/dev/null || true
    find . -type d -name ".pytest_cache" -exec rm -rf {} + 2>/dev/null || true
    find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
    find . -type d -name "lambda-package" -exec rm -rf {} + 2>/dev/null || true
    find . -type d -name "localstack" -exec rm -rf {} + 2>/dev/null || true
}

# Ensure we're in the repo root directory
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$REPO_ROOT" || exit 1

# Isolated pre-commit venv (separate from any project .venv)
PRE_COMMIT_VENV="$REPO_ROOT/.venv"
VENV_BIN="$PRE_COMMIT_VENV/bin"

ensure_pre_commit_venv() {
    if [ -f "$VENV_BIN/ruff" ] && [ -f "$VENV_BIN/mypy" ] && [ -f "$VENV_BIN/pytest" ]; then
        return 0
    fi
    if ! command -v uv >/dev/null 2>&1; then
        echo "Install uv: https://docs.astral.sh/uv/getting-started/installation/"
        exit 1
    fi
    echo "Syncing dependencies with uv at $REPO_ROOT (includes dev group) ..."
    (cd "$REPO_ROOT" && uv sync --frozen --group dev)
    echo "Pre-commit venv ready."
}

ensure_pre_commit_venv

RUFF=".venv/bin/ruff"
MYPY=".venv/bin/mypy"
PYTEST=".venv/bin/pytest"
CI_BASE_DIR="$REPO_ROOT/../ci-base"

echo "Cleaning up cache directories..."
clear_cache
echo "Cache directories cleaned up"

echo "Formatting code with ruff..."

if [ ! -f "../ci-base/src/config/lint/ruff.toml" ]; then
    echo "Using default ruff config"
    "$RUFF" format
else
    echo "Using ci-base ruff config"
    "$RUFF" format --config ../ci-base/src/config/lint/ruff.toml
fi

echo ""
echo "Checking and fixing linting issues..."

if [ ! -f "../ci-base/src/config/lint/ruff.toml" ]; then
    echo "Using default ruff config"
    "$RUFF" check --fix
else
    echo "Using ci-base ruff config"
    "$RUFF" check --fix --config ../ci-base/src/config/lint/ruff.toml 
fi

echo ""
echo "Running type checking with mypy..."
if [ ! -f "../ci-base/src/config/lint/mypy.ini" ]; then
    echo "Using default mypy config"
    "$MYPY" ./app --ignore-missing-imports --disable-error-code=import-untyped
else
    echo "Using ci-base mypy config"
    "$MYPY" --config-file ../ci-base/src/config/lint/mypy.ini ./app
fi

if [ $? -ne 0 ]; then
    echo "Type checking failed [FAIL]"
    exit 1
else
    echo "Type checking passed [OK]"
fi

echo ""
echo "All checks passed!"

echo "Running tests..."

# Export all test.env vars so pytest and app see them (set -a = auto-export)
set -a
source "$REPO_ROOT/test.env"
export db_host="localhost"
set +a
echo "# 🌍 ENVIRONMENT: $environment"

docker-compose -f docker-compose.test.yml up --build -d
"$PYTEST" app/tests/ --cov=app --cov-report=term-missing
if [ $? -ne 0 ]; then
    echo "Tests failed [FAIL]"
    exit 1
else
    echo "Tests passed [OK]"
fi
docker-compose -f docker-compose.test.yml down


# Optional: bump version
if [ "$1" == "--bumpver" ]; then
    echo "Running bumpver..."
    source test.env
    # Options are --patch, --minor, --major
    if [ -n "$2" ]; then
        "$VENV_BIN/bumpver" update "$2"
    else
        "$VENV_BIN/bumpver" update --patch
    fi
    if [ $? -ne 0 ]; then
        echo "Bumpver failed [FAIL]"
        exit 1
    else
        echo "Bumpver passed [OK]"
        (cd "$REPO_ROOT" && uv lock)
        echo "Lock file updated"
    fi
fi

echo "Cleaning up cache directories..."
clear_cache
# Keep .pre-commit-venv so next run reuses it and skips slow uv/pip install
echo "Cache directories cleaned up"