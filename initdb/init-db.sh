#!/bin/bash
set -e

POSTGRES_HOST="${POSTGRES_HOST:-database}"
POSTGRES_PORT="${POSTGRES_PORT:-5432}"
POSTGRES_USER="${POSTGRES_USER:-afrodevhubuser}"
POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-afrodevhubpassword}"
COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME:-url_shortener}"
COMPOSE_FILE="${COMPOSE_FILE:-/docker-compose.yml}"

postgres_ready() {
  PGPASSWORD="${POSTGRES_PASSWORD}" psql \
    -h "${POSTGRES_HOST}" \
    -U "${POSTGRES_USER}" \
    -p "${POSTGRES_PORT}" \
    -d "postgres" \
    -c '\q' 2>/dev/null
}

wait_for_postgres() {
  local max_retries="$1"
  local retry_count=0

  until postgres_ready; do
    retry_count=$((retry_count + 1))
    if [ "$retry_count" -ge "$max_retries" ]; then
      return 1
    fi
    echo "PostgreSQL unavailable - sleeping (attempt ${retry_count}/${max_retries})"
    sleep 2
  done
  return 0
}

echo "Checking PostgreSQL at ${POSTGRES_HOST}:${POSTGRES_PORT}..."

if ! wait_for_postgres 5; then
  echo "PostgreSQL not running. Starting database via docker compose (profile: local-db)..."
  /usr/local/bin/docker-compose \
    -f "${COMPOSE_FILE}" \
    --profile local-db \
    --project-name "${COMPOSE_PROJECT_NAME}" \
    up -d database

  echo "Waiting for database container to become ready..."
  if ! wait_for_postgres 30; then
    echo "ERROR: PostgreSQL still unavailable at ${POSTGRES_HOST}:${POSTGRES_PORT} after starting database."
    exit 1
  fi
fi

echo "PostgreSQL is ready!"
echo "Ensuring all FAAS databases exist..."

PGPASSWORD="${POSTGRES_PASSWORD}" psql \
  -h "${POSTGRES_HOST}" \
  -U "${POSTGRES_USER}" \
  -p "${POSTGRES_PORT}" \
  -d "postgres" \
  -f /docker-entrypoint-initdb.d/create_databases.sql

echo "Database initialization complete."
