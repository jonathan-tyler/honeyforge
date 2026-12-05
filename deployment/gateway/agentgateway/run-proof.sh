#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 || $1 != --run-private-proof ]]; then
    printf 'Usage: %s --run-private-proof\n' "$0" >&2
    exit 2
fi

if (( EUID == 0 )) || [[ -n ${CONTAINER_HOST:-}${CONTAINER_CONNECTION:-} ]]; then
    printf 'Run with local rootless Podman and no remote connection overrides.\n' >&2
    exit 2
fi

directory=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
read -r uuid </proc/sys/kernel/random/uuid
project="agentgateway-proof-${uuid//-/}"
owner="io.honeyforge.agentgateway.proof=$project"
export AGENTGATEWAY_FIXTURE_PROJECT="$project"

compose=(podman-compose --podman-args=--remote=false --in-pod=false --no-cleanup
    --podman-run-args='--pull=never --image-volume=ignore --http-proxy=false --read-only-tmpfs=false'
    --env-file /dev/null --file "$directory/compose.yaml" --project-name "$project" --profile proof)

services=(gateway mcp-upstream model-upstream excluded-upstream)

owned_containers() {
    podman --remote=false ps --all --filter "label=$owner" --format '{{.ID}}' --no-trunc
}

owned_networks() {
    podman --remote=false network ls --filter "label=$owner" --format '{{.ID}}' --no-trunc
}

must_be_absent() {
    local kind=$1 id=$2 result

    if podman --remote=false "$kind" exists "$id"; then
        printf 'Unexpected %s still present: %s\n' "$kind" "$id" >&2
        return 1
    else
        result=$?
    fi

    [[ $result -eq 1 ]]
}

cleanup() {
    local result=$1 cleanup_failed=0 container_ids network_ids id remaining
    trap - EXIT

    container_ids=$(owned_containers) || { container_ids=; cleanup_failed=1; }
    network_ids=$(owned_networks) || { network_ids=; cleanup_failed=1; }

    while IFS= read -r id; do
        [[ -n $id ]] || continue
        podman --remote=false rm --force "$id" || cleanup_failed=1
        must_be_absent container "$id" || cleanup_failed=1
    done <<< "$container_ids"

    while IFS= read -r id; do
        [[ -n $id ]] || continue
        podman --remote=false network rm "$id" || cleanup_failed=1
        must_be_absent network "$id" || cleanup_failed=1
    done <<< "$network_ids"

    remaining=$(owned_containers) && [[ -z $remaining ]] || cleanup_failed=1
    remaining=$(owned_networks) && [[ -z $remaining ]] || cleanup_failed=1
    must_be_absent network "${project}_routes" || cleanup_failed=1
    must_be_absent network "${project}_excluded" || cleanup_failed=1

    if (( cleanup_failed )); then
        printf 'Teardown is not verified for owner %s\n' "$owner" >&2
        exit 1
    fi

    printf 'Teardown verified: owner=%s, no retained containers or networks\n' "$owner"
    exit "$result"
}

inspect_networks() {
    local network_ids
    local -a networks

    network_ids=$(owned_networks) || return "$?"
    mapfile -t networks <<< "$network_ids"

    if [[ ${#networks[@]} -ne 2 || ! ${networks[0]} =~ ^[a-f0-9]{64}$ ||
          ! ${networks[1]} =~ ^[a-f0-9]{64}$ || ${networks[0]} == "${networks[1]}" ]]; then
        printf 'Expected two distinct owned networks for %s\n' "$owner" >&2
        return 1
    fi

    podman --remote=false network inspect "${networks[@]}" |
        jq -esc --arg project "$project" --arg first "${networks[0]}" --arg second "${networks[1]}" \
            -f "$directory/private-networks.jq"
}

container_id() {
    local id

    id=$(podman --remote=false container inspect --format '{{.Id}}' "${project}_${1}_1") ||
        return "$?"

    if [[ ! $id =~ ^[a-f0-9]{64}$ ]]; then
        printf 'Cannot resolve exact container ID for %s\n' "$1" >&2
        return 1
    fi

    printf '%s\n' "$id"
}

guard_start() {
    local service=$1 id=$2 networks=$3 readback oci

    podman --remote=false container init "$id" || return "$?"

    readback=$(podman --remote=false container inspect "$id") || return "$?"

    if ! oci=$(jq -ers --arg id "$id" -f "$directory/oci-config-path.jq" <<< "$readback"); then
        printf 'Missing exact OCI configuration for %s (%s)\n' "$service" "$id" >&2
        return 1
    fi

    jq -es --arg project "$project" --arg service "$service" \
        --arg id "$id" --arg directory "$directory" --argjson networks "$networks" \
        --slurpfile spec "$oci" -f "$directory/bindings.jq" <<< "$readback"
}

if [[ $(podman-compose --dry-run --version) != 'podman-compose version 1.5.0' ]]; then
    printf 'The proof requires Podman Compose 1.5.0 for create-only preparation.\n' >&2
    exit 1
fi

for file in config.yaml standin.py probe.py; do
    if [[ ! -f $directory/$file || -L $directory/$file ]]; then
        printf 'Expected a regular fixture source: %s\n' "$directory/$file" >&2
        exit 1
    fi
done

existing_containers=$(owned_containers)
existing_networks=$(owned_networks)
[[ -z $existing_containers && -z $existing_networks ]]
must_be_absent network "${project}_routes"
must_be_absent network "${project}_excluded"

for service in "${services[@]}" probe; do
    must_be_absent container "${project}_${service}_1"
done

trap 'cleanup "$?"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

printf 'Project=%s; intended private listener=http://gateway:8080; no named volumes\n' "$project"
"${compose[@]}" up --no-start --no-build --no-recreate "${services[@]}" probe

networks=$(inspect_networks)
printf 'Private networks: %s\n' "$networks"
service_ids=()

for service in "${services[@]}"; do
    id=$(container_id "$service")
    guard_start "$service" "$id" "$networks"
    service_ids+=("$id")
done

podman --remote=false start "${service_ids[@]}"

probe_id=$(container_id probe)
networks=$(inspect_networks)
guard_start probe "$probe_id" "$networks"
podman --remote=false start --attach "$probe_id" </dev/null

probe_exit=$(podman --remote=false container inspect \
    --format '{{.State.Status}} {{.State.ExitCode}}' "$probe_id")

if [[ $probe_exit != 'exited 0' ]]; then
    printf 'Probe %s did not reach a successful exit: %s\n' "$probe_id" "$probe_exit" >&2
    exit 1
fi
