"""Immutable input snapshots (B2 conventions, NFR-T-10).

Every run freezes its inputs before any model runs. The snapshot is serialised canonically and keyed
by its SHA-256, so a re-execution with the same snapshot, model versions, seed and solver version
returns identical results.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from ..core.config import get_settings
from ..core.util import canonical_json, sha256_hex


def _serialise(obj: Any) -> Any:
    if isinstance(obj, pd.DataFrame):
        return {"__frame__": True, "columns": list(obj.columns), "data": json.loads(obj.to_json(orient="values"))}
    if isinstance(obj, dict):
        return {k: _serialise(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_serialise(v) for v in obj]
    return obj


def freeze(inputs: dict[str, Any]) -> tuple[str, str]:
    """Write the snapshot to the snapshot store; return (sha256, path)."""
    body = canonical_json(_serialise(inputs))
    digest = sha256_hex(body)
    d = get_settings().snapshot_dir
    d.mkdir(parents=True, exist_ok=True)
    path = Path(d) / f"{digest}.json"
    if not path.exists():
        path.write_text(body, encoding="utf-8")
    return digest, str(path)


def load(digest: str) -> dict[str, Any]:
    path = get_settings().snapshot_dir / f"{digest}.json"
    body = path.read_text(encoding="utf-8")
    if sha256_hex(body) != digest:
        raise ValueError("snapshot integrity check failed")
    return json.loads(body)
