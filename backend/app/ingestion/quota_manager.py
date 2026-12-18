"""Persistent, concurrency-safe Gemini quota budget and response cache."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
from typing import Any


class QuotaBudgetExceededError(RuntimeError):
    """Raised when the configured daily or batch Gemini request budget is exhausted."""


class GeminiQuotaManager:
    """Tracks daily and per-batch Gemini API requests with file-backed persistence."""

    def __init__(
        self,
        *,
        state_path: str | Path | None = None,
        daily_budget: int | None = None,
        batch_budget: int | None = None,
    ) -> None:
        default_path = Path(os.getenv("GEMINI_QUOTA_STATE_PATH", "backend/.gemini_quota_state.json"))
        self.state_path = Path(state_path) if state_path is not None else default_path
        self.daily_budget = daily_budget if daily_budget is not None else int(os.getenv("GEMINI_DAILY_BUDGET", "450"))
        self.batch_budget = batch_budget if batch_budget is not None else int(os.getenv("GEMINI_BATCH_BUDGET", "150"))
        self._lock = threading.Lock()
        self.batch_used = 0
        self.cache_hits = 0
        self.api_requests = 0

    def _today_key(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def _read_state(self) -> dict[str, Any]:
        if not self.state_path.exists():
            return {"date": self._today_key(), "daily_used": 0}
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            if data.get("date") != self._today_key():
                return {"date": self._today_key(), "daily_used": 0}
            return {"date": data["date"], "daily_used": int(data.get("daily_used", 0))}
        except Exception:
            return {"date": self._today_key(), "daily_used": 0}

    def _write_state(self, state: dict[str, Any]) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.state_path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(state), encoding="utf-8")
        tmp_path.replace(self.state_path)

    def _file_lock(self):
        """Cross-process file lock context manager."""
        lock_path = self.state_path.with_suffix(".lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        class _LockCtx:
            def __enter__(_self):
                _self.fh = open(lock_path, "a+b")
                if sys.platform == "win32":
                    import msvcrt
                    msvcrt.locking(_self.fh.fileno(), msvcrt.LK_LOCK, 1)
                else:
                    import fcntl
                    fcntl.flock(_self.fh.fileno(), fcntl.LOCK_EX)
                return _self
            def __exit__(_self, *_args):
                if sys.platform == "win32":
                    import msvcrt
                    _self.fh.seek(0)
                    msvcrt.locking(_self.fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(_self.fh.fileno(), fcntl.LOCK_UN)
                _self.fh.close()
        return _LockCtx()

    def ensure_available(self, count: int = 1) -> None:
        """Check whether `count` requests fit in daily and batch budgets without consuming."""
        with self._lock, self._file_lock():
            state = self._read_state()
            daily_used = state["daily_used"]
            if daily_used + count > self.daily_budget:
                raise QuotaBudgetExceededError(
                    f"Daily Gemini budget exhausted ({daily_used}/{self.daily_budget})."
                )
            if self.batch_used + count > self.batch_budget:
                raise QuotaBudgetExceededError(
                    f"Batch Gemini budget exhausted ({self.batch_used}/{self.batch_budget})."
                )

    def check_and_consume(self, count: int = 1, *, dry_run: bool = False) -> None:
        """Verify budget availability and consume `count` requests (read-only when dry_run=True)."""
        with self._lock, self._file_lock():
            state = self._read_state()
            daily_used = state["daily_used"]
            if daily_used + count > self.daily_budget:
                raise QuotaBudgetExceededError(
                    f"Daily Gemini budget exhausted ({daily_used}/{self.daily_budget})."
                )
            if self.batch_used + count > self.batch_budget:
                raise QuotaBudgetExceededError(
                    f"Batch Gemini budget exhausted ({self.batch_used}/{self.batch_budget})."
                )
            self.batch_used += count
            self.api_requests += count
            if not dry_run:
                state["daily_used"] = daily_used + count
                self._write_state(state)

    def record_cache_hit(self) -> None:
        with self._lock:
            self.cache_hits += 1


_DEFAULT_QUOTA_MANAGER: GeminiQuotaManager | None = None


def get_quota_manager() -> GeminiQuotaManager:
    global _DEFAULT_QUOTA_MANAGER
    if _DEFAULT_QUOTA_MANAGER is None:
        _DEFAULT_QUOTA_MANAGER = GeminiQuotaManager()
    return _DEFAULT_QUOTA_MANAGER


def set_quota_manager(manager: GeminiQuotaManager | None) -> None:
    global _DEFAULT_QUOTA_MANAGER
    _DEFAULT_QUOTA_MANAGER = manager


class GeminiResponseCache:
    """Caches successful, complete Gemini responses keyed by stable SHA-256 input hashes."""

    def __init__(self, *, cache_path: str | Path | None = None) -> None:
        default_path = Path(os.getenv("GEMINI_CACHE_PATH", "backend/.gemini_response_cache.json"))
        self.cache_path = Path(cache_path) if cache_path is not None else default_path
        self._lock = threading.Lock()

    @staticmethod
    def build_key(model_name: str, prompt_version: str, payload: dict[str, Any]) -> str:
        canonical = json.dumps(
            {"model": model_name, "prompt_version": prompt_version, "payload": payload},
            sort_keys=True,
            ensure_ascii=True,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _load(self) -> dict[str, Any]:
        if not self.cache_path.exists():
            return {}
        try:
            return json.loads(self.cache_path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def get(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            data = self._load()
            val = data.get(key)
            return dict(val) if isinstance(val, dict) else None

    def set(self, key: str, response: dict[str, Any], *, dry_run: bool = False) -> None:
        """Persist a successful, complete response (no-op when dry_run=True)."""
        if dry_run:
            return
        with self._lock:
            data = self._load()
            data[key] = response
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self.cache_path.with_suffix(".tmp")
            tmp_path.write_text(json.dumps(data, ensure_ascii=True), encoding="utf-8")
            tmp_path.replace(self.cache_path)
