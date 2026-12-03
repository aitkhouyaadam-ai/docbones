"""Split cleaned page text into overlapping, page-bounded chunks.

A "token" is a whitespace-separated word. Chunks never cross page boundaries, so every
chunk carries exactly one page number for citations.
"""

from __future__ import annotations

import re
import uuid

from core.models import Chunk, Page

_ATX_HEADING = re.compile(r"^#{1,6}\s+\S")
_SETEXT_UNDERLINE = re.compile(r"^(=+|-+)\s*$")
MAX_CHUNK_CHARS = 10_000


class TextChunker:
    """Split cleaned page text into overlapping chunks.

    Args:
        max_words: Maximum words per chunk (default 600).
        overlap_words: Words repeated from the previous chunk (default 100).
    """

    MAX_WORDS: int = 600
    OVERLAP_WORDS: int = 100

    def __init__(self, max_words: int = MAX_WORDS, overlap_words: int = OVERLAP_WORDS) -> None:
        if overlap_words >= max_words:
            raise ValueError("overlap_words must be smaller than max_words")
        self.max_words = max_words
        self.overlap_words = overlap_words

    def chunk(self, doc_id: str, doc_type: str, pages: list[Page]) -> list[Chunk]:
        """Chunk every page in order.

        Args:
            doc_id: Parent document id.
            doc_type: Document format, stored in chunk metadata.
            pages: Cleaned pages.

        Returns:
            Chunks for all pages; ``[]`` if every page is empty.
        """
        chunks: list[Chunk] = []
        for page in sorted(pages, key=lambda p: p.number):
            chunks.extend(self._split_page(doc_id, doc_type, page))
        return chunks

    def _split_page(self, doc_id: str, doc_type: str, page: Page) -> list[Chunk]:
        """Split one page into chunks, starting a new chunk at every heading."""
        chunks: list[Chunk] = []
        for section in self._sections(page.text):
            for words in self._windows(section):
                chunks.append(self._make_chunk(doc_id, doc_type, page.number, words))
        return chunks

    def _sections(self, text: str) -> list[list[str]]:
        """Group the page's words into sections that start at headings."""
        sections: list[list[str]] = [[]]
        lines = text.splitlines()
        for index, line in enumerate(lines):
            next_line = lines[index + 1] if index + 1 < len(lines) else ""
            if self._is_heading(line, next_line) and sections[-1]:
                sections.append([])
            sections[-1].extend(self._words(line))
        return [section for section in sections if section]

    def _windows(self, words: list[str]) -> list[list[str]]:
        """Cut a word list into windows of max_words with overlap_words of overlap."""
        if len(words) <= self.max_words:
            return [words]
        step = self.max_words - self.overlap_words
        windows = []
        for start in range(0, len(words), step):
            windows.append(words[start : start + self.max_words])
            if start + self.max_words >= len(words):
                break
        return windows

    def _is_heading(self, line: str, next_line: str = "") -> bool:
        """Return True if line is an ATX heading or is underlined Setext-style."""
        if _ATX_HEADING.match(line.strip()):
            return True
        return bool(line.strip()) and bool(_SETEXT_UNDERLINE.match(next_line.strip()))

    @staticmethod
    def _words(text: str) -> list[str]:
        """Tokenize text into words (split on whitespace)."""
        return text.split()

    @staticmethod
    def _make_chunk(doc_id: str, doc_type: str, page: int, words: list[str]) -> Chunk:
        """Build a Chunk with provenance metadata."""
        text = " ".join(words)[:MAX_CHUNK_CHARS]
        return Chunk(
            id=str(uuid.uuid4()),
            doc_id=doc_id,
            page=page,
            text=text,
            metadata={"doc_id": doc_id, "page": str(page), "doc_type": str(doc_type)},
        )
