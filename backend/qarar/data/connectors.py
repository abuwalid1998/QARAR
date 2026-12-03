"""Source connectors and the shared load pipeline (BR-CORE-01..03, B4 integration rules).

Every load, whether a file upload, a SQL extract or a REST pull, goes through the same steps:
parse -> pseudonymise PII (HMAC-SHA-256) -> data-quality rules -> lineage -> ``data_load`` record + audit event.
Critical data-quality failures quarantine the load.

Connectors are **read-only** toward source systems (constraint C-4):

* SQL: one ``SELECT`` / ``WITH`` statement, no statement separators or data-changing keywords, executed on a
  read-only connection (SQLite ``mode=ro``; PostgreSQL ``default_transaction_read_only``), with a row cap. The
  connection URL is never stored: the source names an environment variable (``QARAR_SOURCE_<NAME>_URL``) that the
  platform team provisions from Vault.
* REST: ``GET`` only, to hosts on ``QARAR_REST_ALLOWED_HOSTS`` (no open SSRF), over HTTPS unless explicitly allowed,
  with a timeout and a response-size cap. Credentials are injected by the network layer, not stored here.
"""

from __future__ import annotations

import os
import re
from typing import Any
from urllib.parse import urlparse

import httpx
import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from ..audit import service as audit
from ..core.db import DataLoad, DataSource
from ..core.errors import forbidden, unprocessable
from ..core.security import Principal
from ..core.util import new_id
from . import ingest, quality

MAX_ROWS = 2_000_000
MAX_REST_BYTES = 50 * 1024 * 1024
_FORBIDDEN_SQL = re.compile(r"\b(insert|update|delete|merge|drop|alter|create|truncate|grant|revoke|copy|call|exec|execute|"
                            r"attach|detach|pragma|vacuum)\b", re.I)


def ingest_frame(s: Session, p: Principal, df: pd.DataFrame, *, source: str, entity: str, filename: str,
                 control_total: float | None = None, control_column: str | None = None, connector: str = "file") -> DataLoad:
    if entity not in quality.DEFAULT_RULES:
        raise unprocessable(f"entity must be one of {sorted(quality.DEFAULT_RULES)}")
    load_id = new_id("load")
    canon, lineage = ingest.canonicalise(df, source=source, filename=filename, load_id=load_id)
    lineage["connector"] = connector
    rules = list(quality.DEFAULT_RULES[entity])
    if control_total is not None and control_column:
        rules.append(quality.Rule("RECON-1", "reconciliation", control_column, params={"control_total": control_total}))
    dq = quality.run_rules(canon, rules)
    dl = DataLoad(id=load_id, source=source, entity=entity, filename=filename, rows=len(canon),
                  status="accepted" if dq["passed"] else "quarantined", quality=dq, lineage=lineage, loaded_by=p.username)
    s.add(dl)
    s.flush()
    audit.record(s, p.username, "dataset.loaded", "data_load", load_id,
                 {"source": source, "entity": entity, "rows": len(canon), "status": dl.status, "connector": connector,
                  "sha256": lineage["content_sha256"]})
    return dl


# ------------------------------------------------------------------------------------------------- SQL
def validate_select(sql: str) -> str:
    q = sql.strip().rstrip(";").strip()
    if ";" in q:
        raise unprocessable("Only a single SQL statement is allowed")
    if not re.match(r"^(select|with)\b", q, re.I):
        raise unprocessable("Only SELECT (or WITH ... SELECT) extracts are allowed; connectors are read-only")
    stripped = re.sub(r"'[^']*'", "''", q)  # ignore keywords inside string literals
    if m := _FORBIDDEN_SQL.search(stripped):
        raise unprocessable(f"Keyword '{m.group(0)}' is not allowed in a read-only extract")
    return q


def _readonly_engine(url: str):
    if url.startswith("sqlite"):
        path = url.split("///", 1)[-1]
        return create_engine(f"sqlite:///file:{path}?mode=ro&uri=true")
    if url.startswith("postgresql"):
        return create_engine(url, connect_args={"options": "-c default_transaction_read_only=on"})
    return create_engine(url)


def source_url(name: str) -> str:
    var = f"QARAR_SOURCE_{re.sub(r'[^A-Z0-9]', '_', name.upper())}_URL"
    url = os.environ.get(var)
    if not url:
        raise unprocessable(f"Connection for source '{name}' is not provisioned (environment variable {var})")
    return url


def pull_sql(cfg: dict[str, Any], source_name: str) -> pd.DataFrame:
    q = validate_select(cfg["query"])
    eng = _readonly_engine(source_url(cfg.get("connection", source_name)))
    try:
        with eng.connect() as conn:
            df = pd.read_sql(text(q), conn)
    finally:
        eng.dispose()
    if len(df) > MAX_ROWS:
        raise unprocessable(f"Extract returned {len(df)} rows; the cap is {MAX_ROWS}")
    return df


# ------------------------------------------------------------------------------------------------ REST
_transport: httpx.BaseTransport | None = None  # tests inject a mock transport


def allowed_hosts() -> set[str]:
    return {h.strip().lower() for h in os.environ.get("QARAR_REST_ALLOWED_HOSTS", "").split(",") if h.strip()}


def pull_rest(cfg: dict[str, Any]) -> pd.DataFrame:
    url = cfg["url"]
    u = urlparse(url)
    if u.scheme not in ("https", "http") or (u.scheme == "http" and not cfg.get("allow_http")):
        raise unprocessable("REST sources must use HTTPS")
    if (u.hostname or "").lower() not in allowed_hosts():
        raise forbidden(f"Host '{u.hostname}' is not on the REST allow-list (QARAR_REST_ALLOWED_HOSTS)")
    with httpx.Client(transport=_transport, timeout=30, follow_redirects=False) as c:
        r = c.get(url, params=cfg.get("params") or {})
    if r.status_code != 200:
        raise unprocessable(f"Source returned HTTP {r.status_code}")
    if len(r.content) > MAX_REST_BYTES:
        raise unprocessable("Response too large")
    data: Any = r.json()
    for key in [k for k in (cfg.get("records_path") or "").split(".") if k]:
        data = data[key]
    if not isinstance(data, list):
        raise unprocessable("records_path must point to a list of records")
    return pd.DataFrame(data)


def pull(s: Session, p: Principal, src: DataSource) -> DataLoad:
    if src.kind == "sql":
        df = pull_sql(src.config, src.name)
        fname = f"sql:{src.name}"
    elif src.kind == "rest":
        df = pull_rest(src.config)
        fname = src.config["url"]
    else:
        raise unprocessable(f"Source kind '{src.kind}' cannot be pulled")
    return ingest_frame(s, p, df, source=src.name, entity=src.entity, filename=fname, connector=src.kind,
                        control_total=src.config.get("control_total"), control_column=src.config.get("control_column"))


def to_dict(dl: DataLoad, full: bool = False) -> dict[str, Any]:
    out = {"load_id": dl.id, "source": dl.source, "entity": dl.entity, "filename": dl.filename, "rows": dl.rows,
           "status": dl.status, "loaded_by": dl.loaded_by, "created_at": dl.created_at.isoformat() if dl.created_at else None,
           "critical_failures": (dl.quality or {}).get("critical_failures", []), "warnings": (dl.quality or {}).get("warnings", []),
           "connector": (dl.lineage or {}).get("connector", "file")}
    if full:
        out |= {"quality": dl.quality, "lineage": dl.lineage}
    return out
