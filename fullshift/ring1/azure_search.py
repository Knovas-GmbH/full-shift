# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Azure AI Search behind the ring 1 adapter protocol (job type `rank`).

A competitor harness: it uses Azure AI Search the way a customer would set it up
in an afternoon, and makes no attempt to tune it to the sets.

- One index holds every document, as one tenant holds them in other systems; no
  per-set filter at query time.
- Ring 1 titles are only the document id, so they are not indexed; text only.
- Two content fields, `content_de` (analyser `de.microsoft`) and `content_en`
  (`en.microsoft`). A document fills the one for its language, and a query searches
  both.
- Two modes:
  - `bm25`: full-text search (Azure's BM25), top k.
  - `semantic`: the same, then Azure's semantic ranker re-ranks the top 50
    (`queryType: semantic`). The service needs the semantic ranker switched on.

Configuration (TOML, given with `--adapter-config`):

    endpoint    = "https://<service>.search.windows.net"
    index       = "fullshift-ring1"          # created and deleted by the adapter
    mode        = "semantic"                 # or "bm25"
    api_key_env = "AZURE_SEARCH_API_KEY"     # the admin key is read from this variable, never from the file
    api_version = "2026-04-01"
"""

from __future__ import annotations

import base64
import json
import os
import time
import tomllib
import urllib.error
import urllib.request
from typing import Any, Callable

from ..harness.adapter import Adapter, TransportError

API_VERSION = "2026-04-01"
ANALYZERS = {"de": "de.microsoft", "en": "en.microsoft"}
MAX_BATCH_BYTES = 8_000_000        # Azure takes at most 16 MB and 1,000 documents per request
MAX_BATCH_DOCS = 500


def doc_key(doc_id: str) -> str:
    """Azure keys allow letters, digits, `_`, `-` and `=`: base64url of the id."""
    return base64.urlsafe_b64encode(doc_id.encode("utf-8")).decode("ascii")


def index_definition(name: str) -> dict[str, Any]:
    fields = [
        {"name": "key", "type": "Edm.String", "key": True, "filterable": True},
        {"name": "doc_id", "type": "Edm.String", "retrievable": True, "searchable": False,
         "filterable": False, "sortable": False, "facetable": False},
    ] + [{"name": f"content_{lang}", "type": "Edm.String", "searchable": True, "analyzer": an,
          # The REST API makes a string field filterable, sortable and facetable unless told
          # otherwise; that stores the whole text as one term, which fails above 32,766 bytes
          # (long contracts). Full-text search needs none of it.
          "retrievable": False, "filterable": False, "sortable": False, "facetable": False}
         for lang, an in ANALYZERS.items()]
    return {
        "name": name,
        "fields": fields,
        "semantic": {"defaultConfiguration": "default", "configurations": [{
            "name": "default",
            "prioritizedFields": {
                "prioritizedContentFields": [{"fieldName": f"content_{lang}"} for lang in ANALYZERS],
            },
        }]},
    }


def search_body(query: str, k: int, mode: str) -> dict[str, Any]:
    body: dict[str, Any] = {"search": query, "top": k, "select": "doc_id", "count": False,
                            "searchFields": ",".join(f"content_{l}" for l in ANALYZERS)}
    if mode == "semantic":
        body.update(queryType="semantic", semanticConfiguration="default")
    else:
        body.update(queryType="simple")
    return body


class AzureSearchAdapter(Adapter):
    name = "ring1-azure-search"

    def __init__(self, endpoint: str, api_key: str, index: str = "fullshift-ring1", mode: str = "semantic",
                 api_version: str = API_VERSION, http: Callable[..., tuple[int, Any]] | None = None):
        if mode not in ("bm25", "semantic"):
            raise ValueError("mode must be 'bm25' or 'semantic'")
        if not endpoint.startswith("https://"):
            raise ValueError("endpoint must be https://<service>.search.windows.net")
        if not api_key:
            raise ValueError("no API key: set the variable named by api_key_env")
        self.endpoint, self._key, self.index, self.mode, self.api_version = (
            endpoint.rstrip("/"), api_key, index, mode, api_version)
        self._http = http or self._urllib
        self.languages: dict[str, str] = {}
        self.uploaded: set[str] = set()
        self._exists = False

    @classmethod
    def from_config(cls, path: str) -> "AzureSearchAdapter":
        with open(path, "rb") as f:
            c = tomllib.load(f)
        if "api_key" in c:
            raise SystemExit("put the admin key in an environment variable (api_key_env), not in the config file")
        key_env = c.get("api_key_env", "AZURE_SEARCH_API_KEY")
        return cls(endpoint=c["endpoint"], api_key=os.environ.get(key_env, ""), index=c.get("index", "fullshift-ring1"),
                   mode=c.get("mode", "semantic"), api_version=c.get("api_version", API_VERSION))

    # ---------------------------------------------------------------- HTTP

    def _urllib(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        sep = "&" if "?" in path else "?"
        url = f"{self.endpoint}{path}{sep}api-version={self.api_version}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method,
                                     headers={"api-key": self._key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw.strip().startswith((b"{", b"[")) else raw.decode().strip())
        except urllib.error.HTTPError as e:
            return e.code, None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise TransportError(type(e).__name__) from e

    def _call(self, method: str, path: str, body: Any = None, ok: tuple[int, ...] = (200, 201, 204)) -> Any:
        for attempt in range(6):                       # 429/503: Azure throttles; back off and retry
            status, data = self._http(method, path, body)
            if status in ok:
                return data
            if status in (429, 503) and attempt < 5:
                time.sleep(min(30, 2 ** attempt))
                continue
            raise RuntimeError(f"Azure AI Search {method} {path.split('?')[0]} -> {status}")
        raise RuntimeError("unreachable")

    # ---------------------------------------------------------------- protocol

    def info(self) -> dict[str, Any]:
        return {"name": "Azure AI Search", "vendor": "Microsoft", "version": self.api_version,
                "mode": self.mode, "job_types": ["rank"], "max_concurrency": 8,
                "documentation": "https://learn.microsoft.com/azure/search/",
                "settings": {"unit": "document", "index": "one index, all sets",
                             "analysers": ANALYZERS, "query": search_body("<q>", 50, self.mode),
                             "semantic_ranker": self.mode == "semantic"}}

    def set_languages(self, languages: dict[str, str]) -> None:
        self.languages = dict(languages)

    def _lang(self, doc: dict[str, Any]) -> str:
        lang = doc.get("lang") or self.languages.get(doc["id"].split("--", 1)[0], "en")
        return lang if lang in ANALYZERS else "en"

    def _create(self) -> None:
        self._call("PUT", f"/indexes/{self.index}", index_definition(self.index), ok=(200, 201, 204))
        self._exists = True

    def _drop(self) -> None:
        self._call("DELETE", f"/indexes/{self.index}", ok=(204, 404))
        self._exists = False

    def reset(self) -> None:
        self._drop()
        self._create()
        self.uploaded.clear()

    def wipe(self) -> dict[str, Any]:
        self.reset()
        return {"ok": True, "index": "deleted and created again"}

    def count(self) -> int:
        return int(self._call("GET", f"/indexes/{self.index}/docs/$count"))

    def verify_empty(self) -> dict[str, Any]:
        n = self.count()
        return {"ok": n == 0, "documents": n}

    def upsert(self, documents: list[dict[str, Any]]) -> None:
        if not self._exists:
            self._create()
        batch: list[dict[str, Any]] = []
        size = 0
        for d in documents:
            row = {"@search.action": "mergeOrUpload", "key": doc_key(d["id"]), "doc_id": d["id"],
                   f"content_{self._lang(d)}": d.get("text") or ""}
            n = len(json.dumps(row, ensure_ascii=False).encode("utf-8"))
            if batch and (size + n > MAX_BATCH_BYTES or len(batch) >= MAX_BATCH_DOCS):
                self._send(batch)
                batch, size = [], 0
            batch.append(row)
            size += n
        if batch:
            self._send(batch)

    def _send(self, rows: list[dict[str, Any]]) -> None:
        res = self._call("POST", f"/indexes/{self.index}/docs/index", {"value": rows}, ok=(200, 207))
        failed = [r for r in (res or {}).get("value", []) if not r.get("status")]
        if failed:
            why = sorted({str(r.get("errorMessage") or "")[:200] for r in failed})[:3]
            raise RuntimeError(f"Azure AI Search refused {len(failed)} of {len(rows)} documents: {why}")
        self.uploaded.update(r["doc_id"] for r in rows)

    def delete(self, ids: list[str]) -> None:
        rows = [{"@search.action": "delete", "key": doc_key(i)} for i in ids]
        for i in range(0, len(rows), MAX_BATCH_DOCS):
            self._call("POST", f"/indexes/{self.index}/docs/index", {"value": rows[i:i + MAX_BATCH_DOCS]}, ok=(200, 207))
        self.uploaded.difference_update(ids)

    def ready(self) -> bool:
        return self.count() >= len(self.uploaded)

    def run(self, request: dict[str, Any]) -> dict[str, Any]:
        i = request["input"]
        k = int(i.get("k", 50))
        t0 = time.perf_counter()
        res = self._call("POST", f"/indexes/{self.index}/docs/search", search_body(i["query"], k, self.mode))
        docs = [h["doc_id"] for h in (res or {}).get("value", [])][:k]
        return {"job_type": "rank", "response": {"documents": docs},
                "trace": {"search_ms": round((time.perf_counter() - t0) * 1000, 1)}}
