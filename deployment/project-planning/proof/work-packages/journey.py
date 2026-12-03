import argparse
import hashlib
import json
import sys
from typing import cast
from urllib.parse import urlsplit

from playwright.sync_api import (
    APIRequestContext,
    APIResponse,
    Playwright,
    expect,
    sync_playwright,
)

ATTACHMENT = bytes(range(256)) + b"\x00honeyforge attachment\xff"
PROJECT_NAME = "Private isolation fixture"
UPDATED_SUBJECT = "Updated synthetic record"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def record(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise TypeError("Expected a JSON object")

    # JSON objects have string keys; callers validate each consumed value.
    return cast(dict[str, object], value)


def number(value: object) -> int:
    if type(value) is not int:
        raise TypeError("Expected a JSON integer")

    return value


def text(value: object) -> str:
    if not isinstance(value, str):
        raise TypeError("Expected a string")

    return value


def data(response: APIResponse, status: int) -> dict[str, object]:
    require(response.status == status, f"Expected HTTP {status}; observed {response.status}")
    payload: object = response.json()

    return record(payload)


def link(payload: dict[str, object], key: str) -> str:
    href = text(record(record(payload["_links"])[key])["href"])
    parsed = urlsplit(href)

    require(
        not parsed.netloc and not parsed.scheme and parsed.path.startswith("/api/v3/"),
        "Expected a same-origin API v3 link",
    )

    return href


def author(
    playwright: Playwright,
    origin: str,
    credentials: dict[str, object],
    username: str,
) -> APIRequestContext:
    token = text(record(credentials["tokens"])[username])
    return playwright.request.new_context(
        base_url=origin,
        extra_http_headers={"Authorization": f"Bearer {token}", "Accept": "application/hal+json"},
        max_redirects=0,
        timeout=10_000,
    )


def sign_in(playwright: Playwright, origin: str, password: str, project_path: str) -> None:
    browser = playwright.chromium.launch()

    try:
        page = browser.new_page()
        page.route(
            "**/*",
            lambda route: (
                route.continue_() if route.request.url.startswith(f"{origin}/") else route.abort()
            ),
        )
        page.goto(f"{origin}/login")
        page.get_by_label("Username", exact=True).fill("editor")
        page.get_by_label("Password", exact=True).fill(password)
        page.get_by_role("button", name="Sign in", exact=True).click()
        page.goto(f"{origin}{project_path}")
        expect(page.get_by_role("heading", name=PROJECT_NAME, exact=True).first).to_be_visible()
    finally:
        browser.close()


def create(api: APIRequestContext, project: int, work_type: int, subject: str) -> dict[str, object]:
    payload = {
        "subject": subject,
        "_links": {
            "project": {"href": f"/api/v3/projects/{project}"},
            "type": {"href": f"/api/v3/types/{work_type}"},
        },
    }
    response = api.post(
        "/api/v3/work_packages", data=payload, headers={"Content-Type": "application/hal+json"}
    )

    return data(response, 201)


def change(api: APIRequestContext, resource: str, version: int, subject: str) -> APIResponse:
    return api.patch(
        resource,
        data={"subject": subject, "lockVersion": version},
        headers={"Content-Type": "application/hal+json"},
    )


def deny(response: APIResponse, status: int) -> None:
    require(data(response, status)["_type"] == "Error", "Expected an API authorization error")


def verify_permissions(
    playwright: Playwright,
    origin: str,
    fixture: dict[str, object],
    editor: APIRequestContext,
    work: dict[str, object],
) -> None:
    project_resource = f"/api/v3/projects/{number(fixture['project'])}"
    work_resource = link(work, "self")
    version = number(work["lockVersion"])

    anonymous = playwright.request.new_context(base_url=origin, max_redirects=0, timeout=10_000)

    try:
        deny(anonymous.get(work_resource), 401)
    finally:
        anonymous.dispose()

    for username in ("reader", "outsider"):
        api = author(playwright, origin, fixture, username)

        try:
            identity = data(api.get("/api/v3/users/me"), 200)
            require(
                identity["login"] == username,
                "The authorization control signed in as the wrong user",
            )

            if username == "reader":
                require(
                    data(api.get(project_resource), 200)["name"] == PROJECT_NAME,
                    "Wrong private project",
                )
                require(
                    data(api.get(work_resource), 200)["subject"] == UPDATED_SUBJECT,
                    "Wrong work package",
                )
                deny(change(api, work_resource, version, "Reader must not write"), 403)
            else:
                other_resource = f"/api/v3/projects/{number(fixture['other_project'])}"

                require(
                    data(api.get(other_resource), 200)["name"] == "Unrelated isolation fixture",
                    "Wrong control project",
                )
                deny(api.get(project_resource), 404)
                deny(api.get(work_resource), 404)
                deny(change(api, work_resource, version, "Outsider must not write"), 404)
        finally:
            api.dispose()

    unchanged = data(editor.get(work_resource), 200)
    require(
        unchanged["subject"] == UPDATED_SUBJECT and unchanged["lockVersion"] == version,
        "Denied write changed the record",
    )


def initial_state(editor: APIRequestContext, fixture: dict[str, object]) -> dict[str, object]:
    project = number(fixture["project"])
    identity = data(editor.get("/api/v3/users/me"), 200)
    require(identity["login"] == "editor", "Expected the editor API identity")
    require(
        data(editor.get(f"/api/v3/projects/{project}"), 200)["name"] == PROJECT_NAME,
        "Wrong project",
    )

    created = create(editor, project, number(fixture["type"]), "Original synthetic record")
    resource = link(created, "self")
    observed = data(editor.get(resource), 200)
    require(
        observed["id"] == created["id"] and observed["subject"] == "Original synthetic record",
        "Create readback did not match",
    )
    changed = data(change(editor, resource, number(observed["lockVersion"]), UPDATED_SUBJECT), 200)
    readback = data(editor.get(resource), 200)
    require(
        readback["id"] == created["id"] and readback["subject"] == UPDATED_SUBJECT,
        "Update readback did not match",
    )
    require(
        readback["lockVersion"] == changed["lockVersion"] != observed["lockVersion"],
        "Update did not advance the lock version",
    )

    return readback


def attachment(editor: APIRequestContext, work: dict[str, object]) -> dict[str, object]:
    uploaded = data(
        editor.post(
            f"{link(work, 'self')}/attachments",
            multipart={
                "metadata": '{"fileName":"isolation-fixture.bin"}',
                "file": {
                    "name": "isolation-fixture.bin",
                    "mimeType": "application/octet-stream",
                    "buffer": ATTACHMENT,
                },
            },
        ),
        201,
    )

    return uploaded


def check_bytes(editor: APIRequestContext, resource: str) -> str:
    response = editor.get(resource)
    require(
        response.status == 200, f"Attachment did not return bytes directly (HTTP {response.status})"
    )
    body = response.body()
    require(body == ATTACHMENT, "Downloaded attachment bytes did not match the source fixture")

    return hashlib.sha256(body).hexdigest()


def verify_replacement(
    editor: APIRequestContext, fixture: dict[str, object], before: dict[str, object]
) -> None:
    resource = text(before["work"])
    work = data(editor.get(resource), 200)
    require(
        work["id"] == before["id"] and work["subject"] == UPDATED_SUBJECT,
        "Record did not survive replacement",
    )
    require(work["lockVersion"] == before["version"], "Persisted lock version changed")
    require(
        link(work, "project") == f"/api/v3/projects/{number(fixture['project'])}",
        "Persisted project changed",
    )

    metadata = data(editor.get(text(before["attachment"])), 200)
    require(metadata["id"] == before["attachment_id"], "Attachment identity changed")
    require(
        check_bytes(editor, link(metadata, "downloadLocation")) == before["sha256"],
        "Attachment checksum changed",
    )

    data(change(editor, resource, number(work["lockVersion"]), "New write after replacement"), 200)
    require(
        data(editor.get(resource), 200)["subject"] == "New write after replacement",
        "New write did not survive readback",
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=["permissions", "api-write", "write", "recover"])
    parser.add_argument("origin")
    args = parser.parse_args()
    origin = text(args.origin)
    parsed = urlsplit(origin)
    require(
        parsed.scheme == "http"
        and parsed.hostname == "127.0.0.1"
        and origin == f"http://127.0.0.1:{parsed.port}",
        "Use the disposable loopback endpoint",
    )
    input_data: object = json.load(sys.stdin)
    fixture = record(input_data)

    with sync_playwright() as playwright:
        editor = author(playwright, origin, fixture, "editor")

        try:
            if args.phase == "recover":
                verify_replacement(editor, fixture, record(fixture["before"]))
            else:
                if args.phase == "permissions":
                    sign_in(
                        playwright,
                        origin,
                        text(fixture["password"]),
                        "/projects/private-isolation-fixture",
                    )

                work = initial_state(editor, fixture)

                if args.phase == "permissions":
                    verify_permissions(playwright, origin, fixture, editor, work)
                elif args.phase == "api-write":
                    print("The authorized API create/update was read back.")
                elif args.phase == "write":
                    uploaded = attachment(editor, work)
                    sha256 = check_bytes(editor, link(uploaded, "downloadLocation"))
                    print(
                        json.dumps(
                            {
                                "work": link(work, "self"),
                                "id": work["id"],
                                "version": work["lockVersion"],
                                "attachment": link(uploaded, "self"),
                                "attachment_id": uploaded["id"],
                                "sha256": sha256,
                            }
                        )
                    )
        finally:
            editor.dispose()


if __name__ == "__main__":
    main()
