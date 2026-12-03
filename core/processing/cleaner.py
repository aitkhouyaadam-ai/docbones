"""Text cleaner applied to page text before chunking.

Cleaning steps run in a fixed order:

1. Strip headers/footers repeated on 3+ consecutive pages (multi-page only).
2. Join words split by a soft hyphen or a hard hyphen at a line end.
3. Normalise horizontal whitespace (spaces, tabs, NBSP, CR) to a single space.
4. Collapse runs of 2+ newlines to exactly one blank line.
"""

from __future__ import annotations

import re

SOFT_HYPHEN = "­"
MIN_REPEAT_PAGES = 3

_SOFT_HYPHEN_BREAK = re.compile(SOFT_HYPHEN + r"[ \t]*\r?\n[ \t]*")
_HARD_HYPHEN_BREAK = re.compile(r"(\w+)-[ \t]*\r?\n[ \t]*(\w+)")
_HORIZONTAL_WS = re.compile(r"[ \t \r]+")
_SPACE_AROUND_NEWLINE = re.compile(r" *\n *")
_MANY_NEWLINES = re.compile(r"\n{2,}")


class TextCleaner:
    """Normalise raw page text before chunking.

    Args:
        compound_words: Known hyphenated compound words (e.g. ``"well-known"``). When a
            hard-hyphen line break produces one of these, the hyphen is kept. If None,
            every hard hyphen at a line end is joined.
    """

    def __init__(self, compound_words: set[str] | None = None) -> None:
        self._compound_words = {w.lower() for w in compound_words or set()}

    def clean_pages(self, pages: list[tuple[int, str]]) -> list[tuple[int, str]]:
        """Clean (page_number, text) pairs together so repeated headers can be detected.

        Args:
            pages: Pages in document order.

        Returns:
            Cleaned pairs in the same order.
        """
        stripped = self._strip_repeated_headers_footers(pages)
        return [(number, self.clean(text)) for number, text in stripped]

    def clean(self, text: str) -> str:
        """Clean a single text string (no header/footer detection).

        Args:
            text: Raw text.

        Returns:
            Cleaned text, or an empty string for empty/whitespace-only input.
        """
        if not text or not text.strip():
            return ""
        text = self._join_hyphens(text)
        text = self._normalise_whitespace(text)
        return self._preserve_paragraphs(text).strip()

    def _strip_repeated_headers_footers(
        self, pages: list[tuple[int, str]]
    ) -> list[tuple[int, str]]:
        """Remove first/last lines that repeat on 3+ consecutive pages."""
        if len(pages) < MIN_REPEAT_PAGES:
            return list(pages)
        lines = [text.splitlines() for _, text in pages]
        drop_first = self._repeated_positions(lines, first=True)
        drop_last = self._repeated_positions(lines, first=False)
        result: list[tuple[int, str]] = []
        for index, (number, _) in enumerate(pages):
            page_lines = list(lines[index])
            if index in drop_last:
                page_lines = self._remove_edge_line(page_lines, first=False)
            if index in drop_first:
                page_lines = self._remove_edge_line(page_lines, first=True)
            result.append((number, "\n".join(page_lines)))
        return result

    def _repeated_positions(self, lines: list[list[str]], first: bool) -> set[int]:
        """Return page indexes whose first (or last) line repeats on 3+ consecutive pages."""
        edges = [self._edge_line(page_lines, first) for page_lines in lines]
        flagged: set[int] = set()
        start = 0
        for index in range(1, len(edges) + 1):
            same = index < len(edges) and edges[index] and edges[index] == edges[start]
            if not same:
                if edges[start] and index - start >= MIN_REPEAT_PAGES:
                    flagged.update(range(start, index))
                start = index
        return flagged

    @staticmethod
    def _edge_line(page_lines: list[str], first: bool) -> str:
        """Return the first or last non-empty line, stripped."""
        candidates = [line.strip() for line in page_lines if line.strip()]
        if not candidates:
            return ""
        return candidates[0] if first else candidates[-1]

    @staticmethod
    def _remove_edge_line(page_lines: list[str], first: bool) -> list[str]:
        """Remove the first or last non-empty line from a page."""
        indexes = [i for i, line in enumerate(page_lines) if line.strip()]
        if not indexes:
            return page_lines
        target = indexes[0] if first else indexes[-1]
        return page_lines[:target] + page_lines[target + 1 :]

    def _join_hyphens(self, text: str) -> str:
        """Join soft-hyphen and hard-hyphen line breaks into unsplit words."""
        text = _SOFT_HYPHEN_BREAK.sub("", text)
        text = text.replace(SOFT_HYPHEN, "")

        def _join(match: re.Match[str]) -> str:
            left, right = match.group(1), match.group(2)
            if f"{left}-{right}".lower() in self._compound_words:
                return f"{left}-{right}"
            return f"{left}{right}"

        return _HARD_HYPHEN_BREAK.sub(_join, text)

    @staticmethod
    def _normalise_whitespace(text: str) -> str:
        """Replace runs of spaces/tabs/NBSP/CR with a single ASCII space."""
        text = _HORIZONTAL_WS.sub(" ", text)
        return _SPACE_AROUND_NEWLINE.sub("\n", text)

    @staticmethod
    def _preserve_paragraphs(text: str) -> str:
        """Collapse 2+ consecutive newlines to exactly two newlines."""
        return _MANY_NEWLINES.sub("\n\n", text)
