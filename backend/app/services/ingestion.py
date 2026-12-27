import logging

from app.config import get_settings
from app.db import SessionLocal
from app.models import Chunk, Document
from app.services.chunking import chunk_pages, extract_pages
from app.services.llm import get_llm

log = logging.getLogger(__name__)


def process_document(document_id: int, filename: str, data: bytes) -> None:
    """Extract, chunk, embed and store a document. Runs as a background task."""
    settings = get_settings()
    db = SessionLocal()
    try:
        doc = db.get(Document, document_id)
        if doc is None:
            return
        try:
            pages = extract_pages(filename, data)
            chunks = chunk_pages(pages, settings.chunk_size_words, settings.chunk_overlap_words)
            if not chunks:
                raise ValueError("No extractable text found (scanned PDFs are not supported yet)")

            vectors = get_llm().embed([c.content for c in chunks], task="document")
            db.add_all(
                Chunk(
                    document_id=doc.id,
                    chunk_index=c.index,
                    page=c.page,
                    content=c.content,
                    embedding=v,
                )
                for c, v in zip(chunks, vectors, strict=True)
            )
            doc.page_count = len(pages)
            doc.chunk_count = len(chunks)
            doc.status = "ready"
            db.commit()
        except Exception as exc:  # report the failure on the document itself
            db.rollback()
            log.exception("Ingestion failed for document %s", document_id)
            doc = db.get(Document, document_id)
            if doc is not None:
                doc.status = "failed"
                doc.error = str(exc)[:500]
                db.commit()
    finally:
        db.close()
