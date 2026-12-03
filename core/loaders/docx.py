"""DOCX loader using python-docx with page boundary detection and table extraction.

Logical page boundaries are identified by ``w:lastRenderedPageBreak`` elements or
explicit page-break paragraphs (``<w:br w:type="page"/>`` or ``w:pageBreakBefore``).
When no boundaries are found, the entire document is returned as a single Page.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import docx
import docx.table
import docx.text.paragraph
from docx.oxml.ns import qn

from core.exceptions import LoaderError
from core.models import DocType, Document, Page
from core.registry import BaseLoader, register_loader

HEADING_RE = re.compile(r"heading\s+(\d+)", re.IGNORECASE)
TITLE_RE = re.compile(r"^title$", re.IGNORECASE)


@register_loader
class DOCXLoader(BaseLoader):
    """Load a DOCX file using python-docx.

    Produces one Page per logical page boundary detected via
    ``w:lastRenderedPageBreak`` or explicit page-break paragraphs.
    Falls back to a single Page when no boundaries are present.
    """

    extensions = [".docx"]

    def load(self, path: Path) -> Document:
        """Load the DOCX at *path* and return a structured Document.

        Args:
            path: Path to the ``.docx`` file.

        Returns:
            Document with pages split at logical page boundaries,
            heading metadata on first heading per page, and tables
            rendered as tab/newline-separated text. Every Page has
            ``ocr_used=False`` and ``confidence=1.0``.

        Raises:
            LoaderError: If python-docx cannot open or parse the file.
        """
        raw_bytes = path.read_bytes()
        doc_id = hashlib.sha256(raw_bytes).hexdigest()

        try:
            doc = docx.Document(str(path))
        except Exception as exc:
            raise LoaderError(f"Cannot open DOCX {path}: {exc}") from exc

        pages = self._extract_pages(doc)
        return Document(
            id=doc_id,
            filename=path.name,
            doc_type=DocType.docx,
            pages=pages,
            metadata={},
        )

    def _extract_pages(self, doc: docx.Document) -> list[Page]:  # type: ignore[name-defined]
        """Split document body into Pages at logical page boundaries.

        Iterates over all block elements (paragraphs and tables) in document
        order and groups them into pages. A new page starts when a paragraph
        contains a page-break element. If no boundaries are found, all content
        becomes a single Page.

        Args:
            doc: Parsed python-docx Document object.

        Returns:
            Ordered list of Page instances (at least one).
        """
        pages: list[Page] = []
        page_number = 1
        current_blocks: list[str] = []
        current_heading_level: int | None = None

        body = doc.element.body

        for child in body:
            tag = child.tag

            if tag == qn("w:p"):
                para = docx.text.paragraph.Paragraph(child, doc)

                if self._is_page_break(para):
                    # Flush accumulated content as a completed page
                    if current_blocks or current_heading_level is not None:
                        pages.append(
                            self._make_page(page_number, current_blocks, current_heading_level)
                        )
                        page_number += 1
                        current_blocks = []
                        current_heading_level = None
                    continue

                text = para.text
                if text.strip():
                    current_blocks.append(text)

                # Track first heading on this page
                if current_heading_level is None and para.style and para.style.name:
                    level = self._get_heading_level(para.style.name)
                    if level is not None:
                        current_heading_level = level

            elif tag == qn("w:tbl"):
                table = docx.table.Table(child, doc)
                table_text = self._table_to_text(table)
                if table_text.strip():
                    current_blocks.append(table_text)

        # Flush the final page
        if current_blocks or pages:
            pages.append(self._make_page(page_number, current_blocks, current_heading_level))
        elif not pages:
            # Empty document — return one empty page
            pages.append(Page(number=1, text="", ocr_used=False, confidence=1.0))

        return pages

    def _make_page(
        self,
        number: int,
        blocks: list[str],
        heading_level: int | None,
    ) -> Page:
        """Construct a Page from accumulated text blocks.

        Args:
            number: 1-based page number.
            blocks: Text blocks (paragraphs and table renderings) for this page.
            heading_level: First heading level found on this page, or None.

        Returns:
            A Page with ocr_used=False, confidence=1.0, and optional heading
            metadata.
        """
        text = "\n".join(blocks)
        metadata: dict[str, str] = {}
        if heading_level is not None:
            metadata["heading_level"] = str(heading_level)

        return Page(
            number=number,
            text=text,
            ocr_used=False,
            confidence=1.0,
            metadata=metadata,
        )

    def _is_page_break(self, para: docx.text.paragraph.Paragraph) -> bool:
        """Return True if the paragraph signals a logical page boundary.

        A page boundary exists when the paragraph XML contains either
        ``w:lastRenderedPageBreak`` or an explicit ``<w:br w:type="page"/>``
        element.

        Args:
            para: A python-docx Paragraph object.

        Returns:
            True if the paragraph represents a page boundary.
        """
        xml = para._p.xml
        return '<w:br w:type="page"' in xml or "lastRenderedPageBreak" in xml

    def _get_heading_level(self, style_name: str) -> int | None:
        """Extract the heading level from a Word style name.

        Matches styles like ``"Heading 1"`` through ``"Heading 9"`` and
        ``"Title"`` (mapped to level 1).

        Args:
            style_name: The Word paragraph style name, e.g. ``"Heading 2"``.

        Returns:
            An integer from 1 to 9, or None if the style is not a heading.
        """
        match = HEADING_RE.search(style_name)
        if match:
            level = int(match.group(1))
            return max(1, min(9, level))
        if TITLE_RE.match(style_name):
            return 1
        return None

    def _table_to_text(self, table: docx.table.Table) -> str:
        """Render a table as tab-separated cells and newline-separated rows.

        Args:
            table: A python-docx Table object.

        Returns:
            String with cells separated by tabs and rows by newlines.
        """
        rows: list[str] = []
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            rows.append("\t".join(cells))
        return "\n".join(rows)
