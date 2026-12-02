"""Numeric-faithfulness and citation verifier (BR-AST-02, B6 step 5, risk R-3).

Every number in a draft answer must appear in a tool result; every citation must resolve to a
retrieved chunk. Sentences that fail are removed and the failure is logged. Numbers inside
square-bracket citations (run IDs, article numbers) are exempt.
"""

from __future__ import annotations

import re
from typing import Any

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")
NUM = re.compile(r"(?<![\w.])[-−]?\d[\d,]*(?:\.\d+)?")
CITE = re.compile(r"\[[^\]]*\]")
# Sentence boundary: a newline, or end punctuation followed by space and a capital / Arabic letter (so "Min. extra"
# or "1.5" never split a sentence).
SENT = re.compile(r"(\n+|(?<=[.!?؟])\s+(?=[A-Z\u0600-\u06FF•]))")


def _flatten(obj: Any, out: list[float]) -> None:
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        out.append(float(obj))
    elif isinstance(obj, dict):
        for v in obj.values():
            _flatten(v, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _flatten(v, out)
    elif isinstance(obj, str):
        for m in NUM.findall(obj.translate(ARABIC_DIGITS)):
            try:
                out.append(float(m.replace(",", "").replace("−", "-")))
            except ValueError:
                pass


def tool_numbers(tool_results: list[Any]) -> list[float]:
    out: list[float] = []
    _flatten(tool_results, out)
    return out


def _supported(x: float, decimals: int, pool: list[float]) -> bool:
    for v in pool:
        for cand in (v, v * 100, v / 100):  # shares shown as percentages and vice versa
            if round(cand, decimals) == round(x, decimals) or abs(cand - x) <= 0.5 * 10 ** (-decimals) + 1e-9:
                return True
    return False


def numbers_in(text: str) -> list[tuple[float, int]]:
    clean = CITE.sub(" ", text.translate(ARABIC_DIGITS))
    out = []
    for m in NUM.findall(clean):
        s = m.replace(",", "").replace("−", "-")
        dec = len(s.split(".")[1]) if "." in s else 0
        try:
            out.append((float(s), dec))
        except ValueError:
            continue
    return out


def verify(answer: str, tool_results: list[Any], allowed_chunks: set[str] | None = None) -> dict[str, Any]:
    pool = tool_numbers(tool_results)
    kept: list[str] = []
    removed: list[dict[str, Any]] = []
    parts = SENT.split(answer)  # [sentence, separator, sentence, separator, ...]
    for i in range(0, len(parts), 2):
        sent, sep = parts[i], parts[i + 1] if i + 1 < len(parts) else ""
        if not sent.strip():
            kept.append(sep)
            continue
        bad = [x for x, d in numbers_in(sent) if not _supported(x, d, pool)]
        bad_cites = []
        if allowed_chunks is not None:
            for c in re.findall(r"\[doc:([^\]]+)\]", sent):
                if c not in allowed_chunks:
                    bad_cites.append(c)
        if bad or bad_cites:
            removed.append({"sentence": sent, "unsupported_numbers": bad, "unresolved_citations": bad_cites})
        else:
            kept.append(sent + sep)
    return {"answer": "".join(kept).strip(), "removed": removed, "numbers_checked": len(numbers_in(answer)),
            "faithful": not removed}
