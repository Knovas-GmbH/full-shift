# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Language-model clients for the reference answerer, standard library only.
Each returns generate(system_instruction, messages, max_tokens) -> text."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any

from .adapter import TransportError
from .grounded import Generate


def _post(url: str, body: dict[str, Any], headers: dict[str, str], timeout: float, retries: int = 4) -> Any:
    data = json.dumps(body).encode()
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, method="POST",
                                     headers={"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504, 529) and attempt < retries:
                wait = float(e.headers.get("retry-after") or 2 ** attempt)
                time.sleep(min(wait, 60))
                continue
            raise RuntimeError(f"language model: HTTP {e.code}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if attempt < retries:
                time.sleep(2 ** attempt)
                continue
            raise TransportError(f"language model: {e}") from None


def anthropic(model: str, api_key: str | None = None, base_url: str = "https://api.anthropic.com",
              timeout: float = 120.0) -> Generate:
    key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
    if not key:
        raise ValueError("ANTHROPIC_API_KEY is not set")

    def generate(system: str, messages: list[dict[str, str]], max_tokens: int) -> str:
        r = _post(base_url.rstrip("/") + "/v1/messages",
                  {"model": model, "max_tokens": max_tokens, "system": system, "messages": messages},
                  {"x-api-key": key, "anthropic-version": "2023-06-01"}, timeout)
        return "".join(b.get("text", "") for b in r.get("content", []) if b.get("type") == "text")

    generate.model = model             # type: ignore[attr-defined]
    return generate


def openai_compatible(model: str, base_url: str, api_key: str | None = None, timeout: float = 120.0) -> Generate:
    """Any server speaking the chat-completions format (also self-hosted ones)."""
    key = api_key if api_key is not None else os.environ.get("OPENAI_API_KEY", "")

    def generate(system: str, messages: list[dict[str, str]], max_tokens: int) -> str:
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        r = _post(base_url.rstrip("/") + "/chat/completions",
                  {"model": model, "max_tokens": max_tokens, "temperature": 0,
                   "messages": [{"role": "system", "content": system}] + messages}, headers, timeout)
        return r["choices"][0]["message"]["content"] or ""

    generate.model = model             # type: ignore[attr-defined]
    return generate


def from_spec(spec: str) -> Generate:
    """`anthropic:<model>` or `openai:<model>@<base_url>`."""
    kind, _, rest = spec.partition(":")
    if kind == "anthropic":
        return anthropic(rest)
    if kind == "openai":
        model, _, base = rest.partition("@")
        return openai_compatible(model, base or "https://api.openai.com/v1")
    raise ValueError(f"unknown language model {spec!r}")
