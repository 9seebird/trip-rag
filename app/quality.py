"""관리자 전용 품질 검수. 자동 규칙은 의심 사례만 고르고 원본 places를 바꾸지 않는다."""
from __future__ import annotations

import json
import hashlib
from pathlib import Path
from urllib.parse import urlparse

import yaml

from . import verified

ROOT = Path(__file__).resolve().parent.parent
QUESTIONS = ROOT / "eval" / "national_questions.yaml"

# 값 자체를 중복 보관하지 않는다. 검수 후 원천 값이 바뀌면 해시가 달라져 재검수 대상이다.
FIELD_EXPR = {
    "coords": "coalesce(p.lat::text, '?') || ', ' || coalesce(p.lon::text, '?')",
    "event_dates": "coalesce(p.event_start::text, '?') || ' ~ ' || coalesce(p.event_end::text, '?')",
    "indoor": "coalesce(p.indoor::text, '미정')",
    "overview": "coalesce(p.overview, '')",
    "intro": "p.intro_status || ' / ' || coalesce(p.intro_reason, '원인 없음')",
    "usetime": "coalesce(p.usetime, '')",
    "restdate": "coalesce(p.restdate, '')",
    "parking": "coalesce(p.parking, '')",
}

# 제목·좌표·기간의 모순 또는 원천 누락을 알리는 규칙이다. 오류라고 자동 확정하지 않는다.
RULES = (
    ("coords", "좌표 확인", "p.lat IS NULL OR p.lon IS NULL OR p.lat NOT BETWEEN 33 AND 39 OR p.lon NOT BETWEEN 124 AND 132", "p.content_id"),
    ("event_dates", "축제 기간 역전", "p.content_type = 15 AND p.event_start IS NOT NULL AND p.event_end IS NOT NULL AND p.event_end < p.event_start", "p.content_id"),
    ("indoor", "제목·실내 판정 상충", "(p.indoor IS TRUE AND p.title ~ '(해수욕장|산책로|폭포|오름)$') OR (p.indoor IS FALSE AND p.title ~ '(박물관|미술관|전시관|과학관|영화관)$')", "p.content_id"),
    ("overview", "소개글 누락", "p.detail_status = 'done' AND nullif(btrim(coalesce(p.overview, '')), '') IS NULL", "p.content_id"),
    ("intro", "소개정보 미확보", "p.intro_status IN ('failed', 'unavailable')", "p.content_id"),
    ("usetime", "운영시간 원천 누락", "p.intro_status = 'done' AND p.content_type IN (12,14,39) AND nullif(btrim(coalesce(p.usetime, '')), '') IS NULL", "p.content_id"),
    ("restdate", "휴무 원천 누락", "p.intro_status = 'done' AND p.content_type IN (12,14,39) AND nullif(btrim(coalesce(p.restdate, '')), '') IS NULL", "p.content_id"),
    ("parking", "주차 설명 원천 누락", "p.intro_status = 'done' AND p.content_type IN (12,14,39) AND nullif(btrim(coalesce(p.parking, '')), '') IS NULL", "p.content_id"),
    ("usetime", "운영시간 표본 확인", "p.content_type IN (12,14,39) AND nullif(btrim(coalesce(p.usetime, '')), '') IS NOT NULL", "md5(p.content_id::text)"),
    ("restdate", "휴무 표본 확인", "p.content_type IN (12,14,39) AND nullif(btrim(coalesce(p.restdate, '')), '') IS NOT NULL", "md5(p.content_id::text)"),
    ("parking", "주차 설명 표본 확인", "p.content_type IN (12,14,39) AND nullif(btrim(coalesce(p.parking, '')), '') IS NOT NULL", "md5(p.content_id::text)"),
)


def snapshot() -> dict:
    return {"captured_at": None, "questions": [
        {"id": row["id"], "q": row["q"], "expected": row["area_code"],
         "weak": False, "dropped": [], "items": []}
        for row in yaml.safe_load(QUESTIONS.read_text(encoding="utf-8"))]}


def candidate_hash(question: dict, item: dict) -> str:
    raw = json.dumps([question["q"], item["id"], item["title"], item["area"], item["snippet"]],
                     ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def questions(conn) -> dict:
    data = snapshot()
    ids = [q["id"] for q in data["questions"]]
    current = {r["question_id"]: r for r in conn.execute("""SELECT question_id, captured_at,
                           items, weak, dropped_filters FROM quality_question_snapshots
                           WHERE question_id = ANY(%s)""", (ids,)).fetchall()}
    rows = conn.execute("""SELECT question_id, content_id, candidate_hash, verdict, note, judged_at
                           FROM quality_relevance WHERE question_id = ANY(%s)""", (ids,)).fetchall()
    judged = {(r["question_id"], r["content_id"]): dict(r) for r in rows}
    for question in data["questions"]:
        if question["id"] in current:
            fresh = current[question["id"]]
            question.update(items=fresh["items"], weak=fresh["weak"], dropped=fresh["dropped_filters"],
                            captured_at=fresh["captured_at"])
        else:
            question["captured_at"] = data["captured_at"]
        for item in question["items"]:
            previous = judged.get((question["id"], item["id"]))
            item["stale_judgment"] = bool(previous and previous["candidate_hash"] != candidate_hash(question, item))
            item["judgment"] = None if item["stale_judgment"] else previous
        good = sum(item["judgment"] is not None and item["judgment"]["verdict"] == "good"
                   for item in question["items"])
        complete = bool(question["items"]) and all(item["judgment"] is not None and
                   item["judgment"]["verdict"] in ("good", "bad") for item in question["items"])
        question["good_count"] = good
        question["complete"] = complete
        question["evaluable"] = complete and good > 0
    return data


def save_relevance(conn, question_id: str, content_id: int, verdict: str, note: str) -> str:
    if conn.execute("SELECT 1 FROM quality_question_snapshots WHERE question_id = %s",
                    (question_id,)).fetchone() is None:
        return "refresh_required"
    data = questions(conn)
    selected = next(((q, p) for q in data["questions"] if q["id"] == question_id
                     for p in q["items"] if p["id"] == content_id), None)
    if selected is None:
        return "missing"
    question, item = selected
    conn.execute("""INSERT INTO quality_relevance (question_id, content_id, candidate_hash, verdict, note)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (question_id, content_id) DO UPDATE SET
                      candidate_hash = EXCLUDED.candidate_hash, verdict = EXCLUDED.verdict,
                      note = EXCLUDED.note, judged_at = now()""",
                 (question_id, content_id, candidate_hash(question, item), verdict, note.strip()))
    return "ok"


def refresh_question(conn, question_id: str) -> str:
    """관리자가 누른 한 질문만 현재 검색 파이프라인으로 다시 조회한다. LLM 판정은 하지 않는다."""
    source = {q["id"]: q for q in yaml.safe_load(QUESTIONS.read_text(encoding="utf-8"))}
    question = source.get(question_id)
    if not question:
        return "missing"
    recent = conn.execute("""SELECT captured_at > now() - interval '10 minutes' AS recent
                             FROM quality_question_snapshots WHERE question_id = %s""",
                          (question_id,)).fetchone()
    if recent and recent["recent"]:
        return "recent"
    from .search import find as run_find, keyword_search, vector_candidates
    q, area = question["q"], question["area_code"]
    result = run_find(conn, q, limit=5, overrides={"area": area}, use_rerank=False, hybrid=True)
    keyword = keyword_search(conn, q, 5, {"area": area})
    semantic = vector_candidates(conn, q, 5, {"area": area})
    pooled = {}
    for source_name, candidates in (("현재 검색", result["items"]), ("키워드", keyword), ("의미 검색", semantic)):
        for p in candidates:
            cid = p["content_id"]
            if cid not in pooled:
                pooled[cid] = {"id": cid, "title": p["title"], "area": p["area_code"],
                               "snippet": str(p.get("snippet") or "").replace("\n", " ")[:120],
                               "sources": []}
            pooled[cid]["sources"].append(source_name)
    items = list(pooled.values())
    conn.execute("""INSERT INTO quality_question_snapshots
                    (question_id, items, weak, dropped_filters) VALUES (%s, %s::jsonb, %s, %s::jsonb)
                    ON CONFLICT (question_id) DO UPDATE SET
                      captured_at = now(), items = EXCLUDED.items, weak = EXCLUDED.weak,
                      dropped_filters = EXCLUDED.dropped_filters""",
                 (question_id, json.dumps(items, ensure_ascii=False), bool(result["weak"]),
                  json.dumps(result.get("dropped_filters") or [], ensure_ascii=False)))
    return "ok"


def labels(conn) -> tuple[list[dict], int]:
    data = questions(conn)
    kinds = {row["id"]: row.get("kind") for row in yaml.safe_load(QUESTIONS.read_text(encoding="utf-8"))}
    rows = []
    for q in data["questions"]:
        if not q["evaluable"]:
            continue
        rows.append({"id": q["id"], "q": q["q"], "kind": kinds.get(q["id"]),
                     "area_code": q["expected"],
                     "expect": [{"id": p["id"], "title": p["title"]} for p in q["items"]
                                if p["judgment"]["verdict"] == "good"],
                     "reject": [{"id": p["id"], "title": p["title"]} for p in q["items"]
                                if p["judgment"]["verdict"] == "bad"],
                     "reviewed": True})
    return rows, len(data["questions"])


def issue_rows(conn, per_rule: int = 8) -> list[dict]:
    """규칙마다 작은 건수만 읽는다. 해결된 같은 값은 숨기고 값이 바뀌면 다시 보여 준다."""
    conn.execute("SET statement_timeout = '5s'")
    out = []
    for field, label, condition, order in RULES:
        expr = FIELD_EXPR[field]
        sql = f"""SELECT p.content_id, p.title, p.addr, p.area_code,
                         left(({expr})::text, 240) AS value, md5(({expr})::text) AS value_hash,
                         p.list_modified, p.fetched_at, p.intro_checked_at,
                         c.verdict AS last_verdict, c.checked_at AS last_checked_at,
                         c.published_at,
                         c.value_hash AS last_value_hash
                  FROM places p LEFT JOIN quality_field_checks c
                    ON c.content_id = p.content_id AND c.field_name = %s
                  WHERE ({condition}) AND (c.verdict = 'confirmed'
                    AND c.value_hash = md5(({expr})::text)) IS NOT TRUE
                  ORDER BY c.checked_at NULLS FIRST, {order} LIMIT %s"""
        for row in conn.execute(sql, (field, per_rule)).fetchall():
            out.append(dict(row, field_name=field, reason=label,
                            stale=bool(row["last_value_hash"] and row["last_value_hash"] != row["value_hash"])))
    return out


def place(conn, content_id: int) -> dict | None:
    select_fields = ",\n".join(f"({expr})::text AS {field}, md5(({expr})::text) AS {field}_hash"
                                for field, expr in FIELD_EXPR.items())
    row = conn.execute(f"""SELECT p.content_id, p.title, p.addr, p.area_code, p.content_type,
                              p.homepage, p.list_modified, p.fetched_at, p.intro_checked_at,
                              {select_fields} FROM places p WHERE p.content_id = %s""",
                       (content_id,)).fetchone()
    if row is None:
        return None
    checks = [dict(r) for r in conn.execute("""SELECT field_name, value_hash, verdict, source_kind,
                       evidence_url, note, checked_at, corrected_bool, corrected_text, published_at
                       FROM quality_field_checks
                       WHERE content_id = %s""", (content_id,)).fetchall()]
    result = dict(row)
    result["checks"] = {r["field_name"]: dict(r, stale=r["value_hash"] != result[f"{r['field_name']}_hash"])
                        for r in checks}
    return result


def save_field_check(conn, content_id: int, field_name: str, verdict: str,
                     source_kind: str | None, evidence_url: str | None, note: str) -> bool:
    expr = FIELD_EXPR[field_name]
    with conn.transaction():
        row = conn.execute(f"SELECT md5(({expr})::text) AS value_hash FROM places p WHERE p.content_id = %s",
                           (content_id,)).fetchone()
        if row is None:
            return False
        old = conn.execute("""SELECT published_at FROM quality_field_checks
                              WHERE content_id = %s AND field_name = %s FOR UPDATE""",
                           (content_id, field_name)).fetchone()
        conn.execute("""INSERT INTO quality_field_checks
                        (content_id, field_name, value_hash, verdict, source_kind, evidence_url, note)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (content_id, field_name) DO UPDATE SET
                          value_hash = EXCLUDED.value_hash, verdict = EXCLUDED.verdict,
                          source_kind = EXCLUDED.source_kind, evidence_url = EXCLUDED.evidence_url,
                          note = EXCLUDED.note, checked_at = now(), corrected_bool = NULL,
                          corrected_text = NULL, published_at = NULL""",
                     (content_id, field_name, row["value_hash"], verdict, source_kind,
                      evidence_url, note.strip()))
        if old and old["published_at"]:
            verified.bump(conn)
    return True


def publish_correction(conn, content_id: int, field_name: str, value: bool | str) -> str:
    """현재 원문과 검수 해시가 같고 공식 출처가 있는 불일치만 공개한다."""
    if field_name not in verified.FIELDS:
        return "unsupported"
    if field_name == "indoor":
        if type(value) is not bool:
            return "invalid"
    elif type(value) is not str or not value.strip() or len(value.strip()) > 250:
        return "invalid"
    with conn.transaction():
        source = conn.execute(f"""SELECT p.{field_name} AS raw, md5(({FIELD_EXPR[field_name]})::text) AS value_hash
                                  FROM places p WHERE p.content_id = %s FOR UPDATE""",
                              (content_id,)).fetchone()
        if source is None:
            return "missing"
        review = conn.execute("""SELECT value_hash, verdict, source_kind, evidence_url
                                 FROM quality_field_checks WHERE content_id = %s AND field_name = %s FOR UPDATE""",
                              (content_id, field_name)).fetchone()
        if not review or review["value_hash"] != source["value_hash"]:
            return "stale"
        if review["verdict"] != "mismatch" or review["source_kind"] != "official_site" or not review["evidence_url"]:
            return "evidence_required"
        if value == source["raw"] or (isinstance(value, str) and value.strip() == (source["raw"] or "").strip()):
            return "same"
        conn.execute("""UPDATE quality_field_checks SET corrected_bool = %s, corrected_text = %s,
                        published_at = now() WHERE content_id = %s AND field_name = %s""",
                     (value if field_name == "indoor" else None,
                      value.strip() if field_name != "indoor" else None, content_id, field_name))
        verified.bump(conn)
    return "ok"


def retract_correction(conn, content_id: int, field_name: str) -> bool:
    with conn.transaction():
        row = conn.execute("""UPDATE quality_field_checks SET corrected_bool = NULL,
                              corrected_text = NULL, published_at = NULL
                              WHERE content_id = %s AND field_name = %s AND published_at IS NOT NULL
                              RETURNING content_id""", (content_id, field_name)).fetchone()
        if row:
            verified.bump(conn)
    return bool(row)


def evidence_valid(verdict: str, source_kind: str | None, evidence_url: str | None, note: str) -> bool:
    if evidence_url:
        parsed = urlparse(evidence_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return False
    if verdict == "unknown":
        return True
    if source_kind not in ("official_site", "phone", "on_site"):
        return False
    if source_kind == "official_site":
        parsed = urlparse(evidence_url or "")
        return parsed.scheme in ("http", "https") and bool(parsed.netloc)
    return len(note.strip()) >= 8
