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
    --podman-run-args='--http-proxy=false --read-only-tmpfs=false' --env-file /dev/null
    --file "$directory/compose.yaml" --project-name "$project")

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

record_bindings() {
    local container_ids network_ids
    local -a containers networks

    container_ids=$(owned_containers) || return "$?"
    network_ids=$(owned_networks) || return "$?"
    mapfile -t containers <<< "$container_ids"
    mapfile -t networks <<< "$network_ids"

    if [[ ${#containers[@]} -ne $1 || ${#networks[@]} -ne 2 ]]; then
        printf 'Unexpected owned resource count for %s\n' "$owner" >&2
        return 1
    fi

    podman --remote=false container inspect "${containers[@]}" |
        jq -e --arg kind containers --arg project "$project" \
            --argjson count "$1" -f "$directory/bindings.jq" || return "$?"

    podman --remote=false network inspect "${networks[@]}" |
        jq -e --arg kind networks --arg project "$project" \
            --argjson count "$1" -f "$directory/bindings.jq"
}

existing_containers=$(owned_containers)
existing_networks=$(owned_networks)
[[ -z $existing_containers && -z $existing_networks ]]
must_be_absent network "${project}_routes"
must_be_absent network "${project}_excluded"
must_be_absent container "${project}_probe"

trap 'cleanup "$?"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

printf 'Project=%s; intended private listener=http://gateway:8080; no named volumes\n' "$project"
"${compose[@]}" up -d --no-recreate gateway mcp-upstream model-upstream excluded-upstream
record_bindings 4
"${compose[@]}" --profile proof run -T --no-deps --name "${project}_probe" probe
record_bindings 5
