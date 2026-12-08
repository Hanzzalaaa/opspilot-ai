"""Qdrant: one collection per knowledge base. Chunks carry a `ref` (a job id, a product document id) to filter on."""

import uuid
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, FieldCondition, Filter, FilterSelector, MatchValue, PointStruct, VectorParams


def chunks(text: str, size: int = 700, overlap: int = 100) -> list[str]:
    """Paragraphs packed into pieces of about `size` characters; a long paragraph is cut with an overlap."""
    out: list[str] = []
    piece = ""
    for para in [p.strip() for p in text.replace("\r", "").split("\n\n") if p.strip()]:
        while len(para) > size:
            out.append(para[:size])
            para = para[size - overlap :]
        if len(piece) + len(para) + 2 > size and piece:
            out.append(piece)
            piece = ""
        piece = f"{piece}\n\n{para}" if piece else para
    if piece:
        out.append(piece)
    return out


class Vectors:
    def __init__(self, url: str, llm: Any) -> None:
        self.client = QdrantClient(url=url) if url else QdrantClient(":memory:")
        self.llm = llm
        self.name = "qdrant" if url else "qdrant (in process)"

    def _ensure(self, collection: str) -> None:
        if not self.client.collection_exists(collection):
            self.client.create_collection(
                collection, vectors_config=VectorParams(size=self.llm.dims, distance=Distance.COSINE)
            )

    def index(self, collection: str, ref: str, text: str, title: str = "") -> int:
        """Replace everything stored under `ref` with this text. Returns the number of chunks."""
        self._ensure(collection)
        match = Filter(must=[FieldCondition(key="ref", match=MatchValue(value=ref))])
        self.client.delete(collection, points_selector=FilterSelector(filter=match))
        parts = chunks(text)
        if not parts:
            return 0
        vectors = self.llm.embed(parts)
        self.client.upsert(
            collection,
            points=[
                PointStruct(id=str(uuid.uuid4()), vector=v, payload={"ref": ref, "title": title, "text": part, "n": i})
                for i, (part, v) in enumerate(zip(parts, vectors, strict=True))
            ],
        )
        return len(parts)

    def search(self, collection: str, query: str, ref: str | None = None, limit: int = 4) -> list[dict[str, Any]]:
        if not self.client.collection_exists(collection):
            return []
        only = Filter(must=[FieldCondition(key="ref", match=MatchValue(value=ref))]) if ref else None
        hits = self.client.query_points(
            collection, query=self.llm.embed([query])[0], query_filter=only, limit=limit, with_payload=True
        ).points
        return [{"score": round(h.score, 4), **(h.payload or {})} for h in hits]

    def check(self) -> str:
        return f"{len(self.client.get_collections().collections)} collections"
