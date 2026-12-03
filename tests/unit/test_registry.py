"""Unit tests for core/registry.py.

Covers register_loader, load_any dispatch, and get_registry.
"""

from __future__ import annotations

import hashlib
import mimetypes
from collections.abc import Generator
from pathlib import Path

import pytest

import core.registry as registry_module
from core.models import DocType, Document, Page
from core.registry import BaseLoader, get_registry, load_any, register_loader

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _make_document(path: Path) -> Document:
    """Return a minimal valid Document for a given path."""
    doc_id = hashlib.sha256(path.read_bytes()).hexdigest()
    return Document(
        id=doc_id,
        filename=path.name,
        doc_type=DocType.pdf,
        pages=[Page(number=1, text="hello", ocr_used=False, confidence=1.0)],
    )


# ---------------------------------------------------------------------------
# FakeLoader (module-level, reusable across tests)
# ---------------------------------------------------------------------------


class FakeLoader(BaseLoader):
    """Minimal loader that handles .fake files; returns a canned Document."""

    extensions: list[str] = [".fake"]

    def load(self, path: Path) -> Document:
        return _make_document(path)


class AnotherFakeLoader(BaseLoader):
    """A second loader for the same extension — used in conflict tests."""

    extensions: list[str] = [".fake"]

    def load(self, path: Path) -> Document:  # pragma: no cover
        return _make_document(path)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=False)
def clean_registry() -> Generator[None, None, None]:
    """Isolate tests from one another by saving and restoring _REGISTRY."""
    saved = dict(registry_module._REGISTRY)
    registry_module._REGISTRY.clear()
    yield
    registry_module._REGISTRY.clear()
    registry_module._REGISTRY.update(saved)


# ---------------------------------------------------------------------------
# register_loader decorator
# ---------------------------------------------------------------------------


class TestRegisterLoader:
    def test_register_succeeds_and_appears_in_get_registry(self, clean_registry: None) -> None:
        register_loader(FakeLoader)
        reg = get_registry()
        assert ".fake" in reg
        assert reg[".fake"] is FakeLoader

    def test_re_registering_same_class_does_not_raise(self, clean_registry: None) -> None:
        register_loader(FakeLoader)
        # Applying the decorator again with the same class must be idempotent.
        register_loader(FakeLoader)  # should not raise
        assert get_registry()[".fake"] is FakeLoader

    def test_registering_different_class_for_same_extension_raises(
        self, clean_registry: None
    ) -> None:
        register_loader(FakeLoader)
        with pytest.raises(ValueError, match=r"\.fake"):
            register_loader(AnotherFakeLoader)

    def test_extension_normalised_to_lowercase(self, clean_registry: None) -> None:
        class UpperFakeLoader(BaseLoader):
            extensions: list[str] = [".FAKE"]

            def load(self, path: Path) -> Document:  # pragma: no cover
                return _make_document(path)

        register_loader(UpperFakeLoader)
        reg = get_registry()
        # Must appear under the lowercase key, not the original uppercase one.
        assert ".fake" in reg
        assert ".FAKE" not in reg
        assert reg[".fake"] is UpperFakeLoader


# ---------------------------------------------------------------------------
# load_any dispatch
# ---------------------------------------------------------------------------


class TestLoadAny:
    def test_raises_file_not_found_when_path_missing(self, tmp_path: Path) -> None:
        missing = tmp_path / "ghost.fake"
        with pytest.raises(FileNotFoundError):
            load_any(missing)

    def test_dispatches_by_extension(self, tmp_path: Path, clean_registry: None) -> None:
        register_loader(FakeLoader)
        fake_file = tmp_path / "sample.fake"
        fake_file.write_bytes(b"content")

        doc = load_any(fake_file)
        assert doc.filename == "sample.fake"

    def test_raises_value_error_with_extension_when_no_loader(
        self, tmp_path: Path, clean_registry: None
    ) -> None:
        unknown_file = tmp_path / "data.xyz123"
        unknown_file.write_bytes(b"data")
        with pytest.raises(ValueError, match=r"\.xyz123"):
            load_any(unknown_file)

    def test_mime_type_fallback(
        self, tmp_path: Path, clean_registry: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A file with an unregistered extension falls back to MIME detection.

        We register FakeLoader under '.fake', then create a file whose extension
        is not registered but whose MIME type maps to '.fake' via monkeypatch.
        """
        register_loader(FakeLoader)

        # Create a file with a completely unknown extension.
        unknown_file = tmp_path / "invoice.weirdext"
        unknown_file.write_bytes(b"fake content")

        # Patch mimetypes so the unknown extension reports a MIME type,
        # and that MIME type resolves to the '.fake' canonical extension.
        fake_mime = "application/x-fake"

        def fake_guess_type(url: str, strict: bool = True) -> tuple[str | None, None]:
            return fake_mime, None

        def fake_guess_all_extensions(mime: str, strict: bool = True) -> list[str]:
            if mime == fake_mime:
                return [".fake"]
            return []

        monkeypatch.setattr(mimetypes, "guess_type", fake_guess_type)
        monkeypatch.setattr(mimetypes, "guess_all_extensions", fake_guess_all_extensions)

        doc = load_any(unknown_file)
        assert doc.filename == "invoice.weirdext"


# ---------------------------------------------------------------------------
# get_registry
# ---------------------------------------------------------------------------


class TestGetRegistry:
    def test_returns_dict(self, clean_registry: None) -> None:
        result = get_registry()
        assert isinstance(result, dict)

    def test_returns_copy_not_internal_reference(self, clean_registry: None) -> None:
        reg1 = get_registry()
        reg2 = get_registry()
        assert reg1 is not registry_module._REGISTRY
        assert reg1 is not reg2

    def test_modifying_returned_dict_does_not_affect_internal_registry(
        self, clean_registry: None
    ) -> None:
        register_loader(FakeLoader)
        external = get_registry()
        external[".injected"] = FakeLoader  # type: ignore[assignment]
        assert ".injected" not in registry_module._REGISTRY
