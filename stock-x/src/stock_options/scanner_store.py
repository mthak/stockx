from __future__ import annotations

import json
import os
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path
from typing import Any


class ScannerSnapshotStore:
    def __init__(self, directory: str | Path | None = None) -> None:
        self.directory = Path(directory or os.getenv("SCANNER_DATA_DIR", "data/scanner"))
        self.directory.mkdir(parents=True, exist_ok=True)

    def path(self, strategy: str, universe: str, variant: str | None = None) -> Path:
        suffix = f"_{variant}" if variant else ""
        return self.directory / f"{strategy}_{universe}{suffix}.json"

    def save(self, strategy: str, universe: str, payload: dict[str, Any], variant: str | None = None) -> Path:
        output = self.path(strategy, universe, variant)
        temporary = output.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, default=self._default, indent=2), encoding="utf-8")
        temporary.replace(output)
        return output

    def load(self, strategy: str, universe: str, variant: str | None = None) -> dict[str, Any] | None:
        path = self.path(strategy, universe, variant)
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    @staticmethod
    def _default(value: object) -> str:
        if isinstance(value, (date, datetime)):
            return value.isoformat()
        raise TypeError(f"Cannot serialize {type(value).__name__}")

    def save_result(self, result: object, strategy: str, universe: str, variant: str | None = None) -> Path:
        return self.save(strategy, universe, asdict(result), variant)
