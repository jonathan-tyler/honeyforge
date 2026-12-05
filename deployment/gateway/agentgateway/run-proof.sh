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

services=(gateway mcp-upstream model-upstream excluded-upstream)

dispose_policy() {
    rm -f -- "$policy/runtime" "$policy/checked-state.jq" "$policy/crun" \
        "$policy/"*.{init,initialized,start,started} || return "$?"
    rmdir -- "$policy/hooks" "$policy/cdi" "$policy" || {
        printf 'Check retained policy directory: %s\n' "$policy" >&2
        return 1
    }
}

owned_containers() {
    "${engine[@]}" ps --all --filter "label=$owner" --format '{{.ID}}' --no-trunc
}

owned_networks() {
    "${engine[@]}" network ls --filter "label=$owner" --format '{{.ID}}' --no-trunc
}

must_be_absent() {
    local kind=$1 id=$2 result

    if "${engine[@]}" "$kind" exists "$id"; then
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
        "${engine[@]}" rm --force "$id" || cleanup_failed=1
        must_be_absent container "$id" || cleanup_failed=1
    done <<< "$container_ids"

    while IFS= read -r id; do
        [[ -n $id ]] || continue
        "${engine[@]}" network rm "$id" || cleanup_failed=1
        must_be_absent network "$id" || cleanup_failed=1
    done <<< "$network_ids"

    remaining=$(owned_containers) && [[ -z $remaining ]] || cleanup_failed=1
    remaining=$(owned_networks) && [[ -z $remaining ]] || cleanup_failed=1
    must_be_absent network "${project}_routes" || cleanup_failed=1
    must_be_absent network "${project}_excluded" || cleanup_failed=1

    if (( cleanup_failed )); then
        printf 'Teardown is not verified for owner %s; retaining %s\n' "$owner" "$policy" >&2
        exit 1
    fi

    dispose_policy || exit "$?"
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

    "${engine[@]}" network inspect "${networks[@]}" |
        jq -escS --arg project "$project" --arg first "${networks[0]}" --arg second "${networks[1]}" \
            -f "$directory/private-networks.jq"
}

guard_networks() {
    local observed

    observed=$(inspect_networks) || return "$?"

    if [[ $observed != "$networks" ]]; then
        printf 'Private network identities changed for %s\n' "$owner" >&2
        return 1
    fi
}

prepare_container() {
    local service=$1 id readback

    readback=$("${engine[@]}" container inspect "${project}_${service}_1") || return "$?"

    if ! id=$(jq -ers --arg project "$project" --arg service "$service" --arg id "" \
        --arg runtime "$runtime" \
        -f "$directory/start-subject.jq" <<< "$readback"); then
        printf 'Expected a newly created, dependency-free container for %s\n' "$service" >&2
        return 1
    fi

    "$runtime" check-policy || return "$?"
    (set -o noclobber; : > "$policy/$id.init") || return "$?"
    "${engine[@]}" container init "$id" >&2 || return "$?"

    if [[ -e $policy/$id.init || ! -f $policy/$id.initialized ]]; then
        printf 'Initialization bypassed the checked OCI runtime for %s\n' "$id" >&2
        return 1
    fi

    printf '%s\n' "$id"
}

guard_start() {
    local service=$1 id=$2 readback oci spec digest bindings

    readback=$("${engine[@]}" container inspect "$id") || return "$?"

    if ! oci=$(jq -ers --arg project "$project" --arg service "$service" --arg id "$id" \
        --arg runtime "$runtime" \
        -f "$directory/start-subject.jq" <<< "$readback") || [[ ! -f $oci || -L $oci ]]; then
        printf 'Missing initialized container or exact OCI configuration for %s (%s)\n' "$service" "$id" >&2
        return 1
    fi

    spec=$(< "$oci") || return "$?"
    digest=$(printf '%s' "$spec" | sha256sum) || return "$?"
    bindings=$(printf '%s\n%s\n' "$readback" "$spec" |
        jq -ecs --arg project "$project" --arg service "$service" \
            --arg id "$id" --arg directory "$directory" --argjson networks "$networks" \
            -f "$directory/bindings.jq") || return "$?"

    if [[ $(< "$policy/$id.initialized") != "$oci"$'\n'"${digest%% *}" ]]; then
        printf 'OCI configuration differs from initialization for %s (%s)\n' "$service" "$id" >&2
        return 1
    fi

    (set -o noclobber; jq -ec --arg oci "$oci" --arg digest "${digest%% *}" \
        '{pid, $oci, $digest}' <<< "$bindings" > "$policy/$id.start") || return "$?"
    printf '%s\n' "$bindings"
}

start_checked() {
    local id

    guard_networks || return "$?"
    "$runtime" check-policy || return "$?"
    "${engine[@]}" start "$@" || return "$?"

    for id in "$@"; do
        [[ $id == --attach ]] && continue

        if [[ ! -f $policy/$id.started ]]; then
            printf 'Start bypassed the checked OCI runtime for %s\n' "$id" >&2
            return 1
        fi
    done
}

podman_path=$(type -P podman)
crun_path=$(type -P crun)
build_notes=$(LC_ALL=C readelf -n "$podman_path")
build_note='Build ID: e3060dad124cb92ec142eb56cd7e7a92a4823b0f'

if [[ $(podman-compose --dry-run --version) != 'podman-compose version 1.6.0' ||
      $("$podman_path" --remote=false --version) != 'podman version 5.8.9' ||
      $build_notes$'\n' != *"$build_note"$'\n'* ]]; then
    printf 'The proof requires Podman Compose 1.6.0 and the checked Fedora Podman 5.8.9 build.\n' >&2
    exit 1
fi

for file in config.yaml standin.py probe.py; do
    if [[ ! -f $directory/$file || -L $directory/$file ]]; then
        printf 'Expected a regular fixture source: %s\n' "$directory/$file" >&2
        exit 1
    fi
done

policy_parent=$(cd -- "${TMPDIR:-/tmp}" && pwd -P)
policy=$(mktemp -d "$policy_parent/agentgateway-proof.XXXXXXXX")
trap 'result=$?; dispose_policy || exit 1; exit "$result"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

runtime="$policy/runtime"
mkdir -- "$policy/hooks" "$policy/cdi"
cp -- "$directory/checked-runtime.sh" "$runtime"
cp -- "$directory/checked-state.jq" "$policy/"
chmod 700 "$runtime"
ln -s -- "$crun_path" "$policy/crun"

# Override fallback mount, hook, and CDI policy in every local engine process.
engine=("$podman_path" --remote=false --default-mounts-file=/dev/null
    "--hooks-dir=$policy/hooks" "--cdi-spec-dir=$policy/cdi" "--runtime=$runtime")

compose=(podman-compose "--podman-path=$podman_path" --in-pod=false --no-cleanup
    --podman-run-args='--image-volume=ignore --http-proxy=false --read-only-tmpfs=false'
    --env-file /dev/null --file "$directory/compose.yaml" --project-name "$project" --profile proof)

for option in "${engine[@]:1}"; do
    # Compose uses shlex.split, not Bash's printf %q syntax.
    compose+=("--podman-args='${option//\'/\'\\\'\'}'")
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

"$runtime" check-policy
printf 'Project=%s; intended private listener=http://gateway:8080; no named volumes\n' "$project"
"${compose[@]}" up --no-start --no-build --no-recreate "${services[@]}" probe

networks=$(inspect_networks)
printf 'Private networks: %s\n' "$networks"
service_ids=()

for service in "${services[@]}"; do
    id=$(prepare_container "$service")
    service_ids+=("$id")
done

for index in "${!services[@]}"; do
    guard_start "${services[index]}" "${service_ids[index]}"
done

start_checked "${service_ids[@]}"

guard_networks
probe_id=$(prepare_container probe)
guard_start probe "$probe_id"
start_checked --attach "$probe_id" </dev/null

probe_exit=$("${engine[@]}" container inspect \
    --format '{{.Id}} {{.State.Status}} {{.State.ExitCode}}' "$probe_id")

# Podman distinguishes a stopped workload from one whose runtime has been cleaned up.
if [[ $probe_exit != "$probe_id stopped 0" && $probe_exit != "$probe_id exited 0" ]]; then
    printf 'Probe %s did not reach a successful exit: %s\n' "$probe_id" "$probe_exit" >&2
    exit 1
fi
