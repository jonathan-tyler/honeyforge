from dataclasses import dataclass
from typing import Literal, Protocol
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt
from markdown_it.token import Token

ErrorCode = Literal["refused", "not_found", "upstream_unavailable", "invalid_input"]
MAX_NOTE_IMAGES = 16


class KnowledgeBaseError(Exception):
    def __init__(self, code: ErrorCode) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class NoteMedia:
    reference: str
    media_type: str


@dataclass(frozen=True)
class Note:
    reference: str
    markdown: str
    media: tuple[NoteMedia, ...]


class NoteSource(Protocol):
    def search(self, query: str) -> tuple[str, ...]: ...

    def read_markdown(self, reference: str) -> str: ...

    def image_type(self, reference: str) -> str | None: ...


def valid_reference(reference: str) -> bool:
    return (
        0 < len(reference) <= 512
        and reference.isprintable()
        and "\\" not in reference
        and all(part not in {"", ".", ".."} for part in reference.split("/"))
    )


def image_reference(note: str, source: str) -> str | None:
    try:
        url = urlsplit(source)
        relative = unquote(url.path, errors="strict")
    except ValueError:
        return None

    if url.scheme or url.netloc or url.query or not relative or relative.startswith("/"):
        return None

    parts = note.split("/")[:-1]

    for part in relative.split("/"):
        if part == "..":
            if not parts:
                return None

            parts.pop()
        elif part != ".":
            parts.append(part)

    reference = "/".join(parts)

    return reference if valid_reference(reference) else None


def images(tokens: list[Token]) -> list[str]:
    sources: list[str] = []

    for token in tokens:
        if token.type == "image":
            source = token.attrGet("src")

            if isinstance(source, str):
                sources.append(source)
        elif token.children:
            sources.extend(images(token.children))

    return sources


class KnowledgeBaseComponentApplication:
    def __init__(self, source: NoteSource) -> None:
        self._source = source
        self._markdown = MarkdownIt("commonmark", {"html": False})

    def search(self, query: str) -> tuple[str, ...]:
        query = query.strip()

        if not query or len(query) > 512 or not query.isprintable():
            raise KnowledgeBaseError("invalid_input")

        references = self._source.search(query)

        return tuple(dict.fromkeys(ref for ref in references if valid_reference(ref)))

    def read(self, reference: str) -> Note:
        if not valid_reference(reference):
            raise KnowledgeBaseError("invalid_input")

        markdown = self._source.read_markdown(reference)
        candidates = dict.fromkeys(
            candidate
            for source in images(self._markdown.parse(markdown))
            if (candidate := image_reference(reference, source)) is not None
        )

        if len(candidates) > MAX_NOTE_IMAGES:
            raise KnowledgeBaseError("upstream_unavailable")

        media: list[NoteMedia] = []

        for candidate in candidates:
            media_type = self._source.image_type(candidate)

            if media_type is not None:
                media.append(NoteMedia(candidate, media_type))

        return Note(reference, markdown, tuple(media))
