from ._core.knowledge_base_component_application import KnowledgeBaseComponentApplication
from ._infrastructure.silverbullet import SilverBulletNoteSource
from .knowledge_base_component import KnowledgeBaseComponent


def create_silverbullet_knowledge_base_component(
    space_url: str, reader_token: str
) -> KnowledgeBaseComponent:
    return KnowledgeBaseComponentApplication(SilverBulletNoteSource(space_url, reader_token))
