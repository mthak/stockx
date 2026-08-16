from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Callable


class JsonDiskCache:
    """Small atomic JSON cache shared by scanner CLI processes."""

    def __init__(self, root: str | Path | None = None) -> None:
        self.root = Path(root or os.getenv("MASSIVE_SCANNER_CACHE_DIR", "data/scanner/cache"))
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, namespace: str, key: Any) -> Path:
        encoded = json.dumps(key, sort_keys=True, separators=(",", ":"), default=str).encode()
        digest = hashlib.sha256(encoded).hexdigest()[:24]
        directory = self.root / namespace
        directory.mkdir(parents=True, exist_ok=True)
        return directory / f"{digest}.json"

    @staticmethod
    def _read(path: Path) -> dict[str, Any] | None:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) and "payload" in value else None
        except (OSError, json.JSONDecodeError):
            return None

    def get_or_fetch(
        self,
        namespace: str,
        key: Any,
        ttl_seconds: float,
        fetch: Callable[[], Any],
        *,
        stale_if_error: bool = True,
    ) -> tuple[Any, str]:
        path = self._path(namespace, key)
        cached = self._read(path)
        now = time.time()
        if cached and now - float(cached.get("created_at", 0)) <= ttl_seconds:
            return cached["payload"], "hit"
        try:
            payload = fetch()
        except Exception:
            if stale_if_error and cached:
                return cached["payload"], "stale"
            raise
        entry = {"created_at": now, "payload": payload}
        temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        temporary.write_text(json.dumps(entry, separators=(",", ":"), default=str), encoding="utf-8")
        temporary.replace(path)
        return payload, "miss"

    def status(self) -> dict[str, Any]:
        files = list(self.root.glob("*/*.json"))
        return {
            "directory": str(self.root),
            "entries": len(files),
            "bytes": sum(path.stat().st_size for path in files),
            "namespaces": {
                directory.name: len(list(directory.glob("*.json")))
                for directory in self.root.iterdir()
                if directory.is_dir()
            },
        }
