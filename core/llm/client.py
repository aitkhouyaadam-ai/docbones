"""LLM client. The only module allowed to call an LLM API.

Backends are selected with the ``LLM_BACKEND`` env var: "bedrock" (default), "ollama" or
"openai" (any OpenAI-compatible API, the Hugging Face router by default). Model ids,
endpoints and keys come from env vars only.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Protocol, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from core.exceptions import LLMOutputError

T = TypeVar("T", bound=BaseModel)

DEFAULT_OLLAMA_URL = "http://localhost:11434"
DEFAULT_OLLAMA_MODEL = "qwen2.5:7b"
DEFAULT_OPENAI_URL = "https://router.huggingface.co/v1"
DEFAULT_OPENAI_MODEL = "Qwen/Qwen3-30B-A3B-Instruct-2507"
DEFAULT_TIMEOUT_S = 900.0
DEFAULT_NUM_CTX = 8192
MAX_TOKENS = 4096
_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


class LLMBackend(Protocol):
    """A text-completion backend."""

    name: str

    def complete(self, prompt: str, json_schema: dict[str, Any] | None = None) -> str:
        """Return the completion; when json_schema is given, ask for JSON matching it."""
        ...


class BedrockBackend:
    """Amazon Bedrock (Claude) via the Converse API. Model id from ``BEDROCK_MODEL_ID``."""

    name = "bedrock"

    def __init__(self) -> None:
        import boto3

        self.model_id = os.environ.get("BEDROCK_MODEL_ID", "")
        if not self.model_id:
            raise RuntimeError("bedrock: BEDROCK_MODEL_ID is not set")
        region = os.environ.get("AWS_DEFAULT_REGION") or os.environ.get("AWS_REGION")
        self._client = boto3.client("bedrock-runtime", region_name=region)

    def complete(self, prompt: str, json_schema: dict[str, Any] | None = None) -> str:
        """Call Bedrock; wrap any SDK error in RuntimeError."""
        try:
            response = self._client.converse(
                modelId=self.model_id,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": MAX_TOKENS, "temperature": 0.0},
            )
            return "".join(
                part.get("text", "") for part in response["output"]["message"]["content"]
            )
        except Exception as exc:
            raise RuntimeError(f"bedrock: {exc}") from exc


class OllamaBackend:
    """Local Ollama. URL from ``OLLAMA_BASE_URL``, model from ``OLLAMA_MODEL_ID``."""

    name = "ollama"
    structured_output = True  # the JSON schema is enforced by Ollama itself

    def __init__(self) -> None:
        self.base_url = os.environ.get("OLLAMA_BASE_URL", DEFAULT_OLLAMA_URL).rstrip("/")
        self.model_id = os.environ.get("OLLAMA_MODEL_ID", DEFAULT_OLLAMA_MODEL)
        self.timeout = float(os.environ.get("LLM_TIMEOUT_S", DEFAULT_TIMEOUT_S))
        self.num_ctx = int(os.environ.get("OLLAMA_NUM_CTX", DEFAULT_NUM_CTX))

    def complete(self, prompt: str, json_schema: dict[str, Any] | None = None) -> str:
        """Call Ollama's chat API; with a schema, use Ollama structured outputs."""
        body: dict[str, Any] = {
            "model": self.model_id,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "options": {"temperature": 0.0, "num_ctx": self.num_ctx},
        }
        if json_schema is not None:
            body["format"] = json_schema
        try:
            response = httpx.post(f"{self.base_url}/api/chat", json=body, timeout=self.timeout)
            response.raise_for_status()
            return response.json()["message"]["content"]
        except Exception as exc:
            raise RuntimeError(f"ollama: {exc}") from exc


class OpenAICompatibleBackend:
    """Any OpenAI-compatible chat API (Hugging Face router, Groq, vLLM, ...).

    ``OPENAI_BASE_URL`` (default: the Hugging Face router), ``OPENAI_API_KEY`` (falls back
    to ``HF_TOKEN``) and ``OPENAI_MODEL``.
    """

    name = "openai"

    def __init__(self) -> None:
        self.base_url = os.environ.get("OPENAI_BASE_URL", DEFAULT_OPENAI_URL).rstrip("/")
        self.api_key = os.environ.get("OPENAI_API_KEY") or os.environ.get("HF_TOKEN", "")
        self.model_id = os.environ.get("OPENAI_MODEL", DEFAULT_OPENAI_MODEL)
        self.timeout = float(os.environ.get("LLM_TIMEOUT_S", DEFAULT_TIMEOUT_S))
        if not self.api_key:
            raise RuntimeError("openai: set OPENAI_API_KEY (or HF_TOKEN)")

    def complete(self, prompt: str, json_schema: dict[str, Any] | None = None) -> str:
        """Call /chat/completions; wrap any error in RuntimeError."""
        body = {
            "model": self.model_id,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.0,
            "max_tokens": MAX_TOKENS,
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}
        try:
            import time

            fallback = os.environ.get("OPENAI_FALLBACK_MODEL")
            for model in [self.model_id] + ([fallback] if fallback else []):
                body["model"] = model
                for attempt in range(4):  # hosted models answer 429/503 when busy: back off
                    response = httpx.post(
                        f"{self.base_url}/chat/completions",
                        json=body,
                        headers=headers,
                        timeout=self.timeout,
                    )
                    if response.status_code not in (429, 500, 503) or attempt == 3:
                        break
                    time.sleep(2 * 2**attempt)
                if response.status_code not in (429, 500, 503):
                    break
            response.raise_for_status()
            return response.json()["choices"][0]["message"]["content"] or ""
        except httpx.HTTPStatusError as exc:
            raise RuntimeError(
                f"openai: HTTP {exc.response.status_code}: {exc.response.text[:300]}"
            ) from exc
        except Exception as exc:
            raise RuntimeError(f"openai: {exc}") from exc


BACKENDS: dict[str, type] = {
    "bedrock": BedrockBackend,
    "ollama": OllamaBackend,
    "openai": OpenAICompatibleBackend,
}


def select_backend() -> LLMBackend:
    """Return the backend named by ``LLM_BACKEND``: bedrock (default), ollama or openai."""
    name = os.environ.get("LLM_BACKEND", "bedrock").strip().lower()
    if name not in BACKENDS:
        raise RuntimeError(f"Unknown LLM_BACKEND {name!r}; use one of {sorted(BACKENDS)}")
    return BACKENDS[name]()


def extract_json(text: str) -> str:
    """Pull the JSON object out of a completion (strips code fences and chatter)."""
    fenced = _FENCE.search(text)
    if fenced:
        text = fenced.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end < start:
        raise ValueError("no JSON object found in the model response")
    return text[start : end + 1]


class LLMClient:
    """Plain and schema-validated completions on top of a backend."""

    def __init__(self, backend: LLMBackend | None = None) -> None:
        self._backend = backend

    @property
    def backend(self) -> LLMBackend:
        """The active backend, created on first use."""
        if self._backend is None:
            self._backend = select_backend()
        return self._backend

    def complete(self, prompt: str) -> str:
        """Return a plain-text completion."""
        return self.backend.complete(prompt)

    def complete_json(self, prompt: str, schema: type[T]) -> T:
        """Return a completion validated against schema, with one corrective retry.

        Raises:
            ValueError: If the retry also fails to produce valid JSON for schema.
        """
        json_schema = schema.model_json_schema()
        full_prompt = f"{prompt}\n\n{self._format_instruction(json_schema)}"
        raw = self.backend.complete(full_prompt, json_schema)
        try:
            return self._validate(raw, schema)
        except (ValueError, ValidationError) as first_error:
            retry = (
                f"{full_prompt}\n\nYour previous answer was invalid:\n{raw[:2000]}\n\n"
                f"Error: {first_error}\nReturn a corrected JSON object only."
            )
            raw = self.backend.complete(retry, json_schema)
            try:
                return self._validate(raw, schema)
            except (ValueError, ValidationError) as second_error:
                raise LLMOutputError(
                    f"LLM output failed validation twice: {second_error}"
                ) from second_error

    def _format_instruction(self, json_schema: dict[str, Any]) -> str:
        """Ask for JSON; spell out the schema only when the backend cannot enforce it."""
        if getattr(self.backend, "structured_output", False):
            return "Return only one JSON object with the requested fields."
        return f"Return only one JSON object matching this JSON schema:\n{json.dumps(json_schema)}"

    @staticmethod
    def _validate(raw: str, schema: type[T]) -> T:
        """Parse and validate raw model output."""
        return schema.model_validate_json(extract_json(raw))


_default_client = LLMClient()


def complete(prompt: str) -> str:
    """Module-level shortcut using the default client."""
    return _default_client.complete(prompt)


def complete_json(prompt: str, schema: type[T]) -> T:
    """Module-level shortcut using the default client."""
    return _default_client.complete_json(prompt, schema)
