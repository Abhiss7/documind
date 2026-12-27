"""LLM provider abstraction.

GeminiProvider is used in production. FakeProvider is deterministic and needs no
network, so the whole pipeline can be tested and run offline.
"""

import hashlib
import math
import re
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal, Protocol

from app.config import get_settings

TaskType = Literal["document", "query"]


@dataclass
class ChatTurn:
    role: Literal["user", "assistant"]
    content: str


class LLMProvider(Protocol):
    def embed(self, texts: list[str], task: TaskType) -> list[list[float]]: ...

    def complete(self, system: str, turns: list[ChatTurn]) -> str: ...

    def stream(self, system: str, turns: list[ChatTurn]) -> Iterator[str]: ...


def _normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


class GeminiProvider:
    EMBED_BATCH = 100

    def __init__(self, api_key: str, chat_model: str, embedding_model: str, dim: int):
        from google import genai

        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is not set")
        self._client = genai.Client(api_key=api_key)
        self._chat_model = chat_model
        self._embedding_model = embedding_model
        self._dim = dim

    def embed(self, texts: list[str], task: TaskType) -> list[list[float]]:
        from google.genai import types

        task_type = "RETRIEVAL_DOCUMENT" if task == "document" else "RETRIEVAL_QUERY"
        vectors: list[list[float]] = []
        for i in range(0, len(texts), self.EMBED_BATCH):
            batch = texts[i : i + self.EMBED_BATCH]
            result = self._client.models.embed_content(
                model=self._embedding_model,
                contents=batch,
                config=types.EmbedContentConfig(
                    task_type=task_type, output_dimensionality=self._dim
                ),
            )
            # Truncated Gemini embeddings must be re-normalised for cosine search
            vectors.extend(_normalize(list(e.values)) for e in result.embeddings)
        return vectors

    def _contents(self, turns: list[ChatTurn]):
        from google.genai import types

        return [
            types.Content(
                role="user" if t.role == "user" else "model",
                parts=[types.Part(text=t.content)],
            )
            for t in turns
        ]

    def _config(self, system: str):
        from google.genai import types

        return types.GenerateContentConfig(system_instruction=system, temperature=0.2)

    def complete(self, system: str, turns: list[ChatTurn]) -> str:
        response = self._client.models.generate_content(
            model=self._chat_model, contents=self._contents(turns), config=self._config(system)
        )
        return (response.text or "").strip()

    def stream(self, system: str, turns: list[ChatTurn]) -> Iterator[str]:
        for chunk in self._client.models.generate_content_stream(
            model=self._chat_model, contents=self._contents(turns), config=self._config(system)
        ):
            if chunk.text:
                yield chunk.text


_WORD = re.compile(r"[a-z0-9]+")


class FakeProvider:
    """Hashing bag-of-words embeddings and an extractive 'answer'.

    Good enough for retrieval to behave sensibly in tests without an API key.
    """

    def __init__(self, dim: int):
        self._dim = dim

    def embed(self, texts: list[str], task: TaskType) -> list[list[float]]:
        out = []
        for text in texts:
            vec = [0.0] * self._dim
            for word in _WORD.findall(text.lower()):
                h = int(hashlib.md5(word.encode()).hexdigest(), 16)
                vec[h % self._dim] += 1.0
            out.append(_normalize(vec))
        return out

    def complete(self, system: str, turns: list[ChatTurn]) -> str:
        return turns[-1].content

    def stream(self, system: str, turns: list[ChatTurn]) -> Iterator[str]:
        answer = "Based on the documents [1]: " + turns[-1].content.split("\n")[-1][:200]
        for word in answer.split(" "):
            yield word + " "


@lru_cache
def get_llm() -> LLMProvider:
    s = get_settings()
    if s.llm_provider == "fake":
        return FakeProvider(s.embedding_dim)
    return GeminiProvider(
        s.gemini_api_key, s.gemini_chat_model, s.gemini_embedding_model, s.embedding_dim
    )
