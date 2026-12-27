"""Hybrid retrieval: pgvector similarity + Postgres full-text search, merged with
Reciprocal Rank Fusion (RRF)."""

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Chunk, Document
from app.services.llm import get_llm

RRF_K = 60


@dataclass
class RetrievedChunk:
    chunk_id: int
    document_id: int
    filename: str
    page: int
    content: str
    score: float


def _base_query(owner_id: int, document_ids: list[int] | None):
    q = (
        select(Chunk.id)
        .join(Document, Document.id == Chunk.document_id)
        .where(Document.owner_id == owner_id, Document.status == "ready")
    )
    if document_ids:
        q = q.where(Document.id.in_(document_ids))
    return q


def rrf_merge(rankings: list[list[int]], k: int = RRF_K) -> dict[int, float]:
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, chunk_id in enumerate(ranking, start=1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (k + rank)
    return scores


def hybrid_search(
    db: Session,
    owner_id: int,
    query: str,
    top_k: int,
    document_ids: list[int] | None = None,
) -> list[RetrievedChunk]:
    candidates = top_k * 4
    query_vec = get_llm().embed([query], task="query")[0]

    vector_ids = list(
        db.scalars(
            _base_query(owner_id, document_ids)
            .order_by(Chunk.embedding.cosine_distance(query_vec))
            .limit(candidates)
        )
    )

    tsquery = func.websearch_to_tsquery("english", query)
    keyword_ids = list(
        db.scalars(
            _base_query(owner_id, document_ids)
            .where(Chunk.tsv.op("@@")(tsquery))
            .order_by(func.ts_rank_cd(Chunk.tsv, tsquery).desc())
            .limit(candidates)
        )
    )

    scores = rrf_merge([vector_ids, keyword_ids])
    best = sorted(scores, key=scores.get, reverse=True)[:top_k]
    if not best:
        return []

    rows = db.execute(
        select(Chunk, Document.filename)
        .join(Document, Document.id == Chunk.document_id)
        .where(Chunk.id.in_(best))
    ).all()
    by_id = {chunk.id: (chunk, filename) for chunk, filename in rows}
    return [
        RetrievedChunk(
            chunk_id=cid,
            document_id=by_id[cid][0].document_id,
            filename=by_id[cid][1],
            page=by_id[cid][0].page,
            content=by_id[cid][0].content,
            score=scores[cid],
        )
        for cid in best
    ]
