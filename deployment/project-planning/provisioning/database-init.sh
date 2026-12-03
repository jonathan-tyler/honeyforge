#!/usr/bin/env bash

initialize_openproject_database() {
  local password

  password=$(< /run/secrets/postgres_password) || return
  [[ $password =~ ^[0-9a-f]{64}$ ]] || return 1

  # Pass the credential through stdin to the local bootstrap server, not as an argument.
  {
    printf "\\\\set app_password '%s'\n" "$password"
    printf '%s\n' \
      "CREATE ROLE openproject LOGIN PASSWORD :'app_password';" \
      'ALTER DATABASE openproject OWNER TO openproject;' \
      'CREATE EXTENSION IF NOT EXISTS unaccent WITH SCHEMA pg_catalog;' \
      'CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA pg_catalog;' \
      'CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA pg_catalog;'
  } | psql --no-psqlrc --set ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB"
}

initialize_openproject_database
