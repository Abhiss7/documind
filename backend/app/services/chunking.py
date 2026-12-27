import io
import re
from dataclasses import dataclass

from pypdf import PdfReader

SUPPORTED_EXTENSIONS = {".pdf", ".txt", ".md"}


@dataclass
class Page:
    number: int  # 1-based
    text: str


@dataclass
class TextChunk:
    index: int
    page: int
    content: str


def extract_pages(filename: str, data: bytes) -> list[Page]:
    name = filename.lower()
    if name.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(data))
        return [Page(i + 1, page.extract_text() or "") for i, page in enumerate(reader.pages)]
    if name.endswith((".txt", ".md")):
        return [Page(1, data.decode("utf-8", errors="replace"))]
    raise ValueError(f"Unsupported file type: {filename}")


def _clean(text: str) -> str:
    text = text.replace("\x00", " ")
    # Re-join words hyphenated across line breaks, then collapse whitespace
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    return re.sub(r"\s+", " ", text).strip()


def chunk_pages(pages: list[Page], size: int, overlap: int) -> list[TextChunk]:
    """Split each page into overlapping word windows.

    Chunks never cross a page boundary, so every citation points to one exact page.
    """
    if overlap >= size:
        raise ValueError("overlap must be smaller than size")
    chunks: list[TextChunk] = []
    step = size - overlap
    for page in pages:
        words = _clean(page.text).split(" ")
        if words == [""]:
            continue
        for start in range(0, len(words), step):
            window = words[start : start + size]
            chunks.append(TextChunk(len(chunks), page.number, " ".join(window)))
            if start + size >= len(words):
                break
    return chunks
