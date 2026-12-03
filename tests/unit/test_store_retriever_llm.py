"""Unit tests for ChromaStore (real Chroma, fake embedder), Retriever and LLMClient."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import BaseModel

from core.exceptions import LLMOutputError
from core.llm.client import LLMClient, OllamaBackend, extract_json, select_backend
from core.models import Chunk
from core.rag.retriever import Retriever
from core.store.chroma_store import ChromaStore
from tests.fakes import FakeEmbedder, MemoryStore, ScriptedBackend

A, B = "a" * 64, "b" * 64


def chunk(doc_id: str, page: int, text: str) -> Chunk:
    return Chunk(
        doc_id=doc_id,
        page=page,
        text=text,
        metadata={"doc_id": doc_id, "page": str(page), "doc_type": "pdf"},
    )


@pytest.fixture
def chroma(tmp_path: Path) -> ChromaStore:
    return ChromaStore(FakeEmbedder(), collection_name="test", persist_path=str(tmp_path))  # type: ignore[arg-type]


# ----------------------------------------------------------------------------- Chroma store


def test_chroma_add_search_exists_delete(chroma: ChromaStore) -> None:
    chroma.add([])
    assert not chroma.exists(A)
    chroma.add([chunk(A, 1, "automatic renewal clause"), chunk(B, 2, "photosynthesis lecture")])
    assert chroma.exists(A) and chroma.exists(B)
    found = chroma.search("renewal", k=5, filter={"doc_id": A})
    assert [c.doc_id for c in found] == [A]
    assert found[0].page == 1
    chroma.delete(A)
    chroma.delete(A)  # no-op
    assert not chroma.exists(A)
    assert chroma.search("renewal", k=5, filter={"doc_id": A}) == []


def test_chroma_add_overwrites_same_doc(chroma: ChromaStore) -> None:
    chroma.add([chunk(A, 1, "old text"), chunk(A, 2, "old text two")])
    chroma.add([chunk(A, 1, "new text")])
    assert [c.text for c in chroma.search("text", k=10, filter={"doc_id": A})] == ["new text"]


def test_only_chroma_store_imports_chromadb() -> None:
    root = Path(__file__).resolve().parents[2]
    offenders = [
        p
        for p in [
            *root.glob("core/**/*.py"),
            *root.glob("api/**/*.py"),
            *root.glob("apps/**/*.py"),
            *root.glob("*.py"),
        ]
        if p.name != "chroma_store.py"
        and "import chromadb" in p.read_text(encoding="utf-8", errors="ignore")
    ]
    assert offenders == []


# ----------------------------------------------------------------------------- retriever


def test_retriever_annotates_and_filters() -> None:
    store = MemoryStore()
    store.add([chunk(A, 3, "liability without limit"), chunk(B, 1, "liability cap")])
    result = Retriever(store).retrieve("liability", k=5, filter={"doc_id": A})
    assert store.last_filter == {"doc_id": A}
    assert len(result) == 1
    assert result[0].text.endswith(f"[{A}, page 3]")


def test_retriever_returns_fewer_than_k_without_error() -> None:
    store = MemoryStore()
    store.add([chunk(A, 1, "one")])
    assert len(Retriever(store).retrieve("one", k=10)) == 1


def test_annotate_unknown_metadata() -> None:
    bare = Chunk.model_construct(id="x", doc_id=A, page=1, text="t", metadata={})
    assert Retriever._annotate(bare).text == "t [unknown, page unknown]"


def test_mmr_prefers_diverse_chunks() -> None:
    store = MemoryStore()
    store.add(
        [
            chunk(A, 1, "renewal renewal renewal term"),
            chunk(A, 2, "renewal renewal renewal term"),
            chunk(A, 3, "renewal term notice payment"),
        ]
    )
    pages = [c.page for c in Retriever(store).retrieve("renewal term", k=2)]
    assert 3 in pages


# ----------------------------------------------------------------------------- LLM client


class Answer(BaseModel):
    answer: str
    source_page: int


def test_complete_json_first_try() -> None:
    backend = ScriptedBackend('```json\n{"answer": "yes", "source_page": 2}\n```')
    result = LLMClient(backend).complete_json("q", Answer)
    assert result == Answer(answer="yes", source_page=2)
    assert len(backend.prompts) == 1


def test_complete_json_retries_once_with_error() -> None:
    backend = ScriptedBackend("not json", '{"answer": "ok", "source_page": 1}')
    assert LLMClient(backend).complete_json("q", Answer).answer == "ok"
    assert "previous answer was invalid" in backend.prompts[1]


def test_complete_json_fails_after_two_bad_answers() -> None:
    backend = ScriptedBackend('{"answer": 1}', "nope")
    with pytest.raises(LLMOutputError):
        LLMClient(backend).complete_json("q", Answer)


def test_extract_json_ignores_chatter() -> None:
    assert extract_json('Sure! {"a": {"b": 1}} hope it helps') == '{"a": {"b": 1}}'


def test_backend_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_BACKEND", "ollama")
    assert isinstance(select_backend(), OllamaBackend)


def test_ollama_errors_become_runtime_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:9")
    with pytest.raises(RuntimeError, match="ollama"):
        OllamaBackend().complete("hi")


def test_no_other_module_calls_llm_sdks() -> None:
    root = Path(__file__).resolve().parents[2]
    offenders = [
        p
        for p in [*root.glob("core/**/*.py"), *root.glob("api/**/*.py"), *root.glob("*.py")]
        if p.name != "client.py"
        and any(
            s in p.read_text(encoding="utf-8")
            for s in ("import boto3", "bedrock-runtime", "/api/chat")
        )
    ]
    assert offenders == []


def test_openai_backend_calls_chat_completions(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.llm import client as llm

    monkeypatch.setenv("LLM_BACKEND", "openai")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("HF_TOKEN", "test-token")
    seen: dict = {}

    class FakeResponse:
        status_code = 200

        def raise_for_status(self) -> None: ...

        def json(self) -> dict:
            return {"choices": [{"message": {"content": '{"answer": "ok", "source_page": 1}'}}]}

    def fake_post(url: str, json: dict, headers: dict, timeout: float) -> FakeResponse:
        seen.update(url=url, model=json["model"], auth=headers["Authorization"])
        return FakeResponse()

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    backend = select_backend()
    assert backend.name == "openai"
    assert LLMClient(backend).complete_json("q", Answer).answer == "ok"
    assert seen["url"] == "https://router.huggingface.co/v1/chat/completions"
    assert seen["auth"] == "Bearer test-token"


def test_openai_backend_needs_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_BACKEND", "openai")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("HF_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        select_backend()


def test_unknown_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_BACKEND", "nope")
    with pytest.raises(RuntimeError, match="Unknown LLM_BACKEND"):
        select_backend()
