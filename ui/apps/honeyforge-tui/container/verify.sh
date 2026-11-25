#!/usr/bin/env bash
set -euo pipefail

if [[ "$#" -ne 5 ]]; then
    printf 'Usage (from ui/): bash apps/honeyforge-tui/container/verify.sh BASE RESULT DEV_CONTAINER CONTAINER_UI_WORKSPACE RUNTIME_TAG\n' >&2
    exit 2
fi

base_revision="$1"
result_revision="$2"
dev_container="$3"
container_workspace="$4"
runtime_tag="$5"

assert_revision() {
    local resolved current worktree

    resolved="$(git rev-parse --verify "$result_revision^{commit}")" || return "$?"
    current="$(git rev-parse HEAD)" || return "$?"
    worktree="$(git status --porcelain=v1 --untracked-files=all)" || return "$?"
    test "$resolved" = "$result_revision" || return 1
    test "$current" = "$result_revision" || return 1
    test -z "$worktree"
}

run() {
    printf '\nSTART %s COMMAND ' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    printf '%q ' "$@"
    printf '\n'
    local exit_code=0

    "$@" || exit_code="$?"
    printf 'FINISH %s EXIT %s HEAD %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$exit_code" "$(git rev-parse HEAD)"
    git status --porcelain=v1 --untracked-files=all
    test "$exit_code" -eq 0
}

development_start() {
    local launch
    printf -v launch '%q ' podman exec -it --workdir "$container_workspace" "$dev_container" npm start
    printf 'Interactive task: %s\n' "$launch"
    { sleep 3; printf q; } | timeout 20s script --quiet --return --command "$launch" tests/output/development-start.typescript
}

test "$(git rev-parse --verify "$base_revision^{commit}")" = "$base_revision"
assert_revision
printf 'Exact-result verification base=%s result=%s; initial worktree clean.\n' "$base_revision" "$result_revision"

run podman inspect --format '{{.Id}} {{.Image}} {{.Config.User}} {{json .Mounts}}' "$dev_container"
run podman exec --workdir "$container_workspace" "$dev_container" bash -lc \
    'test "$(git rev-parse HEAD)" = "$1" && test -z "$(git status --porcelain=v1 --untracked-files=all)" && test "$(id -u)" -ne 0 && test -w "$HOME" && test -w . && command -v tsc && command -v tsserver && command -v typescript-language-server && tsc --version && typescript-language-server --version && node --version && npm --version && npm ci && npm run verify && test "$(git rev-parse HEAD)" = "$1" && test -z "$(git status --porcelain=v1 --untracked-files=all)"' _ "$result_revision"
run podman exec --workdir "$container_workspace" "$dev_container" npm audit --omit=dev
run development_start
run shellcheck apps/honeyforge-tui/container/verify.sh .devcontainer/honeyforge-tui/post-create.sh
run bash -n apps/honeyforge-tui/container/verify.sh .devcontainer/honeyforge-tui/post-create.sh
run podman build --no-cache --ignorefile .containerignore --file apps/honeyforge-tui/Containerfile --target runtime --label "org.opencontainers.image.revision=$result_revision" -t "$runtime_tag" ..
runtime_image="$(podman image inspect --format '{{.Id}}' "$runtime_tag")"
run podman image inspect --format '{{.Id}} {{.Architecture}} {{.Os}} {{.Config.User}} {{json .Config.Entrypoint}} {{index .Config.Labels "org.opencontainers.image.revision"}}' "$runtime_image"
run python3 apps/honeyforge-tui/container/tests/runtime_smoke.py --image "$runtime_image" --dev-container "$dev_container" --workspace "$container_workspace"
run podman manifest inspect registry.access.redhat.com/hi/nodejs:26.13.0-builder
run podman manifest inspect registry.access.redhat.com/hi/nodejs:26.13.0
run bash -o pipefail -c 'curl --fail --silent --show-error --compressed https://api-hummingbird.hummingbird-project.io/v1/images/nodejs/tags | jq "{current: [.tags[] | select(.stream == \"26\" and .superseded == false and (.variant == \"default\" or .variant == \"builder\")) | {pull_url, variant, stream}]}"'

for variant in 26.13.0 26.13.0-builder; do
    run bash -o pipefail -c 'curl --fail --silent --show-error --compressed "https://api-hummingbird.hummingbird-project.io/v1/images/nodejs/vulnerabilities/$1" | jq "{scanned_at, scanner, summary, findings: [.vulnerabilities[] | {id, severity, components}]}"' _ "$variant"
done

assert_revision
printf '\nExact-result verification passed; final HEAD %s; final worktree clean; runtime image %s.\n' "$result_revision" "$runtime_image"
