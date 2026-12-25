"""Wires the services together, the way the C2 Service Deployment diagram does."""
import re

from .chatbot_db import ChatbotDB
from .embedding_service import EmbeddingService
from .ingestion_service import IngestionService
from .llm_gateway import LLMGateway
from .query_service import QueryService
from .settings import ROOT, VAR
from .vector_db import VectorDB


class Assistant:
    def __init__(self, config, storage=VAR):
        """`storage` is a folder, or None to keep everything in memory (used by the evaluations)."""
        self.config = config
        embedding_service = EmbeddingService(config)
        if storage:
            storage.mkdir(exist_ok=True)
            # One index file per embedding model: a new model gets a new index, and going back is instant.
            index_name = "ops_kb__" + re.sub(r"[^a-z0-9]+", "-", embedding_service.model.lower()) + ".sqlite"
        self.vector_db = VectorDB(storage / index_name if storage else ":memory:", embedding_service.model)
        self.chatbot_db = ChatbotDB(storage / "chatbot.sqlite" if storage else ":memory:")
        self.llm_gateway = LLMGateway(config)
        self.ingestion_service = IngestionService(config, embedding_service, self.vector_db)
        self.query_service = QueryService(config, embedding_service, self.vector_db, self.chatbot_db, self.llm_gateway)

    def sync_policies(self):
        return self.ingestion_service.sync(ROOT / "data" / "policies")
