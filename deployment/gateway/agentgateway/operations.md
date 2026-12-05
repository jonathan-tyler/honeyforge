# Private Agentgateway fixture

Use this disposable fixture to check route-level authorization for MCP and chat
on one listener. It does not use the shared Compose deployment, a live model
provider, or real credentials.

## Validate without starting containers

From this directory in the socket-free
[Agentgateway command workspace](../../../gateway/docs/development.md), run:

```sh
uv --no-config run --no-project --with podman-compose==1.5.0 \
  --with PyYAML==6.0.3 --with pytest==9.2.0 \
  python -B -m pytest -c /dev/null -p no:cacheprovider -q tests
bash -n run-proof.sh
```

The tests check the listener, route grants, and Compose model, then exercise
both startup guards against a simulated Podman command interface. The tests
show call ordering and refusal on bad readback, not real container bindings
or listener behavior. With the
[v1.8.1 Linux release binary](https://github.com/agentgateway/agentgateway/releases/tag/v1.8.1)
on `PATH`, also run `agentgateway --validate-only -f config.yaml` to validate
against Agentgateway itself. Neither check demonstrates live enforcement.

## Run the private proof

Run only when starting a disposable stack is authorized, from the local
rootless Podman host, not from the command workspace. Use Podman 5.8 with
Netavark and working container DNS on Linux amd64, Podman Compose 1.5.0, Bash,
and jq. The digest-pinned images must already be local; the runner never pulls.
Do not publish a port or attach other workloads to the fixture networks.

```sh
./run-proof.sh --run-private-proof
```

- The runner generates a fresh project and owner label. The gateway and both
  protected targets use the private `routes` network. Only the probe can reach
  both `routes` and the separate `excluded` network. The only listener clients
  use is `http://gateway:8080` inside the project.
- Compose only creates the containers. Podman initializes each workload
  without starting it. The runner checks the initialized container's mounts
  and private network attachments against the fixture allowlist and starts only
  the inspected IDs. It checks the one-off probe separately before attaching
  to its start and requires the probe to exit successfully. If Podman cannot
  supply a usable OCI spec or network readback, the runner fails closed; a
  Compose render is not a substitute.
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
