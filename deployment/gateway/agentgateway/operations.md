# Private Agentgateway fixture

Use this disposable fixture to check route-level authorization for MCP and chat
on one listener. It does not use the shared Compose deployment, a live model
provider, or real credentials.

## Validate without starting containers

From this directory in the socket-free
[Agentgateway command workspace](../../../gateway/docs/development.md), run:

```sh
uv --no-config run --no-project --with podman-compose==1.6.0 \
  --with PyYAML==6.0.3 --with pytest==9.2.0 \
  python -B -m pytest -c /dev/null -p no:cacheprovider -q tests
bash -n run-proof.sh
```

The tests check the listener and route configuration and run Compose 1.6.0
against a simulated Podman engine. They check the emitted create commands,
exact-ID starts, refusal on bad readbacks, and probe exit handling. These
checks do not observe real container bindings or listener behavior. With the
[v1.8.1 Linux release binary](https://github.com/agentgateway/agentgateway/releases/tag/v1.8.1)
on `PATH`, also run `agentgateway --validate-only -f config.yaml` to validate
against Agentgateway itself. Neither check demonstrates live enforcement.

## Run the private proof

Run only when starting a disposable stack is authorized, from the local
rootless Podman host, not from the command workspace. Use Podman 5.8.9 with
Netavark and working container DNS on Linux amd64, Podman Compose 1.6.0, Bash,
and jq. The digest-pinned images must already be local; the runner never pulls.
The fixture sets `pull_policy: never` because Compose can try to pull before
issuing `podman create`.
Do not publish a port or attach other workloads to the fixture networks.

```sh
./run-proof.sh --run-private-proof
```

- The runner generates a fresh project and owner label. The gateway and both
  protected targets use the private `routes` network. Only the probe can reach
  both `routes` and the separate `excluded` network. The only listener clients
  use is `http://gateway:8080` inside the project.
- Compose only creates the containers. The runner disables host subscription
  mounts for its Podman invocations and initializes only dependency-free
  containers outside a pod. It checks the initialized OCI file and private
  network attachments before starting the exact inspected IDs. A Compose
  render or a configured-but-not-initialized inspection cannot substitute for
  those readbacks. Do not modify these containers, their networks, or their
  files while the runner owns them: Podman does not make inspection and start
  a single atomic operation.
- The probe gets the same checks before its attached start. A zero launcher
  exit is not sufficient: Podman must report the exact probe as stopped or
  exited with exit code zero.
- With `fixture-mcp-only`, the probe initializes MCP, lists `fixture_identity`,
  and checks for `fixture-mcp-reply`. With `fixture-chat-only`, it requests
  `fixture-model` and checks for `fixture-model-reply`. In each case it checks
  that only the intended upstream saw the request.
- Both routes must return HTTP 401 to the other route's grant and to requests
  without a grant, with no upstream arrival. MCP denials also cover an existing
  session. The excluded target must respond directly, while `/excluded`
  through the gateway must return 404 with no arrival at any stand-in.

Keep the command output: it includes the project name, inspected container and
network IDs, and per-case before/after arrival counts. The exit trap removes only
IDs carrying the run's unique owner label and reads back their absence. A passing
probe without a successful teardown is not a passing run. There are no named
volumes; replies, sessions, and arrival counters are fixture-local. After an
uncatchable interruption, use the printed owner label to identify the exact
remaining IDs before removal and verify their absence. Keep reusable images.
