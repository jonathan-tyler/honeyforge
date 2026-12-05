#!/usr/bin/env bash
set -euo pipefail

policy=${0%/*}
runtime="$policy/crun"

check_policy() (
    shopt -s dotglob nullglob
    local directory
    local -a entries

    for directory in "$policy/hooks" "$policy/cdi"; do
        if [[ ! -d $directory || -L $directory || ! -O $directory || ! -r $directory ||
              ! -x $directory ]]; then
            printf 'Unusable engine policy directory: %s\n' "$directory" >&2
            return 1
        fi

        entries=("$directory"/*)

        if (( ${#entries[@]} != 0 )); then
            printf 'Nonempty engine policy directory: %s\n' "$directory" >&2
            return 1
        fi
    done
)

if [[ $# == 1 && $1 == check-policy ]]; then
    check_policy
    exit
fi

refuse() {
    printf 'Checked OCI runtime refused %s: %s\n' "$action" "$1" >&2
    exit 1
}

# Preserve global runtime flags, including the state directory, when asking crun for state.
args=("$@")
global=()

while [[ $# -gt 0 ]]; do
    case $1 in
        --cgroup-manager|--log|--log-format|--log-level|--root|--rootless)
            [[ $# -ge 2 ]] || exit 1
            global+=("$1" "$2")
            shift 2
            ;;
        --cgroup-manager=*|--log=*|--log-format=*|--log-level=*|--root=*|--rootless=*|--debug|--systemd-cgroup)
            global+=("$1")
            shift
            ;;
        *)
            break
            ;;
    esac
done

action=${1:-missing-action}

case $action in
    create)
        id=${!#}

        # Only explicit init gets a one-use create permit. Podman start must never reinit.
        [[ $id =~ ^[a-f0-9]{64}$ && -f $policy/$id.init ]] || refuse 'no init permit'
        check_policy || exit "$?"
        [[ ${2:-} == --bundle && ${3:-} == /*/"$id"/userdata ]] ||
            refuse 'unexpected conmon bundle'
        rm -- "$policy/$id.init"

        oci="$3/config.json"
        [[ -f $oci && ! -L $oci ]] || refuse 'missing OCI configuration for initialization'
        spec=$(< "$oci")
        digest=$(printf '%s' "$spec" | sha256sum)

        (set -o noclobber; printf '%s\n%s\n' "$oci" "${digest%% *}" > "$policy/$id.initialized")
        ;;
    start)
        id=${2:-}
        [[ $# == 2 && $id =~ ^[a-f0-9]{64}$ && -f $policy/$id.start ]] ||
            refuse 'no checked start permit'

        check_policy || exit "$?"
        state=$("$runtime" "${global[@]}" state "$id")
        oci=$(jq -ner --arg id "$id" --argjson state "$state" \
            --slurpfile permit "$policy/$id.start" -f "$policy/checked-state.jq") ||
            refuse 'runtime state differs from the checked initialization'
        [[ -f $oci && ! -L $oci ]] || refuse 'checked OCI configuration is missing'
        spec=$(< "$oci")
        digest=$(printf '%s' "$spec" | sha256sum)

        jq -e --arg digest "${digest%% *}" '.digest == $digest' "$policy/$id.start" >/dev/null ||
            refuse 'OCI configuration changed after inspection'

        mv -T -- "$policy/$id.start" "$policy/$id.started"
        ;;
    --version|-v|-V|features|state|kill|delete)
        ;;
    *)
        refuse 'operation is outside the fixture lifecycle'
        ;;
esac

exec "$runtime" "${args[@]}"
