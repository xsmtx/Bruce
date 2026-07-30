"""ChromaDB wrapper for semantic memory search.

Embeddings are generated locally through Ollama (e.g. `nomic-embed-text`) so
memory search never touches the network, matching the "local unless
absolutely necessary" requirement.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import chromadb
import ollama
from chromadb import Documents, EmbeddingFunction, Embeddings


class OllamaEmbeddingFunction(EmbeddingFunction):
    def __init__(self, base_url: str, model: str) -> None:
        self._client = ollama.Client(host=base_url)
        self._model = model

    def __call__(self, input: Documents) -> Embeddings:  # noqa: A002 - chromadb's protocol name
        result = self._client.embed(model=self._model, input=list(input))
        return result["embeddings"]


class VectorStore:
    def __init__(
        self, chroma_path: Path, collection_name: str, embedding_base_url: str, embedding_model: str
    ) -> None:
        self._client = chromadb.PersistentClient(path=str(chroma_path))
        self._embedding_fn = OllamaEmbeddingFunction(embedding_base_url, embedding_model)
        self._collection = self._client.get_or_create_collection(
            name=collection_name, embedding_function=self._embedding_fn
        )

    def add(self, vector_id: str, text: str, metadata: dict[str, Any]) -> None:
        self._collection.add(ids=[vector_id], documents=[text], metadatas=[metadata])

    def upsert(self, vector_id: str, text: str, metadata: dict[str, Any]) -> None:
        """Like `add`, but replaces an existing entry with the same ID instead
        of raising — `add` raises `ValueError` on a duplicate ID (verified
        against the installed chromadb version, not assumed)."""
        self._collection.upsert(ids=[vector_id], documents=[text], metadatas=[metadata])

    def query(self, text: str, n_results: int = 6) -> list[dict[str, Any]]:
        if self._collection.count() == 0:
            return []
        n_results = min(n_results, self._collection.count())
        result = self._collection.query(
            query_texts=[text], n_results=n_results, include=["documents", "metadatas", "distances"]
        )
        hits: list[dict[str, Any]] = []
        documents = result.get("documents") or [[]]
        metadatas = result.get("metadatas") or [[]]
        ids = result.get("ids") or [[]]
        distances = result.get("distances") or [[]]
        for doc, meta, vid, dist in zip(
            documents[0], metadatas[0], ids[0], distances[0], strict=True
        ):
            hits.append({"id": vid, "text": doc, "metadata": meta, "distance": dist})
        return hits

    def delete(self, vector_id: str) -> None:
        self._collection.delete(ids=[vector_id])

    def delete_where(self, metadata_filter: dict[str, Any]) -> None:
        self._collection.delete(where=metadata_filter)
