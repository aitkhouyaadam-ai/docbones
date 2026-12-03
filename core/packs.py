"""App Pack loader: discovers apps/*/app.yaml, validates it, and wires every task into
the HTTP API, the MCP server and the Gradio UI. Contains no domain logic.
"""

from __future__ import annotations

import importlib.util
import logging
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any

import yaml
from pydantic import BaseModel, ConfigDict

from core.exceptions import UnknownTaskError

if TYPE_CHECKING:
    from fastapi import FastAPI

    from core.engine import Engine

logger = logging.getLogger(__name__)

REQUIRED_PACK_FIELDS = ("name", "display_name", "description", "tasks")
REQUIRED_TASK_FIELDS = ("id", "prompt", "output", "retrieval")
MIN_K, MAX_K = 1, 50


class TaskConfig(BaseModel):
    """Runtime representation of one task from app.yaml."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: str
    prompt_path: Path
    output_class: type[BaseModel]
    retrieval_k: int
    retrieval_filter: dict[str, Any] | None = None
    python_check_fn: Callable[[Any], None] | None = None

    @property
    def prompt_template(self) -> str:
        """The prompt file's content."""
        return self.prompt_path.read_text(encoding="utf-8")


class PackConfig(BaseModel):
    """Runtime representation of one App Pack."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    name: str
    display_name: str
    description: str
    disclaimer: str | None = None
    tasks: list[TaskConfig]

    def task(self, task_id: str) -> TaskConfig:
        """Return the task with this id, or raise ValueError."""
        for task in self.tasks:
            if task.id == task_id:
                return task
        raise UnknownTaskError(f"Unknown task {task_id!r} in pack {self.name!r}")


def load_packs(apps_dir: Path) -> dict[str, PackConfig]:
    """Discover and validate every App Pack under apps_dir.

    Returns:
        Packs keyed by name; ``{}`` (with a warning) if none are found.

    Raises:
        ValueError: Naming the offending pack, field, file or class.
    """
    manifests = sorted(Path(apps_dir).glob("*/app.yaml"))
    if not manifests:
        logger.warning("No App Packs found in %s", apps_dir)
        return {}
    packs = [load_pack(path) for path in manifests]
    return {pack.name: pack for pack in packs}


def load_pack(manifest: Path) -> PackConfig:
    """Load and validate a single app.yaml."""
    folder = manifest.parent
    raw = _read_yaml(manifest)
    for field in REQUIRED_PACK_FIELDS:
        if not raw.get(field):
            raise ValueError(f"{manifest}: missing required field {field!r}")
    if raw["name"] != folder.name:
        raise ValueError(
            f"{manifest}: name {raw['name']!r} does not match folder name {folder.name!r}"
        )
    schemas = _import_schemas(folder, raw["name"])
    tasks = [_load_task(manifest, schemas, task) for task in raw["tasks"]]
    return PackConfig(
        name=raw["name"],
        display_name=raw["display_name"],
        description=raw["description"],
        disclaimer=raw.get("disclaimer"),
        tasks=tasks,
    )


def _read_yaml(manifest: Path) -> dict[str, Any]:
    """Parse app.yaml into a dict."""
    try:
        data = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"{manifest}: invalid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{manifest}: top level must be a mapping")
    return data


def _import_schemas(folder: Path, pack_name: str) -> ModuleType:
    """Import apps/<name>/schemas.py as a module."""
    path = folder / "schemas.py"
    if not path.exists():
        raise ValueError(f"Pack {pack_name!r}: missing file {path}")
    module_name = f"docbones_packs.{pack_name}.schemas"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ValueError(f"Pack {pack_name!r}: cannot import {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _load_task(manifest: Path, schemas: ModuleType, raw: dict[str, Any]) -> TaskConfig:
    """Validate one task entry and resolve its prompt, output class and check function."""
    for field in REQUIRED_TASK_FIELDS:
        if field not in raw:
            raise ValueError(f"{manifest}: task {raw.get('id', '?')!r} missing field {field!r}")
    task_id = raw["id"]
    prompt_path = manifest.parent / raw["prompt"]
    if not prompt_path.exists():
        raise ValueError(f"{manifest}: task {task_id!r} prompt file not found: {prompt_path}")
    output_class = getattr(schemas, raw["output"], None)
    if not (isinstance(output_class, type) and issubclass(output_class, BaseModel)):
        raise ValueError(f"{manifest}: output class {raw['output']!r} not found in schemas.py")
    retrieval = raw["retrieval"] or {}
    k = retrieval.get("k")
    if not isinstance(k, int) or not MIN_K <= k <= MAX_K:
        raise ValueError(f"{manifest}: task {task_id!r} retrieval.k must be {MIN_K}-{MAX_K}")
    return TaskConfig(
        id=task_id,
        prompt_path=prompt_path,
        output_class=output_class,
        retrieval_k=k,
        retrieval_filter=retrieval.get("filter"),
        python_check_fn=_resolve_check(manifest, schemas, raw.get("python_check")),
    )


def _resolve_check(
    manifest: Path, schemas: ModuleType, name: str | None
) -> Callable[[Any], None] | None:
    """Return the python_check function named in app.yaml, if any."""
    if not name:
        return None
    fn = getattr(schemas, name, None)
    if not callable(fn):
        raise ValueError(f"{manifest}: python_check function {name!r} not found in schemas.py")
    return fn


class TaskRequest(BaseModel):
    """Optional input for a generated task route."""

    question: str | None = None


def register_routes(packs: dict[str, PackConfig], app: FastAPI, engine: Engine) -> None:
    """Register ``POST /{name}/{doc_id}/{task_id}`` for every task of every pack."""
    for pack in packs.values():
        for task in pack.tasks:
            app.add_api_route(
                f"/{pack.name}/{{doc_id}}/{task.id}",
                _make_route(engine, pack, task),
                methods=["POST"],
                summary=f"{pack.display_name}: {task.id}",
                tags=[pack.display_name],
            )


def _make_route(engine: Engine, pack: PackConfig, task: TaskConfig) -> Callable[..., Any]:
    """Build the endpoint function for one task."""

    def endpoint(doc_id: str, body: TaskRequest | None = None) -> dict[str, Any]:
        question = body.question if body else None
        return engine.run_task_response(pack.name, task.id, doc_id, question)

    endpoint.__name__ = f"{pack.name}_{task.id}"
    return endpoint


def register_mcp_tools(packs: dict[str, PackConfig], mcp: Any, engine: Engine) -> None:
    """Register an MCP tool ``{name}_{task_id}`` for every task of every pack."""
    for pack in packs.values():
        for task in pack.tasks:
            mcp.tool(
                _make_tool(engine, pack, task),
                name=f"{pack.name}_{task.id}",
                description=f"{pack.display_name} ({pack.description}) - task {task.id}",
            )


def _make_tool(engine: Engine, pack: PackConfig, task: TaskConfig) -> Callable[..., Any]:
    """Build the MCP tool function for one task."""

    def tool(doc_id: str, question: str = "") -> dict[str, Any]:
        return engine.run_task_response(pack.name, task.id, doc_id, question or None)

    tool.__name__ = f"{pack.name}_{task.id}"
    return tool
