"""Create (or update) the DocBones Docker Space and upload the project to it.

Usage (after `uv run hf auth login` with a token that has write access):
    uv run python scripts/deploy_space.py [space_name]

The Space is created under your Hugging Face account. Secrets (HF_TOKEN, ...) are not
uploaded: add them in the Space settings.
"""

from __future__ import annotations

import sys
from pathlib import Path

from huggingface_hub import HfApi

ROOT = Path(__file__).resolve().parent.parent
IGNORE = [
    ".venv/*",
    ".git/*",
    ".chroma/*",
    ".env",
    ".pytest_cache/*",
    ".ruff_cache/*",
    "**/__pycache__/*",
    "data/uploads/*",
    "uv.lock",
]


def main(name: str = "docbones") -> None:
    """Create the Space if needed and upload every project file."""
    api = HfApi()
    user = api.whoami()["name"]
    repo_id = f"{user}/{name}"
    api.create_repo(repo_id, repo_type="space", space_sdk="docker", exist_ok=True)
    api.upload_folder(
        repo_id=repo_id,
        repo_type="space",
        folder_path=ROOT,
        ignore_patterns=IGNORE,
        commit_message="Deploy DocBones",
    )
    print(f"Space ready: https://huggingface.co/spaces/{repo_id}")
    print(f"Add secrets at: https://huggingface.co/spaces/{repo_id}/settings")


if __name__ == "__main__":
    main(*sys.argv[1:2])
