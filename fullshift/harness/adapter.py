# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""The adapter protocol (docs/10-harness.md 10.4): six calls that connect any
system to the harness, as a Python class or over HTTP and JSON."""

from __future__ import annotations

import importlib
import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

PUBLIC_DOC_FIELDS = ("id", "path", "title", "text", "lang")
"""What a system receives of a document. Source, tier, licence and meta stay
with the harness: they could tell a system which documents were edited."""


class TransportError(Exception):
    """The system could not be reached; the harness retries such a call once."""


class Adapter:
    """Base class. Subclasses translate the calls into a system's own API."""

    name = "adapter"

    def info(self) -> dict[str, Any]:
        """System name, vendor, version, mode, settings, documentation link,
        stated indexing delay in seconds, job types supported, max concurrency."""
        return {"name": self.name}

    def reset(self) -> None:
        """Empty the knowledge base."""

    def upsert(self, documents: list[dict[str, Any]]) -> None:
        """Add or replace documents (id, path, title, text, lang)."""

    def delete(self, ids: list[str]) -> None:
        """Remove documents."""

    def ready(self) -> bool | None:
        """True when every accepted change is searchable; None when unknown."""
        return True

    def run(self, request: dict[str, Any]) -> dict[str, Any]:
        """Answer one job: request has run_job_id, job_type, input. Returns
        {"job_type", "response", "usage"?, "trace"?} (docs/response.schema.json)."""
        raise NotImplementedError

    def close(self) -> None:
        """Release resources at the end of a run."""


def public_document(d: dict[str, Any]) -> dict[str, Any]:
    return {k: d[k] for k in PUBLIC_DOC_FIELDS if k in d}


# ---------------------------------------------------------------------- HTTP client

class HttpAdapter(Adapter):
    """Talks to an adapter served over HTTP (the reference protocol)."""

    def __init__(self, base_url: str, timeout: float = 300.0):
        self.base = base_url.rstrip("/")
        self.timeout = timeout
        self.name = f"http:{self.base}"

    def _call(self, method: str, path: str, body: Any = None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            if e.code == 501 and path == "/ready":
                return {"ready": None}
            raise RuntimeError(f"{method} {path}: HTTP {e.code}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise TransportError(f"{method} {path}: {e}") from None

    def info(self):
        return self._call("GET", "/info")

    def reset(self):
        self._call("POST", "/reset", {})

    def upsert(self, documents):
        self._call("POST", "/documents", {"documents": documents})

    def delete(self, ids):
        self._call("POST", "/documents/delete", {"ids": ids})

    def ready(self):
        return self._call("GET", "/ready").get("ready")

    def run(self, request):
        return self._call("POST", "/run", request)


# ---------------------------------------------------------------------- HTTP server

def serve(adapter: Adapter, host: str = "127.0.0.1", port: int = 8080) -> ThreadingHTTPServer:
    """Serve a Python adapter over the reference HTTP protocol. Returns the
    server; call serve_forever() on it, or shutdown() to stop."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):          # quiet
            pass

        def _send(self, code: int, obj: Any = None):
            body = b"" if obj is None else json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}")

        def do_GET(self):
            if self.path == "/info":
                return self._send(200, adapter.info())
            if self.path == "/ready":
                r = adapter.ready()
                return self._send(501 if r is None else 200, {"ready": r})
            self._send(404, {"error": "unknown path"})

        def do_POST(self):
            try:
                body = self._body()
                if self.path == "/reset":
                    adapter.reset()
                    return self._send(200, {"status": "ok"})
                if self.path == "/documents":
                    adapter.upsert(body["documents"])
                    return self._send(200, {"status": "ok"})
                if self.path == "/documents/delete":
                    adapter.delete(body["ids"])
                    return self._send(200, {"status": "ok"})
                if self.path == "/run":
                    return self._send(200, adapter.run(body))
                self._send(404, {"error": "unknown path"})
            except Exception as e:             # an adapter error is the system's answer
                self._send(500, {"error": type(e).__name__})

    server = ThreadingHTTPServer((host, port), Handler)
    return server


def serve_in_thread(adapter: Adapter, host: str = "127.0.0.1", port: int = 0):
    server = serve(adapter, host, port)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server, f"http://{host}:{server.server_address[1]}"


# ---------------------------------------------------------------------- loading

BUILTIN = {
    "null": "fullshift.harness.baselines:NullAdapter",
    "oracle": "fullshift.harness.baselines:OracleAdapter",
    "bm25": "fullshift.harness.baselines:BM25Adapter",
    "ring1-bm25": "fullshift.ring1.bm25:Ring1BM25Adapter",
    "ring1-azure-search": "fullshift.ring1.azure_search:AzureSearchAdapter",
}


def load_adapter(spec: str, config: str | None = None) -> Adapter:
    """`bm25`, `null`, `oracle`, a gaming adapter `gaming:<name>`, an HTTP URL,
    or `package.module:Class` (constructed with `from_config(path)` when a
    config file is given, else without arguments)."""
    if spec.startswith(("http://", "https://")):
        return HttpAdapter(spec)
    if spec.startswith("gaming:"):
        from . import gaming
        return gaming.GAMING[spec.split(":", 1)[1]]()
    target = BUILTIN.get(spec, spec)
    if ":" not in target:
        raise ValueError(f"unknown adapter {spec!r}")
    module, cls_name = target.split(":", 1)
    cls = getattr(importlib.import_module(module), cls_name)
    if config:
        return cls.from_config(config)
    return cls()
