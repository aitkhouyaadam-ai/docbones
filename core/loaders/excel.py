"""XLSX and CSV loaders using pandas.

Each sheet becomes one Page whose text describes the columns, the first rows and basic
statistics of the numeric columns, so tabular data can be searched like prose.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd

from core.exceptions import LoaderError
from core.models import DocType, Document, Page
from core.registry import BaseLoader, register_loader

SAMPLE_ROWS = 5


def sheet_to_text(df: pd.DataFrame, label: str) -> str:
    """Describe a DataFrame as text: columns, first rows and numeric stats.

    Args:
        df: Sheet data.
        label: Sheet name shown in the text.

    Returns:
        Text with the column list, up to 5 data rows, and min/max/mean (2 decimals)
        per numeric column. An empty sheet yields only its columns.
    """
    lines = [f"Sheet: {label}", "Columns: " + ", ".join(str(c) for c in df.columns)]
    if df.empty:
        return "\n".join(lines)
    lines.append(f"Rows: {len(df)}")
    lines.append(f"First {min(SAMPLE_ROWS, len(df))} rows:")
    for _, row in df.head(SAMPLE_ROWS).iterrows():
        lines.append(" | ".join(f"{col}: {row[col]}" for col in df.columns))
    numeric = df.select_dtypes(include="number")
    if not numeric.empty:
        lines.append("Statistics:")
        for col in numeric.columns:
            series = numeric[col].dropna()
            if not series.empty:
                lines.append(
                    f"{col}: min {series.min():.2f}, max {series.max():.2f}, "
                    f"mean {series.mean():.2f}"
                )
    return "\n".join(lines)


def _document(path: Path, doc_type: DocType, pages: list[Page]) -> Document:
    """Build a Document with a SHA-256 id."""
    return Document(
        id=hashlib.sha256(path.read_bytes()).hexdigest(),
        filename=path.name,
        doc_type=doc_type,
        pages=pages,
    )


@register_loader
class XLSXLoader(BaseLoader):
    """Load an Excel workbook: one Page per sheet, in workbook order."""

    extensions = [".xlsx"]

    def load(self, path: Path) -> Document:
        """Load every sheet of the workbook.

        Raises:
            LoaderError: Naming the file (and sheet) that could not be read.
        """
        try:
            workbook = pd.ExcelFile(path, engine="openpyxl")
        except Exception as exc:
            raise LoaderError(f"Cannot open XLSX {path}: {exc}") from exc
        pages: list[Page] = []
        for number, sheet in enumerate(workbook.sheet_names, start=1):
            try:
                df = workbook.parse(sheet)
            except Exception as exc:
                raise LoaderError(f"Cannot read sheet {sheet!r} of {path}: {exc}") from exc
            pages.append(
                Page(
                    number=number,
                    text=sheet_to_text(df, str(sheet)),
                    ocr_used=False,
                    confidence=1.0,
                    metadata={"sheet": str(sheet)},
                )
            )
        if not pages:
            raise LoaderError(f"Workbook {path} has no sheets")
        return _document(path, DocType.xlsx, pages)


@register_loader
class CSVLoader(BaseLoader):
    """Load a CSV file as a single Page."""

    extensions = [".csv"]

    def load(self, path: Path) -> Document:
        """Load the CSV file.

        Raises:
            LoaderError: If the file cannot be parsed.
        """
        try:
            df = pd.read_csv(path, sep=None, engine="python")
        except Exception as exc:
            raise LoaderError(f"Cannot read CSV {path}: {exc}") from exc
        page = Page(number=1, text=sheet_to_text(df, path.stem), ocr_used=False, confidence=1.0)
        return _document(path, DocType.csv, [page])
