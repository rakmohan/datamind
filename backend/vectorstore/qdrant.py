"""
Qdrant adapter for DataMind.

Stores and searches field business definitions for RAG (Retrieval-Augmented
Generation) in the EnrichGraph.

Collection: datamind_definitions
    vector:  FastEmbed(field_name + semantic_type + business_definition)
    payload:
        field_id, table_id, schema_id, connector_id
        field_name, table_name, schema_name, database_name
        semantic_type
        tech_definition       (carried as context — not embedded)
        business_definition
        definition_source
        accepted_at

The vector is built from a composite text string so similarity search
captures semantic overlap across name, type, and definition.

Usage:
    adapter = QdrantAdapter.from_config()
    await adapter.ensure_collection()
    await adapter.upsert_definition(...)
    results = await adapter.search_similar(...)
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from config import get_settings
from logger import get_logger

logger = get_logger(__name__)

# ── Optional imports ──────────────────────────────────────────────────────────
# qdrant-client and fastembed are only required when the adapter is actually used.
try:
    from qdrant_client import QdrantClient
    from qdrant_client.http import models as qmodels
    _HAS_QDRANT = True
except ImportError:
    _HAS_QDRANT = False

try:
    from fastembed import TextEmbedding
    _HAS_FASTEMBED = True
except ImportError:
    _HAS_FASTEMBED = False

try:
    from openai import AsyncOpenAI
    _HAS_OPENAI = True
except ImportError:
    _HAS_OPENAI = False


# ── Result type ───────────────────────────────────────────────────────────────

@dataclass
class DefinitionSearchResult:
    field_id: str
    field_name: str
    table_name: str
    schema_name: str
    database_name: str
    semantic_type: str | None
    tech_definition: str | None
    business_definition: str
    definition_source: str
    score: float
    accepted_at: str | None = None


# ── Adapter ───────────────────────────────────────────────────────────────────

class QdrantAdapter:
    """
    Async wrapper around the synchronous Qdrant client.

    The Qdrant client is sync; we wrap blocking calls in asyncio.to_thread()
    so the interface is fully async without a separate event loop.
    """

    VECTOR_SIZE_MAP: dict[str, int] = {
        "BAAI/bge-small-en-v1.5": 384,
        "BAAI/bge-base-en-v1.5":  768,
        "BAAI/bge-large-en-v1.5": 1024,
        "text-embedding-3-small":  1536,
        "text-embedding-3-large":  3072,
    }

    def __init__(
        self,
        host: str = "localhost",
        port: int = 6333,
        collection: str = "datamind_definitions",
        embedding_provider: str = "fastembed",
        embedding_model: str = "BAAI/bge-small-en-v1.5",
        openai_api_key: str = "",
    ) -> None:
        if not _HAS_QDRANT:
            raise ImportError(
                "qdrant-client is required. Install with: pip install qdrant-client"
            )

        self._host = host
        self._port = port
        self._collection = collection
        self._embedding_provider = embedding_provider
        self._embedding_model = embedding_model
        self._openai_api_key = openai_api_key

        self._client: Any | None = None
        self._embedder: Any | None = None

    # ── Factory ───────────────────────────────────────────────────────────────

    @classmethod
    def from_config(cls) -> QdrantAdapter:
        settings = get_settings()
        return cls(
            host=settings.qdrant_host,
            port=settings.qdrant_port,
            collection=settings.qdrant_collection,
            embedding_provider=settings.embedding_provider,
            embedding_model=settings.embedding_model,
            openai_api_key=settings.openai_api_key,
        )

    # ── Internal helpers ──────────────────────────────────────────────────────

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = QdrantClient(host=self._host, port=self._port)
            logger.info(
                "qdrant client initialised",
                host=self._host,
                port=self._port,
                collection=self._collection,
            )
        return self._client

    def _get_vector_size(self) -> int:
        return self.VECTOR_SIZE_MAP.get(self._embedding_model, 384)

    def _build_text(
        self,
        field_name: str,
        semantic_type: str | None,
        business_definition: str,
    ) -> str:
        """Composite text used to generate the embedding vector."""
        parts = [field_name]
        if semantic_type:
            parts.append(semantic_type)
        parts.append(business_definition)
        return " | ".join(parts)

    async def _embed(self, text: str) -> list[float]:
        """Return embedding vector for a text string."""
        if self._embedding_provider == "fastembed":
            return await self._embed_fastembed(text)
        if self._embedding_provider == "openai":
            return await self._embed_openai(text)
        raise ValueError(f"Unknown embedding_provider: {self._embedding_provider!r}")

    async def _embed_fastembed(self, text: str) -> list[float]:
        if not _HAS_FASTEMBED:
            raise ImportError("fastembed is required. Install with: pip install fastembed")

        def _sync() -> list[float]:
            if self._embedder is None:
                self._embedder = TextEmbedding(model_name=self._embedding_model)
            vectors = list(self._embedder.embed([text]))
            return vectors[0].tolist()

        return await asyncio.to_thread(_sync)

    async def _embed_openai(self, text: str) -> list[float]:
        if not _HAS_OPENAI:
            raise ImportError("openai is required. Install with: pip install openai")
        client = AsyncOpenAI(api_key=self._openai_api_key)
        response = await client.embeddings.create(input=text, model=self._embedding_model)
        return response.data[0].embedding

    # ── Collection management ─────────────────────────────────────────────────

    async def ensure_collection(self) -> None:
        """Create the collection if it does not exist."""
        def _sync() -> None:
            client = self._get_client()
            existing = [c.name for c in client.get_collections().collections]
            if self._collection not in existing:
                client.create_collection(
                    collection_name=self._collection,
                    vectors_config=qmodels.VectorParams(
                        size=self._get_vector_size(),
                        distance=qmodels.Distance.COSINE,
                    ),
                )
                logger.info(
                    "qdrant collection created",
                    collection=self._collection,
                    vector_size=self._get_vector_size(),
                )
            else:
                logger.debug("qdrant collection already exists", collection=self._collection)

        await asyncio.to_thread(_sync)

    # ── Write ─────────────────────────────────────────────────────────────────

    async def upsert_definition(
        self,
        field_id: str,
        field_name: str,
        table_name: str,
        schema_name: str,
        database_name: str,
        connector_id: str,
        semantic_type: str | None,
        tech_definition: str | None,
        business_definition: str,
        definition_source: str,
        table_id: str = "",
        schema_id: str = "",
    ) -> None:
        """
        Embed and upsert a field definition into Qdrant.
        Uses field_id as the point ID (deterministic — safe to call multiple times).
        """
        text = self._build_text(field_name, semantic_type, business_definition)
        vector = await self._embed(text)

        payload = {
            "field_id": field_id,
            "table_id": table_id,
            "schema_id": schema_id,
            "connector_id": connector_id,
            "field_name": field_name,
            "table_name": table_name,
            "schema_name": schema_name,
            "database_name": database_name,
            "semantic_type": semantic_type,
            "tech_definition": tech_definition,
            "business_definition": business_definition,
            "definition_source": definition_source,
            "accepted_at": datetime.now(timezone.utc).isoformat(),
        }

        def _sync() -> None:
            client = self._get_client()
            client.upsert(
                collection_name=self._collection,
                points=[
                    qmodels.PointStruct(
                        id=_uuid_to_int(field_id),
                        vector=vector,
                        payload=payload,
                    )
                ],
            )

        await asyncio.to_thread(_sync)
        logger.info(
            "qdrant definition upserted",
            field_id=field_id,
            field_name=field_name,
            source=definition_source,
        )

    # ── Search ────────────────────────────────────────────────────────────────

    async def search_similar(
        self,
        field_name: str,
        semantic_type: str | None = None,
        business_definition: str = "",
        top_k: int = 5,
        score_threshold: float = 0.5,
    ) -> list[DefinitionSearchResult]:
        """
        Semantic search for the most similar field definitions.
        Used by RAGLookupNode to provide context for LLM definition generation.
        """
        text = self._build_text(field_name, semantic_type, business_definition)
        vector = await self._embed(text)

        def _sync() -> list[DefinitionSearchResult]:
            client = self._get_client()
            response = client.query_points(
                collection_name=self._collection,
                query=vector,
                limit=top_k,
                score_threshold=score_threshold,
                with_payload=True,
            )
            results = []
            for hit in response.points:
                p = hit.payload or {}
                results.append(
                    DefinitionSearchResult(
                        field_id=p.get("field_id", ""),
                        field_name=p.get("field_name", ""),
                        table_name=p.get("table_name", ""),
                        schema_name=p.get("schema_name", ""),
                        database_name=p.get("database_name", ""),
                        semantic_type=p.get("semantic_type"),
                        tech_definition=p.get("tech_definition"),
                        business_definition=p.get("business_definition", ""),
                        definition_source=p.get("definition_source", ""),
                        score=hit.score,
                        accepted_at=p.get("accepted_at"),
                    )
                )
            return results

        results = await asyncio.to_thread(_sync)
        logger.debug(
            "qdrant search_similar",
            field_name=field_name,
            top_k=top_k,
            hits=len(results),
        )
        return results

    # ── Delete ────────────────────────────────────────────────────────────────

    async def delete_definition(self, field_id: str) -> None:
        """Remove a field's definition from the vector store."""
        def _sync() -> None:
            client = self._get_client()
            client.delete(
                collection_name=self._collection,
                points_selector=qmodels.PointIdsList(
                    points=[_uuid_to_int(field_id)]
                ),
            )

        await asyncio.to_thread(_sync)
        logger.info("qdrant definition deleted", field_id=field_id)

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def close(self) -> None:
        if self._client is not None:
            await asyncio.to_thread(self._client.close)
            self._client = None
            logger.info("qdrant client closed")


# ── Helpers ───────────────────────────────────────────────────────────────────

def _uuid_to_int(uuid_str: str) -> int:
    """
    Convert a UUID string to an integer for use as a Qdrant point ID.
    Qdrant accepts either unsigned 64-bit ints or UUID strings.
    We use the integer form for deterministic upserts.
    """
    import uuid as _uuid_mod
    return _uuid_mod.UUID(uuid_str).int & 0xFFFFFFFFFFFFFFFF
