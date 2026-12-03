import re
from dataclasses import dataclass
from typing import Any

from driftgate.domain.diffing.profiles import infer_value_shape, ks_statistic
from driftgate.domain.dsl.path import resolve_path

SYNONYM_GROUPS = [
    {"amount", "total", "value", "price", "sum", "cents"},
    {"customer", "client", "buyer", "user", "account"},
    {"charge", "payment", "transaction", "txn", "order"},
    {"created", "occurred", "timestamp", "time", "date"},
    {"id", "identifier", "ref", "key"},
    {"status", "state", "phase"},
]

WEIGHTS = {
    "name_sim": 0.30,
    "context_sim": 0.15,
    "type_compat": 0.20,
    "profile_sim": 0.35,
}
ACCEPT_SCORE_MIN = 0.72
ACCEPT_MARGIN_MIN = 0.12


@dataclass(frozen=True)
class CandidateScore:
    path: str
    score: float
    signals: dict[str, float]


@dataclass(frozen=True)
class CartographerResult:
    resolved_all: bool
    proposed_mapping: dict[str, Any]
    field_evidence: dict[str, dict[str, Any]]
    unresolved_fields: dict[str, list[CandidateScore]]
    provisional_ordering_paths: list[str]


def _tokenize(text: str) -> list[str]:
    # Split camelCase, snake_case, and dotted paths
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", text)
    parts = [p.lower() for p in re.split(r"[^a-zA-Z0-9]+", s) if p and p != "$"]
    return parts


def _expand_synonyms(tokens: set[str]) -> set[str]:
    expanded = set(tokens)
    for grp in SYNONYM_GROUPS:
        if tokens & grp:
            expanded |= grp
    return expanded


def _jaro_winkler(s1: str, s2: str) -> float:
    if s1 == s2:
        return 1.0
    len1, len2 = len(s1), len(s2)
    if len1 == 0 or len2 == 0:
        return 0.0
    match_dist = max(len1, len2) // 2 - 1
    if match_dist < 0:
        match_dist = 0

    m1 = [False] * len1
    m2 = [False] * len2
    matches = 0
    for i in range(len1):
        start = max(0, i - match_dist)
        end = min(i + match_dist + 1, len2)
        for j in range(start, end):
            if not m2[j] and s1[i] == s2[j]:
                m1[i] = True
                m2[j] = True
                matches += 1
                break
    if matches == 0:
        return 0.0

    t = 0
    k = 0
    for i in range(len1):
        if m1[i]:
            while not m2[k]:
                k += 1
            if s1[i] != s2[k]:
                t += 1
            k += 1
    transpositions = t / 2.0
    jaro = (matches / len1 + matches / len2 + (matches - transpositions) / matches) / 3.0

    prefix = 0
    for c1, c2 in zip(s1, s2, strict=False):
        if c1 == c2 and prefix < 4:
            prefix += 1
        else:
            break
    return round(jaro + 0.1 * prefix * (1.0 - jaro), 4)


def _name_similarity(canonical_field: str, old_paths: list[str], candidate_path: str) -> float:
    # Compare canonical field name + old leaf names against candidate leaf tokens
    cand_leaf_parts = _tokenize(candidate_path.split(".")[-1])
    best = 0.0
    targets = [canonical_field] + [p.split(".")[-1] for p in old_paths]
    for tgt in targets:
        tgt_parts = _tokenize(tgt)
        # Strip unit suffix hints like _cents when matching renamed field
        tgt_clean = [t for t in tgt_parts if t not in {"cents"}] or tgt_parts
        jw = _jaro_winkler("".join(tgt_clean), "".join(cand_leaf_parts))

        t_exp = _expand_synonyms(set(tgt_clean))
        c_exp = _expand_synonyms(set(cand_leaf_parts))
        jacc = len(t_exp & c_exp) / max(len(t_exp | c_exp), 1)

        # Also check parent.leaf joined match (e.g., customer_id vs customer.id)
        last2 = _tokenize(".".join(candidate_path.split(".")[-2:]))
        jacc2 = len(set(tgt_parts) & set(last2)) / max(len(set(tgt_parts) | set(last2)), 1)
        jw2 = _jaro_winkler("".join(tgt_parts), "".join(last2))

        score = max(0.55 * jw + 0.45 * jacc, 0.55 * jw2 + 0.45 * jacc2)
        if score > best:
            best = score
    return round(best, 4)


def _context_similarity(old_paths: list[str], candidate_path: str) -> float:
    cand_anc = set(_tokenize(".".join(candidate_path.split(".")[:-1])))
    if not old_paths:
        return 0.5
    best = 0.0
    for op in old_paths:
        old_anc = set(_tokenize(".".join(op.split(".")[:-1])))
        if not old_anc and not cand_anc:
            best = max(best, 1.0)
        elif old_anc or cand_anc:
            best = max(best, len(old_anc & cand_anc) / max(len(old_anc | cand_anc), 1))
    return round(best, 4)


def _expected_kind(field_name: str, field_schema: dict[str, Any]) -> str:
    if field_name == "occurred_at" or field_schema.get("format") == "date-time":
        return "datetime"
    t = field_schema.get("type")
    if t == "integer":
        return "int"
    if t == "number":
        return "float"
    if "enum" in field_schema:
        return "enum"
    return "str"


def _type_compatibility(expected: str, values: list[Any]) -> float:
    if not values:
        return 0.0
    shapes = {infer_value_shape(v) for v in values if v is not None}
    if not shapes:
        return 0.0
    if expected == "int":
        if shapes <= {"int"}:
            return 1.0
        if shapes <= {"digit_str", "decimal_str", "float"}:
            return 0.6
        return 0.0
    if expected == "datetime":
        if shapes <= {"epoch_s", "epoch_ms", "iso8601"}:
            return 1.0
        return 0.0
    if expected == "enum":
        if all(isinstance(v, str) for v in values if v is not None):
            return 0.7
        return 0.0
    if all(isinstance(v, str) for v in values if v is not None):
        return 1.0
    return 0.0


def _profile_similarity(
    field_name: str,
    expected: str,
    values: list[Any],
    hist_profile: dict[str, Any] | None,
) -> float:
    if not values:
        return 0.0
    shapes = [infer_value_shape(v) for v in values if v is not None]
    if not shapes:
        return 0.0

    if expected == "datetime":
        ok = sum(1 for sh in shapes if sh in {"epoch_s", "epoch_ms", "iso8601"})
        return round(ok / len(shapes), 4)

    if expected == "int":
        nums = []
        for v in values:
            if isinstance(v, int) and not isinstance(v, bool):
                nums.append(float(v))
            elif isinstance(v, str):
                try:
                    nums.append(float(v))
                except ValueError:
                    pass
        if not nums:
            return 0.0
        if hist_profile and hist_profile.get("numeric_sample"):
            hist_nums = hist_profile["numeric_sample"]
            ks_sim = max(0.0, 1.0 - ks_statistic(nums, hist_nums))
            hist_med = hist_profile.get("median") or 0
            cand_med = sorted(nums)[len(nums) // 2]
            if (len(nums) < 10 or len(hist_nums) < 15) and hist_med > 0:
                ratio = cand_med / hist_med
                mag_sim = 0.75 if 0.1 <= ratio <= 10.0 else 0.1
                return round(max(ks_sim, mag_sim), 4)
            return round(ks_sim, 4)
        return 0.8 if all(n > 0 for n in nums) else 0.5

    if hist_profile and hist_profile.get("dominant_shape"):
        dom = hist_profile["dominant_shape"]
        if dom.startswith("id:") and shapes[0].startswith("id:"):
            dom_pref = dom.split(":")[1]
            cand_pref = shapes[0].split(":")[1]
            return 1.0 if dom_pref == cand_pref else 0.35
        if expected == "enum" and hist_profile.get("top_values"):
            hist_set = set(hist_profile["top_values"])
            cand_set = {str(v) for v in values if v is not None}
            return round(len(hist_set & cand_set) / max(len(hist_set | cand_set), 1), 4)
    return 0.65


def _hungarian_maximize(matrix: list[list[float]]) -> list[tuple[int, int]]:
    """Exact Kuhn-Munkres assignment maximizing total weight on rectangular matrix."""
    if not matrix or not matrix[0]:
        return []
    n_rows = len(matrix)
    n_cols = len(matrix[0])
    size = max(n_rows, n_cols)
    max_val = max(max(row) for row in matrix)
    # Pad to square cost matrix (minimize max_val - val)
    cost = [[max_val for _ in range(size)] for _ in range(size)]
    for i in range(n_rows):
        for j in range(n_cols):
            cost[i][j] = max_val - matrix[i][j]

    u = [0.0] * (size + 1)
    v = [0.0] * (size + 1)
    p = [0] * (size + 1)
    way = [0] * (size + 1)

    for i in range(1, size + 1):
        p[0] = i
        j0 = 0
        minv = [float("inf")] * (size + 1)
        used = [False] * (size + 1)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = float("inf")
            j1 = 0
            for j in range(1, size + 1):
                if not used[j]:
                    cur = cost[i0 - 1][j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j] = cur
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j
            for j in range(size + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break

    assignments: list[tuple[int, int]] = []
    for j in range(1, size + 1):
        if p[j] > 0 and p[j] <= n_rows and j <= n_cols:
            assignments.append((p[j] - 1, j - 1))
    return assignments


def _infer_transforms(
    expected: str, values: list[Any], existing_transforms: list[dict]
) -> list[dict]:
    shapes = {infer_value_shape(v) for v in values if v is not None}
    if expected == "datetime":
        fmts: list[str] = []
        if "epoch_s" in shapes:
            fmts.append("epoch_s")
        if "epoch_ms" in shapes:
            fmts.append("epoch_ms")
        if "iso8601" in shapes:
            fmts.append("iso8601")
        return [
            {"op": "parse_datetime", "formats": fmts or ["epoch_s", "epoch_ms", "iso8601"]},
            {"op": "to_iso"},
        ]
    if expected == "int":
        if shapes <= {"int"}:
            return []
        if shapes <= {"digit_str"}:
            return [{"op": "to_int"}]
    return list(existing_transforms)


def match_drifted_fields(
    *,
    active_mapping: dict[str, Any],
    canonical_schema: dict[str, Any],
    payloads: list[dict[str, Any]],
    diff_report: dict[str, Any],
    profiles: dict[str, dict[str, Any]] | None = None,
    ordering_key_paths: list[str] | None = None,
) -> CartographerResult:
    """Deterministic instance-based schema matcher (zero LLM calls)."""
    fields = active_mapping.get("fields", {})
    props = canonical_schema.get("properties", {})
    missing = [m["field"] for m in diff_report.get("missing_fields", [])]
    type_changed = [tc["field"] for tc in diff_report.get("type_changed", [])]

    unresolved_names = sorted(set(missing + type_changed))
    added_paths = [a["path"] for a in diff_report.get("added_paths", [])]
    # Also include paths of type_changed fields as candidates
    for tc in diff_report.get("type_changed", []):
        if tc["path"] not in added_paths:
            added_paths.append(tc["path"])

    if not unresolved_names:
        return CartographerResult(
            resolved_all=True,
            proposed_mapping=active_mapping,
            field_evidence={},
            unresolved_fields={},
            provisional_ordering_paths=list(ordering_key_paths or []),
        )

    # Collect sample values per candidate path
    path_values: dict[str, list[Any]] = {}
    for cp in added_paths:
        vals: list[Any] = []
        for p in payloads:
            ok, val = resolve_path(p, cp)
            if ok and val is not None:
                vals.append(val)
        path_values[cp] = vals

    score_matrix: list[list[float]] = []
    detailed_scores: dict[str, list[CandidateScore]] = {}

    for fname in unresolved_names:
        old_paths = fields.get(fname, {}).get("from", [])
        f_schema = props.get(fname, {})
        expected = _expected_kind(fname, f_schema)
        hist = (profiles or {}).get(fname)

        row_scores: list[float] = []
        cand_list: list[CandidateScore] = []
        for cp in added_paths:
            vals = path_values[cp]
            s_name = _name_similarity(fname, old_paths, cp)
            s_ctx = _context_similarity(old_paths, cp)
            s_type = _type_compatibility(expected, vals)
            s_prof = _profile_similarity(fname, expected, vals, hist)

            total = round(
                WEIGHTS["name_sim"] * s_name
                + WEIGHTS["context_sim"] * s_ctx
                + WEIGHTS["type_compat"] * s_type
                + WEIGHTS["profile_sim"] * s_prof,
                4,
            )
            if s_type == 0.0:
                total = round(total * 0.25, 4)

            row_scores.append(total)
            cand_list.append(
                CandidateScore(
                    path=cp,
                    score=total,
                    signals={
                        "name": s_name,
                        "context": s_ctx,
                        "type": s_type,
                        "profile": s_prof,
                    },
                )
            )
        score_matrix.append(row_scores)
        cand_list.sort(key=lambda c: c.score, reverse=True)
        detailed_scores[fname] = cand_list[:3]

    assignments = _hungarian_maximize(score_matrix) if added_paths else []

    new_mapping = {
        "dsl": active_mapping.get("dsl", "driftgate.map/1"),
        "fields": {k: dict(v) for k, v in fields.items()},
    }
    evidence: dict[str, dict[str, Any]] = {}
    still_unresolved: dict[str, list[CandidateScore]] = {}

    assigned_map = dict(assignments)
    for row_idx, fname in enumerate(unresolved_names):
        col_idx = assigned_map.get(row_idx)
        cands = detailed_scores[fname]
        if col_idx is None or not added_paths:
            still_unresolved[fname] = cands
            continue

        chosen_path = added_paths[col_idx]
        chosen_score = score_matrix[row_idx][col_idx]
        runner_up = max(
            (score_matrix[row_idx][j] for j in range(len(added_paths)) if j != col_idx),
            default=0.0,
        )
        margin = round(chosen_score - runner_up, 4)

        f_schema = props.get(fname, {})
        expected = _expected_kind(fname, f_schema)
        vals = path_values[chosen_path]
        shapes = {infer_value_shape(v) for v in vals}

        # Require LLM for non-trivial coercions (decimal strings, enum renames)
        needs_llm_coercion = (expected == "int" and "decimal_str" in shapes) or (expected == "enum")

        if (
            chosen_score >= ACCEPT_SCORE_MIN
            and margin >= ACCEPT_MARGIN_MIN
            and not needs_llm_coercion
        ):
            old_from = list(new_mapping["fields"][fname].get("from", []))
            if chosen_path not in old_from:
                old_from.append(chosen_path)
            existing_tx = list(new_mapping["fields"][fname].get("transforms", []))
            tx = _infer_transforms(expected, vals, existing_tx)
            # Keep parse_datetime additive formats if existing
            if expected == "datetime" and existing_tx:
                old_fmts = existing_tx[0].get("formats", []) if existing_tx else []
                merged_fmts = list(dict.fromkeys(old_fmts + tx[0].get("formats", [])))
                tx = [{"op": "parse_datetime", "formats": merged_fmts}, {"op": "to_iso"}]

            new_mapping["fields"][fname] = {
                "from": old_from,
                **({"transforms": tx} if tx else {}),
            }
            cand_obj = next(c for c in cands if c.path == chosen_path)
            evidence[fname] = {
                "origin": "heuristic",
                "matched_path": chosen_path,
                "score": chosen_score,
                "margin": margin,
                "signals": cand_obj.signals,
            }
        else:
            still_unresolved[fname] = cands

    # Compute provisional ordering paths if ordering key field itself drifted
    provisional_ordering = list(ordering_key_paths or [])
    for fname, ev in evidence.items():
        old_from = fields.get(fname, {}).get("from", [])
        if any(p in provisional_ordering for p in old_from):
            mp = ev["matched_path"]
            if mp not in provisional_ordering:
                provisional_ordering.append(mp)

    return CartographerResult(
        resolved_all=len(still_unresolved) == 0,
        proposed_mapping=new_mapping,
        field_evidence=evidence,
        unresolved_fields=still_unresolved,
        provisional_ordering_paths=provisional_ordering,
    )
