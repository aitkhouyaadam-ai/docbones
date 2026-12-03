"""Create the sample documents used by the tests and the demo.

Usage:
    uv run python scripts/create_samples.py

All content is invented for this project and free to reuse.
"""

from __future__ import annotations

import io
import random
from pathlib import Path

import fitz  # PyMuPDF
import pandas as pd
from docx import Document as DocxDocument
from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).resolve().parent.parent / "data" / "samples"
FONT_CANDIDATES = [
    r"C:\Windows\Fonts\times.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    "/Library/Fonts/Times New Roman.ttf",
]

CONTRACT_PAGES = [
    """SERVICE AGREEMENT

This Service Agreement is made on 3 March 2025 between Nightshade Analytics Ltd
("the Provider") and Hollow Pines Retail SAS ("the Client").

1. Services
The Provider will supply data analysis services and a monthly sales report
as described in Annex A.

2. Fees and payment terms
The Client shall pay a fixed fee of EUR 4,500 per month. Invoices are due
within 15 days of issue. Late payments bear interest of 2% per month and
the Provider may suspend the services until all invoices are paid.""",
    """3. Term and automatic renewal
This Agreement starts on 1 April 2025 for an initial term of 24 months. It
renews automatically for successive periods of 24 months unless the Client
gives written notice at least 180 days before the end of the current term.

4. Termination
The Provider may terminate this Agreement at any time, for any reason, with
7 days written notice. The Client may terminate only for material breach by
the Provider that remains uncured for 90 days.

5. Limitation of liability
The Client shall be liable for all direct and indirect damages, losses and
costs, without any limit, arising from its use of the services.
The Provider's total liability shall not exceed one month of fees.""",
    """6. Confidentiality
Each party shall keep confidential all information received from the other
party and shall not disclose it to any third party during the term of this
Agreement and for 3 years after its end.

7. Non-compete
During the term and for 5 years after its end, the Client shall not hire any
employee of the Provider nor work with any competing analytics provider
anywhere in the world.

8. Governing law and jurisdiction
This Agreement is governed by the laws of France. Any dispute shall be
submitted to the exclusive jurisdiction of the courts of Paris.

Signed for the Provider: M. Grave        Signed for the Client: L. Moon""",
]

LECTURE_PAGES = [
    """Introduction to Photosynthesis - Lecture 3

1. What is photosynthesis?
Photosynthesis is the process by which plants, algae and some bacteria convert
light energy into chemical energy. It takes place mainly in the chloroplasts of
leaf cells. The overall equation is: 6 CO2 + 6 H2O + light -> C6H12O6 + 6 O2.
The oxygen released by photosynthesis comes from the splitting of water
molecules, not from carbon dioxide.

2. Chlorophyll
Chlorophyll is the green pigment that absorbs light. It absorbs mostly blue and
red light and reflects green light, which is why leaves look green.""",
    """3. The light-dependent reactions
The light-dependent reactions happen in the thylakoid membranes. Light energy
splits water (photolysis), releasing oxygen, protons and electrons. The energy
is stored in two carrier molecules: ATP and NADPH.

4. The Calvin cycle
The Calvin cycle (light-independent reactions) takes place in the stroma. The
enzyme RuBisCO fixes carbon dioxide onto ribulose bisphosphate (RuBP). Using the
ATP and NADPH from the light reactions, the cycle produces glyceraldehyde
3-phosphate (G3P), which the plant uses to build glucose.""",
    """5. Limiting factors
The rate of photosynthesis is limited by light intensity, carbon dioxide
concentration and temperature. Above about 40 degrees Celsius, enzymes such as
RuBisCO are denatured and the rate drops sharply.

6. C4 and CAM plants
C4 plants such as maize first fix CO2 into a four-carbon compound, which reduces
photorespiration in hot climates. CAM plants such as cacti open their stomata at
night to save water.

Key terms: chloroplast, thylakoid, stroma, ATP, NADPH, RuBisCO, Calvin cycle.""",
]

INVOICE_TEXT = """INVOICE No. INV-2025-0457

Vendor: Pumpkin Patch Supplies SARL, 12 rue des Lanternes, 75011 Paris
Bill to: Hollow Pines Retail SAS, 8 avenue du Brouillard, 69002 Lyon
Invoice date: 31 October 2025          Due date: 30 November 2025

Description                      Quantity    Unit price (EUR)    Total (EUR)
Carved pumpkin lanterns               40               12.50          500.00
Fog machine rental (1 week)            2               85.00          170.00
Bat garland, 5 m                      25                6.00          150.00
Delivery and installation              1              120.00          120.00

Subtotal                                                              940.00
VAT 20%                                                               188.00
Total due                                                    EUR    1,128.00

Payment by bank transfer within 30 days. Late payment penalty: 3 times the legal
interest rate."""


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Return the first available TrueType font."""
    for candidate in FONT_CANDIDATES:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def _scan_image(text: str, seed: int) -> bytes:
    """Render text as a slightly tilted, noisy grayscale 'scan' (JPEG bytes)."""
    rng = random.Random(seed)
    width, height = 1700, 2200  # about A4 at 200 dpi
    image = Image.new("L", (width, height), 245)
    draw = ImageDraw.Draw(image)
    font = _font(34)
    y = 150
    for line in text.splitlines():
        draw.text((140, y), line, fill=25, font=font)
        y += 52
    for _ in range(1500):
        x, yy = rng.randrange(width), rng.randrange(height)
        draw.point((x, yy), fill=rng.randrange(150, 220))
    image = image.rotate(rng.uniform(-0.8, 0.8), fillcolor=245).filter(
        ImageFilter.GaussianBlur(0.6)
    )
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=70)
    return buffer.getvalue()


def write_scanned_pdf(path: Path, pages: list[str]) -> None:
    """Write a PDF whose pages are images only (no text layer), like a scanner output."""
    pdf = fitz.open()
    for index, text in enumerate(pages):
        page = pdf.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=_scan_image(text, seed=index))
    pdf.save(str(path))
    pdf.close()


def write_text_pdf(path: Path, pages: list[str]) -> None:
    """Write a normal PDF with a text layer, one string per page."""
    pdf = fitz.open()
    for text in pages:
        page = pdf.new_page(width=595, height=842)
        page.insert_textbox(fitz.Rect(56, 56, 540, 800), text, fontsize=10.5, fontname="helv")
    pdf.save(str(path))
    pdf.close()


def write_docx(path: Path) -> None:
    """Write the lecture as a Word file with headings and a table, one page per section."""
    doc = DocxDocument()
    doc.add_heading("Introduction to Photosynthesis - Lecture 3", level=0)
    for index, page_text in enumerate(LECTURE_PAGES):
        if index:
            doc.add_page_break()
        for line in page_text.splitlines()[1 if index == 0 else 0 :]:
            if line[:2].rstrip(".").isdigit():
                doc.add_heading(line, level=1)
            elif line.strip():
                doc.add_paragraph(line)
    table = doc.add_table(rows=1, cols=3)
    table.rows[0].cells[0].text, table.rows[0].cells[1].text, table.rows[0].cells[2].text = (
        "Stage",
        "Location",
        "Products",
    )
    for row in [
        ("Light reactions", "Thylakoid", "ATP, NADPH, O2"),
        ("Calvin cycle", "Stroma", "G3P"),
    ]:
        cells = table.add_row().cells
        for cell, value in zip(cells, row, strict=True):
            cell.text = value
    doc.save(str(path))


def sales_frames() -> dict[str, pd.DataFrame]:
    """Invented monthly sales data for two shops."""
    months = ["2025-07", "2025-08", "2025-09", "2025-10", "2025-11", "2025-12"]
    return {
        "Paris": pd.DataFrame(
            {
                "month": months,
                "units": [320, 290, 410, 980, 450, 520],
                "revenue_eur": [6400, 5800, 8200, 19600, 9000, 10400],
            }
        ),
        "Lyon": pd.DataFrame(
            {
                "month": months,
                "units": [210, 180, 260, 640, 300, 330],
                "revenue_eur": [4200, 3600, 5200, 12800, 6000, 6600],
            }
        ),
    }


def main() -> None:
    """Create every sample file."""
    OUT.mkdir(parents=True, exist_ok=True)
    write_scanned_pdf(OUT / "sample_scanned.pdf", CONTRACT_PAGES)
    write_text_pdf(OUT / "contract.pdf", CONTRACT_PAGES)
    write_text_pdf(OUT / "lecture_photosynthesis.pdf", LECTURE_PAGES)
    write_text_pdf(OUT / "invoice.pdf", [INVOICE_TEXT])
    write_docx(OUT / "lecture_photosynthesis.docx")
    frames = sales_frames()
    with pd.ExcelWriter(OUT / "sales.xlsx", engine="openpyxl") as writer:
        for sheet, df in frames.items():
            df.to_excel(writer, sheet_name=sheet, index=False)
    frames["Paris"].to_csv(OUT / "sales_paris.csv", index=False)
    for path in sorted(OUT.iterdir()):
        print(f"{path.name:32} {path.stat().st_size:>9} bytes")


if __name__ == "__main__":
    main()
