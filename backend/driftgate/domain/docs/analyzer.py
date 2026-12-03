import math
import re
from collections import Counter
from typing import Any


def _tokens(text: str) -> list[str]:
    return [t.lower() for t in re.findall(r"[a-zA-Z0-9_]+", text)]


def rank_changelog_chunks(
    changelog_text: str,
    *,
    query_tokens: list[str],
    top_k: int = 5,
) -> list[str]:
    """Pure-Python BM25 ranking over changelog paragraphs/lines against drifted field tokens."""
    chunks = [c.strip() for c in re.split(r"\n+|(?<=[.;])\s+", changelog_text) if c.strip()]
    if not chunks or not query_tokens:
        return chunks[:top_k]

    docs = [_tokens(c) for c in chunks]
    n_docs = len(docs)
    avgdl = sum(len(d) for d in docs) / max(n_docs, 1)

    df: Counter[str] = Counter()
    for d in docs:
        for tok in set(d):
            df[tok] += 1

    k1, b = 1.5, 0.75
    q_set = set(_tokens(" ".join(query_tokens)))
    scored: list[tuple[float, str]] = []
    for chunk, d in zip(chunks, docs, strict=False):
        tf = Counter(d)
        dl = len(d)
        score = 0.0
        for q in q_set:
            if tf[q] == 0:
                continue
            idf = math.log((n_docs - df[q] + 0.5) / (df[q] + 0.5) + 1.0)
            num = tf[q] * (k1 + 1)
            den = tf[q] + k1 * (1 - b + b * dl / max(avgdl, 1.0))
            score += idf * (num / max(den, 1e-9))
        scored.append((score, chunk))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [c for s, c in scored[:top_k] if s > 0] or chunks[:top_k]


def extract_declared_changes_heuristic(chunks: list[str]) -> list[dict[str, str]]:
    """Extract structured DeclaredChange entries deterministically from changelog text."""
    changes: list[dict[str, str]] = []
    rename_pat = (
        r"['\"`]([a-zA-Z0-9_.]+)['\"`]\s+"
        r"(?:is now emitted as|renamed to|->|replaced by)\s+"
        r"['\"`]([a-zA-Z0-9_.]+)['\"`]"
    )
    for chunk in chunks:
        # Match patterns like: "'succeeded' ... 'paid'" or "X replaced by Y"
        m_rename = re.search(rename_pat, chunk, re.I)
        if m_rename:
            changes.append(
                {
                    "kind": "rename",
                    "from": m_rename.group(1),
                    "to": m_rename.group(2),
                    "note": chunk[:160],
                }
            )
            continue
        m_nested = re.search(
            r"([a-zA-Z0-9_]+)\s+(?:and\s+[a-zA-Z0-9_]+\s+)?nested under\s+([a-zA-Z0-9_.]+)",
            chunk,
            re.I,
        )
        if m_nested:
            changes.append(
                {
                    "kind": "nest",
                    "from": m_nested.group(1),
                    "to": m_nested.group(2),
                    "note": chunk[:160],
                }
            )
    return changes


def check_docs_agreement(
    *,
    diff_report: dict[str, Any],
    declared_changes: list[dict[str, str]],
) -> tuple[bool, bool]:
    """Return (agrees, undocumented_mismatch) comparing observed diff vs changelog."""
    has_drift = bool(diff_report.get("missing_fields") or diff_report.get("type_changed"))
    if not declared_changes:
        return False, has_drift

    obs_parts: list[str] = []
    for m in diff_report.get("missing_fields", []):
        obs_parts.append(str(m.get("field", "")))
        obs_parts.extend(str(p) for p in m.get("expected_paths", []))
    for tc in diff_report.get("type_changed", []):
        obs_parts.append(str(tc.get("field", "")))
        obs_parts.append(str(tc.get("path", "")))
    for ap in diff_report.get("added_paths", []):
        obs_parts.append(str(ap.get("path", "")))
        obs_parts.append(str(ap.get("sample", "")))
    for v in (diff_report.get("sample_values") or {}).values():
        obs_parts.append(str(v))

    obs_tokens = set(_tokens(" ".join(obs_parts)))

    for dc in declared_changes:
        dc_tokens = set(_tokens(f"{dc.get('from', '')} {dc.get('to', '')} {dc.get('note', '')}"))
        if obs_tokens & dc_tokens:
            return True, False
    return False, True
