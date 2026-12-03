from __future__ import annotations

import mimetypes
from abc import ABC, abstractmethod
from pathlib import Path

from core.models import Document

# Registry dict: lowercase extension (e.g. ".pdf") → loader class
_REGISTRY: dict[str, type[BaseLoader]] = {}


class BaseLoader(ABC):
    """Abstract base for all file loaders.

    Subclasses must set the class attribute ``extensions`` to a list of
    dot-prefixed lowercase extensions (e.g. ``[".pdf"]``).
    """

    extensions: list[str]

    @abstractmethod
    def load(self, path: Path) -> Document:
        """Load the file at *path* and return a Document.

        Args:
            path: Absolute or relative path to the file.

        Returns:
            A fully populated Document instance.
        """
        ...


def register_loader(cls: type[BaseLoader]) -> type[BaseLoader]:
    """Decorator that registers a BaseLoader subclass for each of its extensions.

    Each extension in ``cls.extensions`` is normalised to lowercase and stored
    in the global registry.  Raises ``ValueError`` if any extension is already
    registered by a different class (prevents silent overwrites).

    Args:
        cls: A BaseLoader subclass with a non-empty ``extensions`` list.

    Returns:
        *cls* unchanged (decorator pattern).

    Raises:
        ValueError: If an extension is already registered by a different class.
    """
    for ext in cls.extensions:
        key = ext.lower()
        if key in _REGISTRY and _REGISTRY[key] is not cls:
            raise ValueError(
                f"Extension {key!r} is already registered by "
                f"{_REGISTRY[key].__name__!r}; cannot re-register with {cls.__name__!r}"
            )
        _REGISTRY[key] = cls
    return cls


def load_any(path: Path) -> Document:
    """Select and invoke the appropriate loader for the file at *path*.

    Selection order:

    1. Lowercase file extension matched against the registry.
    2. If no extension match, detect MIME type from file content and match
       against canonical extensions for that MIME type.

    Args:
        path: Path to the file to load.

    Returns:
        A Document produced by the matching loader.

    Raises:
        FileNotFoundError: If *path* does not exist.
        ValueError: If no registered loader matches the extension or MIME type.
    """
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")

    ext = path.suffix.lower()
    if ext in _REGISTRY:
        return _REGISTRY[ext]().load(path)

    # MIME type fallback
    mime_type, _ = mimetypes.guess_type(str(path))
    if mime_type:
        # Try all extensions for this MIME type and find a registered one
        for candidate_ext in mimetypes.guess_all_extensions(mime_type):
            if candidate_ext.lower() in _REGISTRY:
                return _REGISTRY[candidate_ext.lower()]().load(path)

    detected_mime = mime_type or "unknown"
    raise ValueError(f"No loader registered for extension {ext!r} or MIME type {detected_mime!r}")


def get_registry() -> dict[str, type[BaseLoader]]:
    """Return a copy of the current registry (for inspection/testing).

    Returns:
        A shallow copy of the extension→loader mapping.
    """
    return dict(_REGISTRY)
