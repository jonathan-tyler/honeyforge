#!/usr/bin/env bash
set -euo pipefail

if [[ "$#" -ne 4 ]]; then
    printf 'Usage: bash container/verify.sh BASE RESULT DEV_CONTAINER CONTAINER_WORKSPACE\n' >&2
    exit 2
fi

base_revision="$1"
result_revision="$2"
dev_container="$3"
container_workspace="$4"

assert_revision() {
    test "$(git rev-parse --verify "$result_revision^{commit}")" = "$result_revision"
    test "$(git rev-parse HEAD)" = "$result_revision"
    test -z "$(git status --porcelain=v1 --untracked-files=all)"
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
    'test "$(id -u)" -ne 0 && test -w "$HOME" && test -w . && command -v tsc && command -v tsserver && command -v typescript-language-server && tsc --version && typescript-language-server --version && node --version && npm --version && npm ci && npm run verify'
run podman exec --workdir "$container_workspace" "$dev_container" npm audit --omit=dev
run development_start
run shellcheck container/verify.sh .devcontainer/post-create.sh
run bash -n container/verify.sh .devcontainer/post-create.sh
run podman build --no-cache --target runtime --label "org.opencontainers.image.revision=$result_revision" -t localhost/honeyforge:runtime .
runtime_image="$(podman image inspect --format '{{.Id}}' localhost/honeyforge:runtime)"
run podman image inspect --format '{{.Id}} {{.Architecture}} {{.Os}} {{.Config.User}} {{json .Config.Entrypoint}} {{index .Config.Labels "org.opencontainers.image.revision"}}' "$runtime_image"
run python3 container/tests/runtime_smoke.py --image "$runtime_image" --dev-container "$dev_container" --workspace "$container_workspace"
run podman manifest inspect registry.access.redhat.com/hi/nodejs:26.13.0-builder
run podman manifest inspect registry.access.redhat.com/hi/nodejs:26.13.0
run bash -o pipefail -c 'curl --fail --silent --show-error --compressed https://api-hummingbird.hummingbird-project.io/v1/images/nodejs/tags | jq "{current: [.tags[] | select(.stream == \"26\" and .superseded == false and (.variant == \"default\" or .variant == \"builder\")) | {pull_url, variant, stream}]}"'

for variant in 26.13.0 26.13.0-builder; do
    run bash -o pipefail -c 'curl --fail --silent --show-error --compressed "https://api-hummingbird.hummingbird-project.io/v1/images/nodejs/vulnerabilities/$1" | jq "{scanned_at, scanner, summary, findings: [.vulnerabilities[] | {id, severity, components}]}"' _ "$variant"
done

assert_revision
printf '\nExact-result verification passed; final HEAD %s; final worktree clean; runtime image %s.\n' "$result_revision" "$runtime_image"
