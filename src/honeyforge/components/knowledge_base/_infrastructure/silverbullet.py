from hashlib import sha256
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from .._core.knowledge_base_component_application import KnowledgeBaseError, VersionedMarkdown

MAX_SEARCH_HITS = 40
MAX_RESPONSE_BYTES = 1024 * 1024
RAW_FILE = {"Accept": "application/octet-stream"}


def _note_route(reference: str) -> str:
    return f"/.fs/{quote(reference, safe='/')}.md"


def _decode_markdown(body: bytes) -> str:
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError:
        raise KnowledgeBaseError("upstream_unavailable") from None


def _etag(digest: str) -> str:
    return f'"sha256:{digest}"'


class _SearchHit(BaseModel):
    model_config = ConfigDict(strict=True)

    page: str


class _SearchResults(BaseModel):
    model_config = ConfigDict(strict=True)

    items: list[_SearchHit]
    partial: bool


class SilverBulletNoteSource:
    def __init__(self, space_url: str, token: str) -> None:
        self._space_url = space_url.rstrip("/")
        self._token = token

    def _client(self) -> httpx.Client:
        return httpx.Client(
            headers={"Authorization": f"Bearer {self._token}"},
            trust_env=False,
            follow_redirects=False,
            timeout=5,
        )

    def _request(
        self,
        method: str,
        route: str,
        payload: dict[str, object] | None = None,
        *,
        headers: dict[str, str] | None = None,
    ) -> tuple[bytes, str, str | None]:
        try:
            with (
                self._client() as client,
                client.stream(
                    method, self._space_url + route, json=payload, headers=headers
                ) as response,
            ):
                if response.status_code in (401, 403):
                    raise KnowledgeBaseError("refused")
                if response.status_code == 404 and route.startswith("/.fs/"):
                    raise KnowledgeBaseError("not_found")
                if response.status_code != 200:
                    raise KnowledgeBaseError("upstream_unavailable")

                media_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
                body = bytearray()

                for chunk in response.iter_bytes():
                    if len(chunk) > MAX_RESPONSE_BYTES - len(body):
                        raise KnowledgeBaseError("upstream_unavailable")

                    body.extend(chunk)

                return bytes(body), media_type, response.headers.get("etag")
        except (httpx.HTTPError, httpx.InvalidURL):
            raise KnowledgeBaseError("upstream_unavailable") from None

    def search(self, query: str) -> tuple[str, ...]:
        body, _, _ = self._request(
            "POST",
            "/.search/query",
            {"query": query, "mode": "words", "scope": "pages", "limit": MAX_SEARCH_HITS},
        )

        try:
            results = _SearchResults.model_validate_json(body)
        except ValidationError:
            raise KnowledgeBaseError("upstream_unavailable") from None

        if results.partial or len(results.items) > MAX_SEARCH_HITS:
            raise KnowledgeBaseError("upstream_unavailable")

        return tuple(hit.page for hit in results.items)

    def read_markdown(self, reference: str) -> str:
        body, _, _ = self._request("GET", _note_route(reference))

        return _decode_markdown(body)

    def image_type(self, reference: str) -> str | None:
        try:
            _, media_type, _ = self._request("HEAD", f"/.fs/{quote(reference, safe='/')}")
        except KnowledgeBaseError as error:
            if error.code == "not_found":
                return None

            raise

        return media_type if media_type.startswith("image/") else None

    def versioned_markdown(self, reference: str) -> VersionedMarkdown | None:
        try:
            body, _, tag = self._request("GET", _note_route(reference), headers=RAW_FILE)
        except KnowledgeBaseError as error:
            if error.code == "not_found":
                return None

            raise

        digest = sha256(body).hexdigest()

        if tag != _etag(digest):
            raise KnowledgeBaseError("refused")

        return VersionedMarkdown(_decode_markdown(body), digest)

    def put_markdown(self, reference: str, markdown: str, expected_sha256: str | None) -> None:
        body = markdown.encode("utf-8")
        headers = (
            {"If-None-Match": "*"}
            if expected_sha256 is None
            else {"If-Match": _etag(expected_sha256)}
        )

        try:
            with (
                self._client() as client,
                client.stream(
                    "PUT",
                    self._space_url + _note_route(reference),
                    content=body,
                    headers=headers | {"Content-Type": "text/markdown; charset=utf-8"},
                ) as response,
            ):
                if response.status_code in (401, 403):
                    raise KnowledgeBaseError("refused")

                if response.status_code == 412:
                    raise KnowledgeBaseError("stale")

                if response.status_code != 200 or response.headers.get("etag") != _etag(
                    sha256(body).hexdigest()
                ):
                    raise KnowledgeBaseError("uncertain")
        except (httpx.HTTPError, httpx.InvalidURL):
            raise KnowledgeBaseError("uncertain") from None
