# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Knovas GmbH

"""Runs a system on job cards (docs/10-harness.md 10.6) and writes what it
answered. Scoring is a separate step (score.py)."""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import platform
import random
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from .. import __version__
from ..corpus import read_corpus
from ..jobcard import JobCard, read_jobs
from .adapter import Adapter, TransportError, public_document
from .responses import FORMAT_OF


@dataclass
class RunConfig:
    built: Path
    out: Path = Path("results")
    splits: tuple[str, ...] = ("dev",)
    sealed: Path | None = None              # where sealed jobs are read from and their records written
    mode: str = "product"                   # product | component | closed_book
    seed: int = 2027
    concurrency: int = 4
    timeout_s: float = 120.0
    batch_size: int = 100
    ready_poll_s: float = 10.0
    ready_timeout_s: float = 6 * 3600.0
    freshness_delay_s: float = 900.0        # judged at this delay, or at `ready` if sooner
    jobs: tuple[str, ...] = ()              # only these catalogue jobs (L-08, ...); empty = all
    per_job: int | None = None              # at most this many cards per job (smoke runs)
    skip_load: bool = False                 # the system already holds this corpus
    label: str = ""
    notes: dict[str, Any] = field(default_factory=dict)


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def load_cards(cfg: RunConfig) -> list[JobCard]:
    cards: list[JobCard] = []
    for split in cfg.splits:
        if split == "sealed":
            if not cfg.sealed:
                raise ValueError("sealed split needs --sealed")
            cards += list(read_jobs(cfg.sealed / "jobs.jsonl"))
        else:
            cards += list(read_jobs(cfg.built / "jobs" / f"{split}.jsonl"))
    if cfg.jobs:
        cards = [c for c in cards if c.job in cfg.jobs]
    if cfg.per_job:
        by_job: dict[str, list[JobCard]] = {}
        for c in sorted(cards, key=lambda c: hashlib.sha256(f"{cfg.seed}:{c.id}".encode()).hexdigest()):
            by_job.setdefault(c.job, []).append(c)
        cards = [c for cs in by_job.values() for c in cs[:cfg.per_job]]
    return cards


class _Timeout(Exception):
    pass


def _call_with_timeout(fn: Callable[[], Any], timeout: float) -> Any:
    box: dict[str, Any] = {}

    def target():
        try:
            box["value"] = fn()
        except BaseException as e:      # handed to the caller
            box["error"] = e

    t = threading.Thread(target=target, daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        raise _Timeout()
    if "error" in box:
        raise box["error"]
    return box["value"]


def _spent(e: BaseException) -> dict[str, Any]:
    """What a job without an answer still cost: an adapter sets it as `usage` on the exception it raises."""
    usage = getattr(e, "usage", None)
    return {"usage": usage} if isinstance(usage, dict) else {}


class Runner:
    def __init__(self, cfg: RunConfig, adapter: Adapter, system: Any = None, log: Callable[[str], None] | None = None):
        self.cfg, self.adapter = cfg, adapter
        self.system = system or adapter        # what answers jobs (the adapter, or a component-mode wrapper)
        self.log = log or (lambda m: print(m, flush=True))
        self._key = secrets.token_bytes(32)

    def run_job_id(self, card_id: str) -> str:
        return hmac.new(self._key, card_id.encode(), "sha256").hexdigest()[:24]

    # ------------------------------------------------------------------ phases

    def run(self) -> Path:
        cfg = self.cfg
        cards = load_cards(cfg)
        corpus = {d.id: d for d in read_corpus(cfg.built / "corpus.jsonl")}
        manifest = json.loads((cfg.built / "manifest.json").read_text()) if (cfg.built / "manifest.json").exists() else {}
        info = self.adapter.info() or {}
        run_id = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + \
            "".join(ch if ch.isalnum() else "-" for ch in (cfg.label or info.get("name", "system")))[:40]
        out_dir = cfg.out / run_id
        out_dir.mkdir(parents=True, exist_ok=True)
        sealed_dir = (cfg.sealed / "results" / run_id) if cfg.sealed and "sealed" in cfg.splits else None
        if sealed_dir:
            sealed_dir.mkdir(parents=True, exist_ok=True)

        by_rid = {self.run_job_id(c.id): c for c in cards}
        if getattr(self.adapter, "wants_gold", False):
            self.adapter.bind_gold(by_rid)
        run = {
            "run_id": run_id, "harness_version": __version__, "started": _now(),
            "benchmark": {"builder_version": manifest.get("builder_version"), "inputs": manifest.get("inputs"),
                          "seal_key_fingerprint": manifest.get("seal_key_fingerprint")},
            "system": info, "mode": cfg.mode,
            "config": {k: (str(v) if isinstance(v, Path) else v) for k, v in asdict(cfg).items()},
            "machine": {"python": platform.python_version(), "platform": platform.platform()},
            "jobs": len(cards),
        }
        self.log(f"run {run_id}: {len(cards)} jobs, system {info.get('name')}")

        t0 = time.monotonic()
        if not cfg.skip_load:
            self._load(corpus)
        run["load_s"] = round(time.monotonic() - t0, 1)

        static = [c for c in cards if c.job_type != "freshness"]
        fresh = [c for c in cards if c.job_type == "freshness"]
        random.Random(cfg.seed).shuffle(static)
        records: list[dict[str, Any]] = self._run_static(static)
        records += self._run_freshness(fresh, corpus)

        public = [r for r in records if r["split"] != "sealed"]
        sealed = [r for r in records if r["split"] == "sealed"]
        self._write(out_dir / "responses.jsonl", public)
        if sealed_dir:
            self._write(sealed_dir / "responses.jsonl", sealed)
            run["sealed_records"] = "written to the sealed directory"
        run["finished"] = _now()
        end_info = self.adapter.info() or {}
        run["system_at_end"] = {k: end_info[k] for k in ("warnings", "client") if k in end_info}
        run["outcomes"] = {k: sum(1 for r in records if r["outcome"] == k)
                           for k in ("ok", "timeout", "error", "transport")}
        (out_dir / "run.json").write_text(json.dumps(run, indent=2, ensure_ascii=False))
        if sealed_dir:
            (sealed_dir / "run.json").write_text(json.dumps(run, indent=2, ensure_ascii=False))
        self.adapter.close()
        self.log(f"run {run_id} done: {run['outcomes']}")
        return out_dir

    def _load(self, corpus) -> None:
        self.log("load: reset and upload")
        self.adapter.reset()
        docs = [public_document(d.to_dict()) for d in corpus.values()]
        t0 = time.time()
        for i in range(0, len(docs), self.cfg.batch_size):
            self.adapter.upsert(docs[i:i + self.cfg.batch_size])
            n = min(i + self.cfg.batch_size, len(docs))
            if n == len(docs) or (n // self.cfg.batch_size) % 10 == 0:
                self.log(f"load: {n}/{len(docs)} documents handed over ({time.time() - t0:.0f}s)")
        waited, ready = self.wait_ready(self.cfg.ready_timeout_s)
        self.log(f"load: ready={ready} after {waited:.0f}s")

    def wait_ready(self, max_wait: float) -> tuple[float, bool]:
        t0 = time.monotonic()
        stated = float((self.adapter.info() or {}).get("stated_indexing_delay_s") or 0)
        while True:
            r = self.adapter.ready()
            elapsed = time.monotonic() - t0
            if r is True:
                return elapsed, True
            if r is None:
                time.sleep(max(0.0, min(stated, max_wait) - elapsed))
                return time.monotonic() - t0, False
            if elapsed >= max_wait:
                return elapsed, False
            time.sleep(min(self.cfg.ready_poll_s, max(0.01, max_wait - elapsed)))

    # ------------------------------------------------------------------ jobs

    def _request(self, card: JobCard) -> dict[str, Any]:
        if card.job_type == "freshness":
            inp = {"question": card.input["question"], "k": card.input.get("k", 10)}
        else:
            inp = card.input
        return {"run_job_id": self.run_job_id(card.id), "job_type": FORMAT_OF[card.job_type], "input": inp}

    def _one(self, card: JobCard) -> dict[str, Any]:
        req = self._request(card)
        rec: dict[str, Any] = {"card_id": card.id, "run_job_id": req["run_job_id"], "job": card.job,
                               "job_type": card.job_type, "split": card.split, "started": _now()}
        t0 = time.monotonic()
        for attempt in (1, 2):
            try:
                resp = _call_with_timeout(lambda: self.system.run(req), self.cfg.timeout_s)
                rec.update(outcome="ok", response={k: resp[k] for k in ("job_type", "response") if k in resp},
                           usage=resp.get("usage"), trace=resp.get("trace"))
                break
            except _Timeout:
                rec.update(outcome="timeout", error=f"no answer within {self.cfg.timeout_s}s")
                break
            except TimeoutError as e:            # the adapter's own limit, below the harness's
                rec.update(outcome="timeout", error=str(e)[:300] or "the adapter gave up", **_spent(e))
                break
            except TransportError as e:
                rec.update(outcome="transport", error=str(e)[:300], **_spent(e))
                if attempt == 1:
                    continue
            except Exception as e:
                rec.update(outcome="error", error=f"{type(e).__name__}: {str(e)[:300]}", **_spent(e))
                break
        rec["latency_ms"] = round((time.monotonic() - t0) * 1000, 1)
        return rec

    def _run_static(self, cards: list[JobCard]) -> list[dict[str, Any]]:
        info = self.adapter.info() or {}
        workers = max(1, min(self.cfg.concurrency, int(info.get("max_concurrency") or self.cfg.concurrency)))
        self.log(f"static jobs: {len(cards)} with {workers} workers")
        done, out = [0], []
        lock = threading.Lock()

        def task(c):
            r = self._one(c)
            with lock:
                done[0] += 1
                if done[0] % 200 == 0:
                    self.log(f"  {done[0]}/{len(cards)}")
            return r

        with ThreadPoolExecutor(max_workers=workers) as pool:
            out = list(pool.map(task, cards))
        return out

    def _run_freshness(self, cards: list[JobCard], corpus) -> list[dict[str, Any]]:
        if not cards:
            return []
        batches: list[list[JobCard]] = []
        for c in sorted(cards, key=lambda c: c.id):
            ids = {ch["doc_id"] for ch in c.input["changes"]}
            for b in batches:
                if not ids & {ch["doc_id"] for x in b for ch in x.input["changes"]}:
                    b.append(c)
                    break
            else:
                batches.append([c])
        self.log(f"freshness: {len(cards)} jobs in {len(batches)} batches")
        out = []
        for b in batches:
            changed_at = time.monotonic()
            for c in b:
                for ch in c.input["changes"]:
                    if ch["kind"] == "upsert":
                        self.adapter.upsert([public_document(ch["document"])])
                    else:
                        self.adapter.delete([ch["doc_id"]])
            waited, ready = self.wait_ready(self.cfg.freshness_delay_s)
            delay = time.monotonic() - changed_at
            for c in b:
                r = self._one(c)
                r["freshness"] = {"delay_s": round(delay, 1), "ready": ready}
                out.append(r)
            restore = {ch["doc_id"] for c in b if c.input.get("restore_after") for ch in c.input["changes"]}
            if restore:
                self.adapter.upsert([public_document(corpus[d].to_dict()) for d in sorted(restore) if d in corpus])
                self.wait_ready(self.cfg.ready_timeout_s)
        return out

    @staticmethod
    def _write(path: Path, records: list[dict[str, Any]]) -> None:
        with path.open("w", encoding="utf-8") as f:
            for r in sorted(records, key=lambda r: r["card_id"]):
                f.write(json.dumps(r, ensure_ascii=False) + "\n")


def run(cfg: RunConfig, adapter: Adapter, system: Any = None, log: Callable[[str], None] | None = None) -> Path:
    return Runner(cfg, adapter, system, log).run()
