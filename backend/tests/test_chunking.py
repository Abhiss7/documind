import pytest

from app.services.chunking import Page, chunk_pages, extract_pages
from app.services.retrieval import rrf_merge


def test_chunks_overlap_and_stay_on_one_page():
    pages = [Page(1, " ".join(f"w{i}" for i in range(500))), Page(2, "short page")]
    chunks = chunk_pages(pages, size=200, overlap=50)

    page1 = [c for c in chunks if c.page == 1]
    assert len(page1) == 3
    assert page1[0].content.split()[-50:] == page1[1].content.split()[:50]
    assert chunks[-1].page == 2 and chunks[-1].content == "short page"
    assert [c.index for c in chunks] == list(range(len(chunks)))


def test_empty_pages_are_skipped():
    assert chunk_pages([Page(1, "   \n ")], size=100, overlap=10) == []


def test_invalid_overlap_rejected():
    with pytest.raises(ValueError):
        chunk_pages([Page(1, "a b c")], size=10, overlap=10)


def test_hyphenated_line_breaks_are_joined():
    chunks = chunk_pages([Page(1, "retrieval aug-\nmented generation")], 50, 5)
    assert chunks[0].content == "retrieval augmented generation"


def test_text_extraction_and_unsupported_type():
    assert extract_pages("notes.md", b"# Hello")[0].text == "# Hello"
    with pytest.raises(ValueError):
        extract_pages("image.png", b"...")


def test_rrf_rewards_chunks_found_by_both_retrievers():
    scores = rrf_merge([[1, 2, 3], [3, 4]])
    assert max(scores, key=scores.get) == 3
