from dataclasses import dataclass
from threading import Lock
from time import monotonic
from typing import Literal, Protocol
from urllib.parse import quote, unquote, urlsplit
from uuid import uuid4

from markdown_it import MarkdownIt
from markdown_it.token import Token

ErrorCode = Literal[
    "refused", "not_found", "upstream_unavailable", "invalid_input", "stale", "uncertain"
]
MAX_NOTE_IMAGES = 16
MAX_CHANGE_BYTES = 128 * 1024
MAX_PREVIEWS = 32
PREVIEW_SECONDS = 300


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


@dataclass(frozen=True)
class CreateNote:
    markdown: str
    operation: Literal["create"]


@dataclass(frozen=True)
class EditNoteBody:
    before: str
    after: str
    operation: Literal["edit_body"]


@dataclass(frozen=True)
class LinkNoteMedia:
    media_reference: str
    operation: Literal["link_media"]


type NoteChange = CreateNote | EditNoteBody | LinkNoteMedia


@dataclass(frozen=True)
class NoteDelta:
    offset: int
    removed: str
    inserted: str


@dataclass(frozen=True)
class NotePreview:
    preview_id: str
    reference: str
    expected_sha256: str | None
    delta: NoteDelta


@dataclass(frozen=True)
class AppliedNoteChange:
    reference: str
    markdown: str
    status: Literal["verified"] = "verified"


@dataclass(frozen=True)
class VersionedMarkdown:
    markdown: str
    sha256: str


@dataclass(frozen=True)
class PendingNoteChange:
    preview: NotePreview
    markdown: str
    media_reference: str | None
    expires: float


class NoteSource(Protocol):
    def search(self, query: str) -> tuple[str, ...]: ...

    def read_markdown(self, reference: str) -> str: ...

    def image_type(self, reference: str) -> str | None: ...


class NoteWriter(Protocol):
    def versioned_markdown(self, reference: str) -> VersionedMarkdown | None: ...

    def put_markdown(self, reference: str, markdown: str, expected_sha256: str | None) -> None: ...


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


def writable_reference(reference: str) -> bool:
    return (
        valid_reference(reference)
        and not any(char in reference for char in "%?#")
        and not any(part.startswith(".") or part.strip() != part for part in reference.split("/"))
        and reference.split("/", 1)[0].casefold() not in {"config", "library", "plugs", "settings"}
    )


def require_plain_markdown(markdown: str) -> None:
    try:
        size = len(markdown.encode("utf-8"))
    except UnicodeEncodeError:
        raise KnowledgeBaseError("invalid_input") from None

    if size > MAX_CHANGE_BYTES or "\x00" in markdown:
        raise KnowledgeBaseError("invalid_input")

    # Ordinary notes cannot introduce or rewrite SilverBullet executable pages.
    if any(marker in markdown.casefold() for marker in ("space-lua", "space-style", "${")):
        raise KnowledgeBaseError("refused")


def body_offset(markdown: str) -> int:
    lines = markdown.splitlines(keepends=True)

    if lines and lines[0].lstrip("\ufeff").rstrip() == "---":
        offset = len(lines[0])

        for line in lines[1:]:
            offset += len(line)

            if line.rstrip() in {"---", "..."}:
                return offset

        raise KnowledgeBaseError("refused")

    return 0


def replacement(markdown: str, edit: EditNoteBody) -> NoteDelta:
    start = body_offset(markdown)

    if not edit.before:
        raise KnowledgeBaseError("invalid_input")

    offset = markdown.find(edit.before, start)

    if offset == -1 or markdown.find(edit.before, offset + 1) != -1:
        raise KnowledgeBaseError("refused")

    return NoteDelta(offset, edit.before, edit.after)


def relative_link(reference: str, media: str) -> str:
    folder = reference.split("/")[:-1]
    parts = media.split("/")
    shared = 0

    for parent, segment in zip(folder, parts[:-1], strict=False):
        if parent != segment:
            break

        shared += 1

    return quote("/".join([".."] * (len(folder) - shared) + parts[shared:]), safe="/")


class KnowledgeBaseComponentApplication:
    def __init__(self, source: NoteSource, writer: NoteWriter | None = None) -> None:
        self._source = source
        self._writer = writer
        self._markdown = MarkdownIt("commonmark", {"html": False})
        self._previews: dict[str, PendingNoteChange] = {}
        self._preview_lock = Lock()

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

    def preview(self, reference: str, change: NoteChange) -> NotePreview:
        writer = self._writer

        if writer is None or not writable_reference(reference):
            raise KnowledgeBaseError("refused")

        current = writer.versioned_markdown(reference)
        media_reference = None

        if isinstance(change, CreateNote):
            if current is not None:
                raise KnowledgeBaseError("stale")

            markdown = ""
            delta = NoteDelta(0, "", change.markdown)
        else:
            if current is None:
                raise KnowledgeBaseError("not_found")

            markdown = current.markdown
            require_plain_markdown(markdown)

            if isinstance(change, EditNoteBody):
                delta = replacement(markdown, change)
            else:
                media_reference = change.media_reference
                delta = self._link_delta(reference, markdown, media_reference)

        end = delta.offset + len(delta.removed)
        updated = markdown[: delta.offset] + delta.inserted + markdown[end:]

        require_plain_markdown(updated)

        if (current is None or body_offset(markdown) == 0) and body_offset(updated):
            raise KnowledgeBaseError("refused")

        if media_reference is not None and not self._contains_image(
            reference, updated, media_reference
        ):
            raise KnowledgeBaseError("refused")

        preview = NotePreview(
            uuid4().hex, reference, current.sha256 if current is not None else None, delta
        )

        with self._preview_lock:
            now = monotonic()
            self._previews = {
                key: item for key, item in self._previews.items() if item.expires > now
            }

            if len(self._previews) >= MAX_PREVIEWS:
                raise KnowledgeBaseError("refused")

            self._previews[preview.preview_id] = PendingNoteChange(
                preview, updated, media_reference, now + PREVIEW_SECONDS
            )

        return preview

    def apply(self, reference: str, preview_id: str) -> AppliedNoteChange:
        writer = self._writer

        if writer is None:
            raise KnowledgeBaseError("refused")

        with self._preview_lock:
            pending = self._previews.get(preview_id)

            if (
                pending is None
                or pending.preview.reference != reference
                or pending.expires <= monotonic()
            ):
                raise KnowledgeBaseError("refused")

            # A valid attempt consumes its preview, even if the outcome is uncertain.
            del self._previews[preview_id]

        if pending.media_reference is not None:
            self._require_media(pending.media_reference)

        expected = pending.preview.expected_sha256
        delta = pending.preview.delta

        if expected is not None and delta.removed == delta.inserted:
            current = writer.versioned_markdown(reference)

            if (
                current is None
                or current.sha256 != expected
                or current.markdown != pending.markdown
            ):
                raise KnowledgeBaseError("stale")

            return AppliedNoteChange(reference, current.markdown)

        writer.put_markdown(reference, pending.markdown, expected)

        try:
            markdown = self._source.read_markdown(reference)
        except KnowledgeBaseError:
            raise KnowledgeBaseError("uncertain") from None

        if markdown != pending.markdown:
            raise KnowledgeBaseError("uncertain")

        return AppliedNoteChange(reference, markdown)

    def _require_media(self, media: str) -> None:
        if not writable_reference(media) or self._source.image_type(media) is None:
            raise KnowledgeBaseError("refused")

    def _link_delta(self, reference: str, markdown: str, media: str) -> NoteDelta:
        self._require_media(media)

        if self._contains_image(reference, markdown, media):
            return NoteDelta(len(markdown), "", "")

        separator = ""

        if markdown:
            separator = "\n" if markdown.endswith("\n") else "\n\n"

        return NoteDelta(len(markdown), "", f"{separator}![]({relative_link(reference, media)})\n")

    def _contains_image(self, reference: str, markdown: str, media: str) -> bool:
        return any(
            image_reference(reference, source) == media
            for source in images(self._markdown.parse(markdown))
        )
