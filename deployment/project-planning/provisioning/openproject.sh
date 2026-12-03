#!/usr/bin/env bash
set -euo pipefail

postgres_password=$(< /run/secrets/postgres_password)
SECRET_KEY_BASE=$(< /run/secrets/rails_secret)
health_password=$(< /run/secrets/health_password)

if [[ ! $postgres_password =~ ^[0-9a-f]{64}$ || ! $SECRET_KEY_BASE =~ ^[0-9a-f]{128}$ ||
  ! $health_password =~ ^[0-9a-f]{64}$ ]]; then
  printf '%s\n' 'Invalid OpenProject secret files.' >&2
  exit 1
fi

export DATABASE_URL="postgresql://openproject:${postgres_password}@192.0.2.6:5432/openproject"
export SECRET_KEY_BASE
export OPENPROJECT_HEALTH__CHECKS__AUTHENTICATION__PASSWORD="$health_password"

if [[ ${1:-} == /bin/bash && ${2:-} == /opt/durable-memory/bootstrap.sh ]]; then
  bootstrap_password=$(< /run/secrets/bootstrap_password)

  if [[ ! $bootstrap_password =~ ^[0-9a-f]{64}$ ]]; then
    printf '%s\n' 'Invalid OpenProject bootstrap password file.' >&2
    exit 1
  fi

  export OPENPROJECT_SEED__ADMIN__USER__PASSWORD="$bootstrap_password"
fi

exec ./docker/prod/entrypoint-slim.sh "$@"
