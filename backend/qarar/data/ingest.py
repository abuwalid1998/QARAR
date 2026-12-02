"""TS-03 ingest-svc: file parsers, pseudonymisation and lineage (BR-CORE-01/02, B4).

Supports CSV, XLSX, JSON and ISO 20022 (pacs.008 / pacs.009 credit transfers, camt.053 statements).
Customer identifiers are pseudonymised at ingestion with keyed HMAC-SHA-256.
"""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import xml.etree.ElementTree as ET
from typing import Any

import pandas as pd

from ..core.config import get_settings
from ..core.util import sha256_hex, utcnow

PII_COLUMNS = {"customer_id", "customer_name", "national_id", "iban", "account_number", "debtor_account",
               "creditor_account"}
TRANSFORM_VERSION = "ingest/1.0.0"


def pseudonymise(value: str, key: str | None = None) -> str:
    k = (key or get_settings().pseudonym_key).encode()
    return "PSN_" + hmac.new(k, str(value).encode(), hashlib.sha256).hexdigest()[:20]


def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _find(el: ET.Element, path: str) -> str | None:
    cur: ET.Element | None = el
    for part in path.split("/"):
        if cur is None:
            return None
        cur = next((c for c in cur if _strip_ns(c.tag) == part), None)
    return cur.text if cur is not None else None


def parse_iso20022(xml_bytes: bytes) -> pd.DataFrame:
    root = ET.fromstring(xml_bytes)
    doc = next(iter(root)) if _strip_ns(root.tag) == "Document" else root
    msg = _strip_ns(doc.tag)
    rows: list[dict[str, Any]] = []
    if msg in ("FIToFICstmrCdtTrf", "FICdtTrf"):  # pacs.008 / pacs.009
        for tx in (e for e in doc.iter() if _strip_ns(e.tag) == "CdtTrfTxInf"):
            amt_el = next((e for e in tx.iter() if _strip_ns(e.tag) == "IntrBkSttlmAmt"), None)
            rows.append({
                "payment_id": _find(tx, "PmtId/EndToEndId") or _find(tx, "PmtId/TxId"),
                "amount": float(amt_el.text) if amt_el is not None and amt_el.text else None,
                "currency": amt_el.get("Ccy") if amt_el is not None else None,
                "debtor_inst": _find(tx, "DbtrAgt/FinInstnId/BICFI"),
                "creditor_inst": _find(tx, "CdtrAgt/FinInstnId/BICFI"),
                "debtor_account": _find(tx, "DbtrAcct/Id/IBAN"),
                "creditor_account": _find(tx, "CdtrAcct/Id/IBAN"),
                "priority": (_find(tx, "PmtTpInf/InstrPrty") or "NORM").replace("HIGH", "high").replace("NORM", "normal"),
                "message_type": "pacs.008" if msg == "FIToFICstmrCdtTrf" else "pacs.009",
            })
    elif msg == "BkToCstmrStmt":  # camt.053
        for ntry in (e for e in doc.iter() if _strip_ns(e.tag) == "Ntry"):
            amt_el = next((e for e in ntry if _strip_ns(e.tag) == "Amt"), None)
            rows.append({
                "entry_ref": _find(ntry, "NtryRef"),
                "amount": float(amt_el.text) if amt_el is not None and amt_el.text else None,
                "currency": amt_el.get("Ccy") if amt_el is not None else None,
                "direction": _find(ntry, "CdtDbtInd"),
                "booking_date": _find(ntry, "BookgDt/Dt"),
                "message_type": "camt.053",
            })
    else:
        raise ValueError(f"unsupported ISO 20022 message: {msg}")
    return pd.DataFrame(rows)


def parse_file(filename: str, content: bytes) -> pd.DataFrame:
    name = filename.lower()
    if name.endswith(".csv"):
        return pd.read_csv(io.BytesIO(content))
    if name.endswith((".xlsx", ".xls")):
        return pd.read_excel(io.BytesIO(content))
    if name.endswith(".json"):
        data = json.loads(content)
        return pd.DataFrame(data if isinstance(data, list) else data.get("records", []))
    if name.endswith(".xml"):
        return parse_iso20022(content)
    raise ValueError(f"unsupported file type: {filename}")


def canonicalise(df: pd.DataFrame, *, source: str, filename: str, load_id: str) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Pseudonymise PII and attach BCBS 239 lineage for every canonical field."""
    out = df.copy()
    pseudonymised = [c for c in out.columns if c in PII_COLUMNS]
    for c in pseudonymised:
        out[c] = out[c].map(lambda v: pseudonymise(v) if pd.notna(v) else v)
    lineage = {
        "source_system": source, "file": filename, "load_batch": load_id, "transformation": TRANSFORM_VERSION,
        "loaded_at": utcnow().isoformat(), "content_sha256": sha256_hex(out.to_csv(index=False)),
        "fields": {c: {"source_field": c, "pseudonymised": c in pseudonymised} for c in out.columns},
    }
    return out, lineage
