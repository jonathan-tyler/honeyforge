#!/usr/bin/env bash

project=${DURABLE_MEMORY_PROJECT:-memory}
port=${DURABLE_MEMORY_PORT:-18080}
secrets=${DURABLE_MEMORY_SECRETS:-$HOME/.config/honeyforge/openproject}
overlay=()

die() {
  printf '%s\n' "$*" >&2
  exit 1
}

engine() {
  env -u CONTAINER_HOST -u CONTAINER_CONNECTION podman --remote=false "$@"
}

compose() {
  # The provider appends --podman-args after the engine subcommand, not before it.
  env -u CONTAINER_HOST -u CONTAINER_CONNECTION -u COMPOSE_PROFILES \
    podman-compose --podman-path "$project_dir/podman-local" \
    --env-file /dev/null --file "$project_dir/openproject.compose.yaml" --project-name "$project" \
    "${overlay[@]}" --profile runtime --profile bootstrap "$@"
}

validate_host() {
  local tool info

  [[ $EUID != 0 && $(uname -sm) == 'Linux x86_64' ]] ||
    die 'Use the ordinary user account on a linux/amd64 Podman host.'
  [[ $project =~ ^[a-z][a-z0-9]{0,29}$ && $port =~ ^[1-9][0-9]{3,4}$ && $port -ge 1024 && $port -le 65535 ]] ||
    die 'Invalid project name or unprivileged loopback port.'
  [[ $secrets == /* && ${XDG_RUNTIME_DIR:-} == /* && -O $XDG_RUNTIME_DIR ]] ||
    die 'Use an absolute secret path and a user-owned XDG_RUNTIME_DIR.'

  for tool in podman podman-compose nsenter nft ip timeout flock curl; do
    command -v "$tool" >/dev/null || die "Missing local prerequisite: $tool"
  done

  info=$(engine info --format '{{.Host.Security.Rootless}} {{.Host.NetworkBackend}}') || return
  [[ $info == 'true netavark' ]] || die 'Expected local rootless Podman with Netavark.'
  compose version --short >/dev/null || die 'Could not query the local podman-compose version.'
  export DURABLE_MEMORY_PROJECT="$project" DURABLE_MEMORY_PORT="$port" DURABLE_MEMORY_SECRETS="$secrets"
}

service_id() {
  local service=$1 container

  container=$(engine ps --no-trunc --quiet \
    --filter "label=com.docker.compose.project=$project" \
    --filter "label=com.docker.compose.service=$service") || return
  [[ $container =~ ^[0-9a-f]{64}$ ]] || die "Expected one running container for $project/$service."
  printf '%s\n' "$container"
}

service_namespace() {
  local container=$1 namespace

  namespace=$(engine inspect --type container --format '{{.NetworkSettings.SandboxKey}}' "$container") || return
  [[ $namespace == /* && -e $namespace && ! $namespace -ef /proc/self/ns/net ]] ||
    die 'Expected the owned container network namespace, not the host network namespace.'
  printf '%s\n' "$namespace"
}

in_namespace() {
  local namespace=$1
  shift
  engine unshare nsenter --net="$namespace" -- "$@"
}

assert_no_containers() {
  local ids

  ids=$(engine ps --all --quiet --filter "label=com.docker.compose.project=$project") || return
  [[ -z $ids ]] || die "Project $project already has containers; inspect or take it down first."
}

assert_no_runtime_network() {
  local networks

  networks=$(engine network ls --format '{{.Name}}') || return
  ! grep -Fxq -- "${project}_private" <<<"$networks" || die "Project $project already has a private network."
}

verify_isolated_routes() {
  local namespace=$1 ipv4 ipv6

  ipv4=$(in_namespace "$namespace" ip -4 route show default) || return
  ipv6=$(in_namespace "$namespace" ip -6 route show default) || return
  [[ -z $ipv4 && -z $ipv6 ]] || die 'The private network unexpectedly has a default route.'
}

check_secret_files() {
  local name

  [[ -d $secrets && ! -L $secrets && $(stat -c '%u:%a' -- "$secrets") == "$EUID:700" ]] ||
    die 'The secret directory must be nonsymlinked, owned by the runtime user, and mode 0700.'

  for name in "$@"; do
    [[ -f $secrets/$name && ! -L $secrets/$name && $(stat -c '%u:%a' -- "$secrets/$name") == "$EUID:444" ]] ||
      die "Expected a user-owned regular secret file (0444): $name"
  done
}

verify_storage() {
  local suffix owner

  for suffix in postgres assets; do
    owner=$(engine volume inspect --format '{{index .Labels "org.honeyforge.durable-memory"}}' "$project-$suffix") || return
    [[ $owner == "$project" ]] || die "Volume is not owned by project $project: $project-$suffix"
  done
}

initialize_storage() {
  local suffix existing

  existing=$(engine volume ls --format '{{.Name}}') || return

  for suffix in postgres assets; do
    if grep -Fxq -- "$project-$suffix" <<<"$existing"; then
      die "Refusing to seed an existing volume: $project-$suffix"
    fi
  done

  engine volume create --label "org.honeyforge.durable-memory=$project" "$project-postgres" || return
  engine volume create --label "org.honeyforge.durable-memory=$project" "$project-assets"
}

start_boundary() {
  local app_id db_id

  compose up -d --no-build application-network database-network || return
  app_id=$(service_id application-network) || return
  db_id=$(service_id database-network) || return
  app_ns=$(service_namespace "$app_id") || return
  db_ns=$(service_namespace "$db_id") || return
  [[ ! $app_ns -ef $db_ns ]] || die 'Expected independent application and database namespaces.'
  verify_isolated_routes "$app_ns" || return
  verify_isolated_routes "$db_ns" || return
  in_namespace "$app_ns" nft -f - <"$project_dir/isolation/app.nft" || return
  in_namespace "$db_ns" nft -f - <"$project_dir/isolation/database.nft" || return
  in_namespace "$app_ns" nft list table inet durable_memory >/dev/null || return
  in_namespace "$db_ns" nft list table inet durable_memory >/dev/null
}

start_database() {
  local attempt

  compose up -d --no-build --no-deps --no-recreate database || return

  for ((attempt = 0; attempt < 60; attempt++)); do
    # The image's temporary initialization server listens only on a Unix socket.
    if timeout 2 env -u CONTAINER_HOST -u CONTAINER_CONNECTION podman --remote=false unshare \
      nsenter --net="$app_ns" -- bash -c 'exec 3<>/dev/tcp/192.0.2.6/5432' 2>/dev/null; then
      printf 'PostgreSQL accepts TCP from the application namespace.\n'
      return 0
    fi

    sleep 1
  done

  die 'PostgreSQL did not accept the private TCP connection.'
}

start_openproject() {
  if [[ $1 == init ]]; then
    compose run --rm --no-deps seed || return
  fi

  compose up -d --no-build --no-deps --no-recreate web worker
}

wait_for_ui() {
  local attempt url="http://127.0.0.1:$port/login"

  for ((attempt = 0; attempt < 90; attempt++)); do
    if curl --silent --noproxy '*' --max-time 2 --fail "$url" >/dev/null; then
      printf 'OpenProject login is ready at %s.\n' "$url"
      return 0
    fi

    sleep 1
  done

  die 'OpenProject login did not respond through the host loopback port.'
}
