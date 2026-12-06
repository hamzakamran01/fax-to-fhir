"""Versioned prompts, shipped as package data: ``prompts/<prompt_id>/<version>.md``.

A prompt file never changes once released; a change is a new version file and
an eval delta in docs/DECISIONS.md. Every model call records the prompt id and
version it used, and replay recordings are keyed by them.
"""

from __future__ import annotations

import re
from importlib import resources

_ID = re.compile(r"^[a-z][a-z0-9_]*$")
_VERSION = re.compile(r"^v[0-9]+$")


class PromptNotFoundError(LookupError):
    """No prompt file for this id and version."""


def load_prompt(prompt_id: str, version: str) -> str:
    """Return the prompt text. Ids are ``snake_case``, versions ``v1``, ``v2``..."""
    if not _ID.fullmatch(prompt_id) or not _VERSION.fullmatch(version):
        raise ValueError("prompt id must be snake_case and version like v1")
    path = resources.files(__name__).joinpath(prompt_id, f"{version}.md")
    if not path.is_file():
        raise PromptNotFoundError(f"{prompt_id}/{version}")
    return path.read_text(encoding="utf-8")
