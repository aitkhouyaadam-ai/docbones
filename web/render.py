"""HTML rendering of DocBones results, shared by the web UI (no Gradio dependency).

Copied from ui_gradio.py so the serverless deployment renders exactly the same cards.
"""

from __future__ import annotations

import base64
import html
from functools import lru_cache
from pathlib import Path
from typing import Any

import fitz  # PyMuPDF, only used to draw page thumbnails

from core.cloud import ROOT
from core.engine import Engine
from core.packs import PackConfig, TaskConfig

ALLOWED_TYPES = [".pdf", ".docx", ".xlsx", ".csv"]
MAX_FILE_SIZE = "50mb"
SAMPLES_DIR = ROOT / "data" / "samples"
SAMPLES = {
    "Scanned contract": "sample_scanned.pdf",
    "Biology lecture": "lecture_photosynthesis.pdf",
    "Lecture (Word)": "lecture_photosynthesis.docx",
    "Sales workbook": "sales.xlsx",
    "Invoice": "invoice.pdf",
}
RISK_LABELS = {"low": "Safe 🕯️", "medium": "Haunted 👻", "high": "Deadly 💀"}
RISK_ORDER = ["high", "medium", "low"]
COSTUME_COLORS = {"legal": "#FF7A1A", "academic": "#A98BFF", "invoice": "#8BE08F"}
FALLBACK_COLORS = ["#FFB86B", "#D18BFF", "#6BD3FF"]
TITLE_KEYS = ("title", "question", "point", "clause_type")
PROSE_KEYS = ("answer", "explanation", "why_it_matters", "one_liner", "abstract")
HIDDEN_KEYS = {"source_page", "risk_level", "options", "correct_answer", "is_correct", "text"}
TAG_KEYS = ("clause_type", "type", "difficulty")

FONTS = (
    "https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,500;"
    "12..96,800&family=Atkinson+Hyperlegible:ital,wght@0,400;0,700;1,400&display=swap"
)

CSS = f"""
@import url('{FONTS}');
:root {{
  --film: #17142A; --lightbox: #221D3D; --lightbox-2: #2C2650; --rule: #3E3570;
  --bone: #F4EEE6; --bone-dim: #B7ABD6; --safe: #8BE08F; --haunted: #FFB84D; --deadly: #FF5A4E;
  --pumpkin: #FF7A1A; --witch: #6B2FD6; --costume: #FF7A1A;
}}
body, .gradio-container {{ color: var(--bone); background: radial-gradient(1200px 420px at 50% -120px,
  rgba(107, 47, 214, .35), transparent 70%), var(--film) !important; }}
.gradio-container {{ max-width: 1240px !important; font-family: 'Atkinson Hyperlegible', sans-serif; }}
.db-head {{ display: flex; align-items: flex-end; justify-content: space-between; gap: 24px;
  flex-wrap: wrap; padding: 18px 4px 18px; }}
.db-mark {{ font-family: 'Bricolage Grotesque', sans-serif; font-weight: 800; font-size: 3.4rem;
  line-height: .9; letter-spacing: -0.04em; color: var(--bone); margin: 0; }}
.db-mark span {{ color: var(--pumpkin); }}
.db-brand {{ display: flex; align-items: center; gap: 14px; }}
.db-brand svg {{ width: 58px; height: 58px; flex: 0 0 auto; }}
.db-bar {{ height: 6px; background: var(--witch); position: relative; margin: 0 0 14px; border-radius: 3px; }}
.db-bar::after {{ content: ''; position: absolute; left: 0; top: 6px; width: 30%; height: 6px;
  background: var(--pumpkin); border-radius: 0 0 3px 3px; }}
.db-tag {{ color: var(--bone-dim); margin: 8px 0 0; font-size: 1.05rem; }}
.db-steps {{ display: flex; gap: 18px; margin: 0; padding: 0; list-style: none; color: var(--bone-dim); }}
.db-steps li {{ display: flex; gap: 8px; align-items: center; }}
.db-steps b {{ display: inline-grid; place-items: center; width: 24px; height: 24px; border-radius: 50%;
  border: 1px solid var(--pumpkin); color: var(--pumpkin); font-size: .8rem; }}
.db-h2 {{ font-family: 'Bricolage Grotesque', sans-serif; font-weight: 500; font-size: 1.35rem;
  color: var(--bone); margin: 6px 0 2px; }}
.db-hint {{ color: var(--bone-dim); margin: 0 0 6px; font-size: .95rem; }}
.db-doc {{ background: var(--lightbox); border: 1px solid var(--rule); border-radius: 14px; padding: 16px; }}
.db-doc h3 {{ margin: 0; font-size: 1.1rem; color: var(--bone); word-break: break-all; }}
.db-facts {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin: 12px 0; }}
.db-fact {{ background: var(--film); border-radius: 10px; padding: 8px 10px; }}
.db-fact strong {{ display: block; font-family: 'Bricolage Grotesque', sans-serif; font-size: 1.4rem;
  color: var(--bone); }}
.db-fact span {{ color: var(--bone-dim); font-size: .8rem; }}
.db-film {{ display: flex; gap: 8px; overflow-x: auto; padding: 10px; background: #110E20;
  border-radius: 10px; box-shadow: inset 0 0 28px rgba(107, 47, 214, .35); }}
.db-film figure {{ margin: 0; flex: 0 0 auto; text-align: center; color: var(--bone-dim); font-size: .75rem; }}
.db-film img {{ height: 128px; border-radius: 4px; display: block; margin-bottom: 4px;
  filter: invert(1) sepia(1) hue-rotate(215deg) saturate(2.2) brightness(.9) contrast(1.2); opacity: .95; }}
.db-film .db-sheet {{ height: 128px; width: 96px; border-radius: 4px; background: var(--lightbox-2);
  display: grid; place-items: center; padding: 6px; font-size: .7rem; color: var(--bone-dim); }}
.db-meter {{ height: 6px; background: var(--film); border-radius: 3px; overflow: hidden; margin-top: 4px; }}
.db-meter i {{ display: block; height: 100%; background: var(--pumpkin); }}
.db-id {{ color: var(--bone-dim); font-size: .8rem; margin-top: 10px; }}
.db-empty {{ border: 1px dashed var(--rule); border-radius: 14px; padding: 22px; color: var(--bone-dim); }}
.db-costume {{ border-left: 4px solid var(--costume); padding: 2px 0 2px 14px; margin: 6px 0 10px; }}
.db-costume h3 {{ font-family: 'Bricolage Grotesque', sans-serif; font-weight: 800; font-size: 1.6rem;
  color: var(--costume); margin: 0; }}
.db-costume p {{ color: var(--bone-dim); margin: 2px 0 0; }}
.db-result {{ border-top: 3px solid var(--costume); background: var(--lightbox); border-radius: 0 0 14px 14px;
  padding: 16px 18px; color: var(--bone); }}
.db-result h4 {{ font-family: 'Bricolage Grotesque', sans-serif; font-weight: 500; font-size: 1.15rem;
  margin: 14px 0 8px; color: var(--bone); }}
.db-result .db-time {{ color: var(--bone-dim); font-size: .85rem; margin: 0 0 6px; }}
.db-tally {{ display: flex; height: 10px; border-radius: 5px; overflow: hidden; margin: 8px 0 4px; }}
.db-tally i {{ display: block; }}
.db-legend {{ display: flex; gap: 14px; color: var(--bone-dim); font-size: .85rem; flex-wrap: wrap; }}
.db-card {{ background: var(--lightbox-2); border-radius: 10px; padding: 12px 14px; margin: 8px 0; }}
.db-card-head {{ display: flex; justify-content: space-between; align-items: baseline; gap: 12px; }}
.db-card-head h5 {{ margin: 0; font-size: 1.02rem; color: var(--bone); font-weight: 700; }}
.db-card p {{ margin: 6px 0 0; color: var(--bone); line-height: 1.5; }}
.db-card blockquote {{ margin: 8px 0 0; padding: 6px 12px; border-left: 2px solid var(--rule);
  color: var(--bone-dim); font-style: italic; }}
.db-page {{ flex: 0 0 auto; font-size: .8rem; color: var(--film); background: var(--bone-dim);
  border-radius: 999px; padding: 1px 9px; font-weight: 700; }}
.db-badges {{ display: flex; gap: 6px; flex-wrap: wrap; margin-top: 6px; }}
.db-badge {{ font-size: .8rem; border-radius: 999px; padding: 2px 10px; font-weight: 700;
  background: var(--film); color: var(--bone-dim); }}
.db-badge.high, .db-badge.false {{ background: rgba(224, 82, 74, .18); color: #FFB3AD; }}
.db-badge.medium {{ background: rgba(233, 180, 76, .18); color: #FFDB94; }}
.db-badge.low, .db-badge.true {{ background: rgba(127, 200, 160, .18); color: #BDF0D3; }}
.db-options {{ list-style: none; padding: 0; margin: 8px 0 0; display: grid; gap: 4px; }}
.db-options li {{ padding: 4px 10px; border-radius: 6px; background: var(--film); color: var(--bone-dim); }}
.db-options li.correct {{ color: var(--bone); outline: 1px solid var(--safe); }}
.db-kv {{ margin: 4px 0; color: var(--bone-dim); }} .db-kv b {{ color: var(--bone); font-weight: 700; }}
.db-disclaimer {{ color: var(--haunted); margin-top: 14px; font-size: .9rem; }}
.db-error {{ border-top-color: var(--deadly); }}
.db-reading {{ position: relative; overflow: hidden; height: 120px; display: grid; place-items: center;
  background: #110E20; border-radius: 10px; color: var(--bone-dim); text-align: center; }}
.db-reading::after {{ content: ''; position: absolute; left: 0; right: 0; height: 36px; top: -36px;
  background: linear-gradient(to bottom, transparent, var(--costume), transparent); opacity: .35;
  animation: db-scan 2.4s linear infinite; }}
@keyframes db-scan {{ to {{ top: 120px; }} }}
@media (prefers-reduced-motion: reduce) {{ .db-reading::after {{ animation: none; display: none; }} }}
.db-cites {{ display: flex; gap: 6px; flex-wrap: wrap; margin-top: 8px; }}
[role=tab] {{ color: var(--bone-dim) !important; font-size: 1rem !important; }}
[role=tab].selected {{ color: var(--pumpkin) !important; border-color: var(--pumpkin) !important; }}
[role=tab].selected::after {{ background: var(--pumpkin) !important; }}
button:focus-visible, input:focus-visible, textarea:focus-visible {{ outline: 2px solid var(--pumpkin) !important;
  outline-offset: 2px; }}
@media (max-width: 720px) {{ .db-mark {{ font-size: 2.6rem; }} .db-facts {{ grid-template-columns: 1fr 1fr; }} }}
"""


# ----------------------------------------------------------------------------- rendering


def risk_label(value: Any) -> Any:
    """Map a risk level to its spooky display label; unknown values pass through."""
    return RISK_LABELS.get(value.lower(), value) if isinstance(value, str) else value


def costume_color(pack_name: str, index: int = 0) -> str:
    """Display colour of a costume."""
    return COSTUME_COLORS.get(pack_name, FALLBACK_COLORS[index % len(FALLBACK_COLORS)])


def _esc(value: Any) -> str:
    return html.escape(str(value))


def _human(key: str) -> str:
    return key.replace("_", " ").capitalize()


def render_result(response: dict[str, Any], elapsed: float | None = None) -> str:
    """Render a task response as HTML (display only; the JSON is unchanged)."""
    result = response.get("result", {}) or {}
    parts = []
    if elapsed is not None:
        parts.append(f"<p class='db-time'>Answered in {elapsed:.0f} s</p>")
    for key, value in result.items():
        parts.append(_render_field(key, value))
    if response.get("disclaimer"):
        parts.append(f"<p class='db-disclaimer'>{_esc(response['disclaimer'])}</p>")
    return f"<div class='db-result'>{''.join(parts) or '<p>Nothing was found.</p>'}</div>"


def _render_field(key: str, value: Any) -> str:
    """Render one top-level field of a result."""
    if isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
        return f"<h4>{_esc(_human(key))} ({len(value)})</h4>{_tally(value)}" + "".join(
            _render_item(v) for v in value
        )
    if isinstance(value, list):
        if not value:
            return f"<h4>{_esc(_human(key))}</h4><p class='db-kv'>None found.</p>"
        chips = "".join(f"<span class='db-badge'>{_esc(v)}</span>" for v in value)
        return f"<h4>{_esc(_human(key))}</h4><div class='db-badges'>{chips}</div>"
    if key == "title":
        return f"<h4 style='font-size:1.5rem'>{_esc(value)}</h4>"
    if key == "source_page":
        return f"<p class='db-kv'><span class='db-page'>page {_esc(value)}</span></p>"
    if key in PROSE_KEYS:
        return f"<p class='db-kv'><b>{_esc(_human(key))}</b></p><p>{_esc(value)}</p>"
    return f"<p class='db-kv'><b>{_esc(_human(key))}:</b> {_esc(value)}</p>"


def _tally(items: list[dict[str, Any]]) -> str:
    """A proportional bar of risk levels when the items carry one."""
    levels = [str(i.get("risk_level", "")).lower() for i in items if "risk_level" in i]
    if not levels:
        return ""
    counts = {level: levels.count(level) for level in RISK_ORDER}
    colors = {"high": "var(--deadly)", "medium": "var(--haunted)", "low": "var(--safe)"}
    bar = "".join(
        f"<i style='flex:{n};background:{colors[lvl]}'></i>" for lvl, n in counts.items() if n
    )
    legend = "".join(f"<span>{RISK_LABELS[lvl]} {n}</span>" for lvl, n in counts.items() if n)
    return f"<div class='db-tally'>{bar}</div><div class='db-legend'>{legend}</div>"


def _render_item(item: dict[str, Any]) -> str:
    """One card per list item, driven by well-known field names."""
    title_key = next((k for k in TITLE_KEYS if k in item), None)
    title = (
        _human(str(item[title_key])) if title_key == "clause_type" else item.get(title_key, "Item")
    )
    page = (
        f"<span class='db-page'>page {_esc(item['source_page'])}</span>"
        if "source_page" in item
        else ""
    )
    body = [
        f"<div class='db-card-head'><h5>{_esc(title)}</h5>{page}</div>",
        _badges(item, title_key),
    ]
    if item.get("text"):
        body.append(f"<blockquote>{_esc(item['text'])}</blockquote>")
    if isinstance(item.get("options"), list):
        correct = item.get("correct_answer")
        body.append(
            "<ul class='db-options'>"
            + "".join(
                f"<li class='{'correct' if o == correct else ''}'>{'✓ ' if o == correct else ''}{_esc(o)}</li>"
                for o in item["options"]
            )
            + "</ul>"
        )
    for key, value in item.items():
        if key in HIDDEN_KEYS or key == title_key or key in TAG_KEYS:
            continue
        if key in PROSE_KEYS:
            body.append(f"<p>{_esc(value)}</p>")
        else:
            body.append(f"<p class='db-kv'><b>{_esc(_human(key))}:</b> {_esc(value)}</p>")
    return f"<div class='db-card'>{''.join(body)}</div>"


def _badges(item: dict[str, Any], title_key: str | None) -> str:
    """Risk, verdict and tag badges for one item."""
    badges = []
    if "risk_level" in item:
        level = str(item["risk_level"]).lower()
        badges.append(f"<span class='db-badge {_esc(level)}'>{_esc(risk_label(level))}</span>")
    if isinstance(item.get("is_correct"), bool):
        ok = item["is_correct"]
        text = "Confirmed by the text" if ok else "Not supported by the text"
        badges.append(f"<span class='db-badge {str(ok).lower()}'>{text}</span>")
    for key in TAG_KEYS:
        if key in item and key != title_key:
            badges.append(f"<span class='db-badge'>{_esc(_human(str(item[key])))}</span>")
    return f"<div class='db-badges'>{''.join(badges)}</div>" if badges else ""


def reading_card(pack: PackConfig, task: TaskConfig) -> str:
    """Shown while the LLM works."""
    return (
        "<div class='db-result'><div class='db-reading'><div>"
        f"<p><b>{_esc(pack.display_name)}</b> is summoning {_esc(task.id.replace('_', ' '))}…</p>"
        "<p class='db-hint'>The spirits are reading the pages: this takes a few seconds.</p>"
        "</div></div></div>"
    )


def error_card(title: str, detail: str) -> str:
    return f"<div class='db-result db-error'><h4>{_esc(title)}</h4><p>{_esc(detail)}</p></div>"


# ----------------------------------------------------------------------------- document card


@lru_cache(maxsize=32)
def page_thumbnails(path: str, limit: int = 8) -> tuple[str, ...]:
    """Small PNG data URIs of the first pages of a PDF (empty for other formats)."""
    if not path.lower().endswith(".pdf"):
        return ()
    thumbs = []
    with fitz.open(path) as pdf:
        for page in list(pdf)[:limit]:
            png = page.get_pixmap(matrix=fitz.Matrix(0.32, 0.32)).tobytes("png")
            thumbs.append("data:image/png;base64," + base64.b64encode(png).decode())
    return tuple(thumbs)


def document_card(path: Path, info: dict[str, Any]) -> str:
    """X-ray style summary of an ingested document."""
    thumbs = page_thumbnails(str(path))
    pages = info.get("pages") or len(thumbs) or "?"
    frames = (
        "".join(
            f"<figure><img src='{src}' alt='Page {i}'>page {i}</figure>"
            for i, src in enumerate(thumbs, 1)
        )
        or f"<figure><div class='db-sheet'>{_esc(path.suffix.upper().strip('.'))} file</div></figure>"
    )
    ocr = info.get("min_ocr_confidence")
    ocr_fact = (
        f"<strong>{ocr:.0%}</strong><span>OCR confidence on {info['ocr_pages']} scanned page(s)</span>"
        f"<div class='db-meter'><i style='width:{ocr:.0%}'></i></div>"
        if isinstance(ocr, float)
        else (
            f"<strong>AI OCR</strong><span>{_esc(info.get('ocr_pages', '?'))} scanned page(s) "
            "read by a vision model</span>"
        )
        if info.get("ocr_pages")
        else "<strong>Text</strong><span>No OCR needed</span>"
    )
    return (
        f"<div class='db-doc'><h3>{_esc(path.name)}</h3>"
        "<div class='db-facts'>"
        f"<div class='db-fact'><strong>{_esc(pages)}</strong><span>page(s)</span></div>"
        f"<div class='db-fact'><strong>{_esc(info.get('chunks', '?'))}</strong><span>indexed passages</span></div>"
        f"<div class='db-fact'>{ocr_fact}</div></div>"
        f"<div class='db-film'>{frames}</div>"
        f"<p class='db-id' title='{_esc(info.get('doc_id', ''))}'>doc_id {_esc(str(info.get('doc_id', ''))[:16])}…</p>"
        "</div>"
    )


EMPTY_DOC = (
    "<div class='db-empty'>No document summoned yet. Drop a file above or pick a sample; "
    "it appears here as an X-ray, page by page.</div>"
)


def ingest_file(engine: Engine, file: Any) -> tuple[str, str]:
    """Ingest an uploaded or sample file; return (doc_id, document card HTML)."""
    if file is None:
        return "", EMPTY_DOC
    path = Path(file if isinstance(file, str) else file.name)
    if path.suffix.lower() not in ALLOWED_TYPES:
        return "", error_card(
            "This file type is not supported", "Use a PDF, DOCX, XLSX or CSV file."
        )
    try:
        doc_id = engine.ingest(path)
    except Exception as exc:
        return "", error_card(f"Could not read {path.name}", str(exc))
    info = engine.get_document(doc_id) or {"doc_id": doc_id}
    return doc_id, document_card(path, info)



SKULL_SVG = (
    "<svg viewBox='0 0 64 64' role='img' aria-label='DocBones skull'>"
    "<g stroke='#F4EEE6' stroke-width='5' stroke-linecap='round'>"
    "<line x1='8' y1='50' x2='56' y2='58'/><line x1='8' y1='58' x2='56' y2='50'/></g>"
    "<path d='M32 4C18 4 9 13 9 26c0 7 3 12 8 15v7c0 2 2 4 4 4h22c2 0 4-2 4-4v-7c5-3 8-8 8-15"
    "C55 13 46 4 32 4z' fill='#F4EEE6'/>"
    "<ellipse cx='22.5' cy='27' rx='6' ry='7' fill='#17142A'/>"
    "<ellipse cx='41.5' cy='27' rx='6' ry='7' fill='#17142A'/>"
    "<circle cx='22.5' cy='28' r='2.4' fill='#FF7A1A'/><circle cx='41.5' cy='28' r='2.4' fill='#FF7A1A'/>"
    "<path d='M32 34l-3.5 6h7z' fill='#17142A'/>"
    "<g stroke='#17142A' stroke-width='2'><line x1='26' y1='46' x2='26' y2='52'/>"
    "<line x1='32' y1='46' x2='32' y2='52'/><line x1='38' y1='46' x2='38' y2='52'/></g></svg>"
)


def _header() -> str:
    steps = ["Summon a document", "Pick a costume", "Run a task"]
    items = "".join(f"<li><b>{i}</b>{s}</li>" for i, s in enumerate(steps, 1))
    return (
        f"<header class='db-head'><div class='db-brand'>{SKULL_SVG}<div>"
        "<h1 class='db-mark'>Doc<span>Bones</span></h1>"
        "<p class='db-tag'>The engine is the skeleton. Your app is the costume.</p></div></div>"
        f"<ol class='db-steps'>{items}</ol></header><div class='db-bar'></div>"
    )


