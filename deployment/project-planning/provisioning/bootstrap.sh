#!/usr/bin/env bash
set -euo pipefail

./docker/prod/migrate
exec bundle exec rails runner /opt/durable-memory/bootstrap.rb
