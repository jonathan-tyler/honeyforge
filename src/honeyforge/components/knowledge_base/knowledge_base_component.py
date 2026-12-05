from typing import Protocol

from ._core.knowledge_base_component_application import Note


class KnowledgeBaseComponent(Protocol):
    def search(self, query: str) -> tuple[str, ...]: ...

    def read(self, reference: str) -> Note: ...
