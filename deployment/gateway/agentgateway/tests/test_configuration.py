"""Check the fixture's route and isolation contracts without creating resources."""

import os
import subprocess
from pathlib import Path
from typing import cast

import pytest
from yaml import safe_load

FIXTURE = Path(__file__).resolve().parents[1]
PROJECT = "agentgateway-proof-static"
OWNER = "io.honeyforge.agentgateway.proof"
AGENTGATEWAY_IMAGE = (
    "cr.agentgateway.dev/agentgateway@"
    "sha256:dccec864e142adac5e17f88097954cea130028382f4bc937a8b2aacf60d0c7cb"
)

STANDIN_IMAGE = (
    "registry.access.redhat.com/hi/python@"
    "sha256:d38336689e0329e5c1fe12c9fcf950587e0d2c94f7c259714b8ed8c91adf755c"
)


def mapping(value: object) -> dict[str, object]:
    assert isinstance(value, dict)
    assert all(isinstance(key, str) for key in cast("dict[object, object]", value))

    return cast("dict[str, object]", value)


@pytest.fixture(scope="module")
def gateway_config() -> dict[str, object]:
    return mapping(safe_load((FIXTURE / "config.yaml").read_text()))


@pytest.fixture(scope="module")
def compose_config() -> dict[str, object]:
    rendered = subprocess.run(
        [
            "podman-compose",
            "--dry-run",
            "--podman-path",
            "/usr/bin/false",
            "--in-pod=false",
            "--env-file",
            "/dev/null",
            "--project-name",
            PROJECT,
            "--file",
            str(FIXTURE / "compose.yaml"),
            "--profile",
            "proof",
            "config",
        ],
        env={**os.environ, "AGENTGATEWAY_FIXTURE_PROJECT": PROJECT},
        check=True,
        capture_output=True,
        text=True,
        timeout=15,
    )

    return mapping(safe_load(rendered.stdout))


def test_only_one_http_listener(gateway_config: dict[str, object]) -> None:
    assert gateway_config.keys() == {"config", "gateways", "routes"}
    assert gateway_config["gateways"] == {"fixture": {"port": 8080, "protocol": "HTTP"}}

    runtime = mapping(gateway_config["config"])

    assert runtime["adminAddr"] == runtime["statsAddr"] == runtime["readinessAddr"] == "off"
    assert "database" not in runtime


def test_exact_routes_require_different_credentials_and_dial_only_their_upstreams(
    gateway_config: dict[str, object],
) -> None:
    entries = gateway_config["routes"]
    assert isinstance(entries, list)

    route_entries = cast("list[object]", entries)
    routes = {str(route["name"]): route for route in map(mapping, route_entries)}

    assert len(route_entries) == 2
    assert routes.keys() == {"mcp", "chat"}

    for name, path, key in (
        ("mcp", "/mcp", "fixture-mcp-only"),
        ("chat", "/v1/chat/completions", "fixture-chat-only"),
    ):
        route = routes[name]

        assert route["gateways"] == ["fixture"]
        assert route["matches"] == [{"path": {"exact": path}}]
        assert route["policies"] == {
            "apiKey": {
                "mode": "strict",
                "location": {"header": {"name": "authorization", "prefix": "Bearer "}},
                "keys": [{"key": key}],
            }
        }

    assert routes["mcp"]["backends"] == [
        {
            "mcp": {
                "statefulMode": "stateful",
                "prefixMode": "never",
                "targets": [
                    {"name": "fixture-inspector", "mcp": {"host": "http://mcp-upstream:8090/mcp"}}
                ],
            }
        }
    ]

    assert routes["chat"]["backends"] == [
        {
            "ai": {
                "name": "fixture-chat",
                "hostOverride": "model-upstream:8090",
                "pathOverride": "/v1/chat/completions",
                "provider": {"openAI": {}},
            }
        }
    ]


def test_compose_has_only_private_project_resources(compose_config: dict[str, object]) -> None:
    assert not {"volumes", "secrets", "configs", "include"} & compose_config.keys()

    networks = mapping(compose_config["networks"])

    assert networks.keys() == {"routes", "excluded"}

    for name in ("routes", "excluded"):
        assert networks[name] == {
            "name": f"{PROJECT}_{name}",
            "internal": True,
            "labels": {OWNER: PROJECT},
        }

    services = mapping(compose_config["services"])
    allowed_networks = {
        "gateway": ["routes"],
        "mcp-upstream": ["routes"],
        "model-upstream": ["routes"],
        "excluded-upstream": ["excluded"],
        "probe": ["routes", "excluded"],
    }

    assert services.keys() == allowed_networks.keys()

    for name, attached in allowed_networks.items():
        service = mapping(services[name])

        assert (
            not {
                "ports",
                "network_mode",
                "container_name",
                "privileged",
                "environment",
                "env_file",
            }
            & service.keys()
        )
        assert service["networks"] == attached
        assert service["labels"] == {OWNER: PROJECT}
        assert service["platform"] == "linux/amd64"
        assert service["pull_policy"] == "never"
        assert service["read_only"] is True
        assert service["user"] == "65532:65532"


def test_compose_binds_only_the_pinned_gateway_and_fixture_files(
    compose_config: dict[str, object],
) -> None:
    services = mapping(compose_config["services"])
    gateway = mapping(services["gateway"])
    probe = mapping(services["probe"])

    assert gateway["image"] == AGENTGATEWAY_IMAGE
    assert gateway["command"] == ["-f", "/fixture/config.yaml"]
    assert gateway["volumes"] == ["./config.yaml:/fixture/config.yaml:ro"]

    for role in ("mcp", "model", "excluded"):
        upstream = mapping(services[f"{role}-upstream"])

        assert upstream["image"] == STANDIN_IMAGE
        assert upstream["command"] == ["python3.13", "-B", "/fixture/standin.py", role]
        assert upstream["volumes"] == ["./standin.py:/fixture/standin.py:ro"]

    assert probe["image"] == STANDIN_IMAGE
    assert probe["profiles"] == ["proof"]
    assert probe["command"] == ["python3.13", "-B", "/fixture/probe.py"]
    assert probe["volumes"] == ["./probe.py:/fixture/probe.py:ro"]
