from app.services.llm import ChatTurn
from app.services.retrieval import RetrievedChunk

ANSWER_SYSTEM_PROMPT = """You are DocuMind, an assistant that answers questions using only the
user's documents.

Rules:
- Use only the numbered context passages below. Do not use outside knowledge.
- Cite every factual sentence with the passage number in square brackets, e.g. [2] or [1][3].
- If the passages do not contain the answer, say you could not find it in the documents.
- Be concise. Use short paragraphs or bullet points where they help.

Context passages:
{context}
"""

REWRITE_SYSTEM_PROMPT = """Rewrite the user's latest message as a standalone search query that can
be understood without the conversation. Keep names, numbers and technical terms. Return only the
query, nothing else."""

HISTORY_TURNS = 6


def build_context(chunks: list[RetrievedChunk]) -> str:
    return "\n\n".join(
        f"[{i}] (source: {c.filename}, page {c.page})\n{c.content}"
        for i, c in enumerate(chunks, start=1)
    )


def answer_system_prompt(chunks: list[RetrievedChunk]) -> str:
    context = build_context(chunks) if chunks else "(no relevant passages found)"
    return ANSWER_SYSTEM_PROMPT.format(context=context)


def rewrite_turns(history: list[ChatTurn], question: str) -> list[ChatTurn]:
    transcript = "\n".join(f"{t.role}: {t.content}" for t in history[-HISTORY_TURNS:])
    return [ChatTurn("user", f"Conversation:\n{transcript}\n\nLatest message: {question}")]


def citations_for(chunks: list[RetrievedChunk]) -> list[dict]:
    return [
        {
            "ref": i,
            "chunk_id": c.chunk_id,
            "document_id": c.document_id,
            "filename": c.filename,
            "page": c.page,
            "snippet": c.content[:300],
        }
        for i, c in enumerate(chunks, start=1)
    ]
