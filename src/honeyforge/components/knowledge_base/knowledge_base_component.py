from typing import Protocol

from ._core.knowledge_base_component_application import (
    AppliedNoteChange,
    Note,
    NoteChange,
    NotePreview,
)


class KnowledgeBaseComponent(Protocol):
    def search(self, query: str) -> tuple[str, ...]: ...

    def read(self, reference: str) -> Note: ...

    def preview(self, reference: str, change: NoteChange) -> NotePreview: ...

    def apply(self, reference: str, preview_id: str) -> AppliedNoteChange: ...
