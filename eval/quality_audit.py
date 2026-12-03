"""운영 관광정보의 전국 범위 품질을 읽기 전용 집계로 점검한다.

장소 원본이나 API 로그 전체를 가져오지 않는다. 유형·지역 집계와 유형별
최대 3건의 실패 사례만 읽으며, TourAPI·LLM을 호출하지 않는다.

    docker compose -f docker-compose.prod.yml --profile tools run --rm -T ingest \
        python -m eval.quality_audit --days 30 --sample 12
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from app.extract import AREA_NAME
from ingest.db import connect

KST = timezone(timedelta(hours=9))
LABELS = Path(__file__).with_name("labels.yaml")
TYPE_NAME = {12: "관광지", 14: "문화시설", 15: "축제·행사", 28: "레포츠", 39: "음식점"}

TYPE_SQL = """
SELECT content_type, count(*) AS total,
       count(overview) AS overview, count(usetime) AS hours,
       count(restdate) AS restdate, count(parking) AS parking,
       count(*) FILTER (WHERE lat IS NULL OR lon IS NULL) AS missing_coords,
       count(*) FILTER (WHERE detail_status='failed') AS detail_failed,
       count(*) FILTER (WHERE intro_status='unavailable') AS intro_unavailable,
       count(*) FILTER (WHERE intro_status='failed' AND intro_reason IS NOT NULL) AS intro_failed,
       count(*) FILTER (WHERE intro_status='failed' AND intro_reason IS NULL) AS intro_legacy,
       count(*) FILTER (WHERE intro_status='done') AS intro_done
FROM places GROUP BY content_type ORDER BY content_type
"""
AREA_SQL = """
SELECT area_code, count(*) AS total, count(overview) AS overview,
       count(parking) AS parking,
       count(*) FILTER (WHERE intro_status='unavailable') AS intro_unavailable,
       count(*) FILTER (WHERE intro_status='failed') AS intro_failed
FROM places GROUP BY area_code ORDER BY area_code
"""
INDEX_SQL = """
SELECT model, count(DISTINCT content_id) AS indexed_places, count(*) AS chunks
FROM chunks GROUP BY model ORDER BY model
"""
CALL_SQL = """
SELECT count(*) AS calls, count(*) FILTER (WHERE NOT ok) AS errors,
       max(ts) AS last_call
FROM api_calls
WHERE api='tour' AND op='detailIntro2'
  AND ts >= now() - (%s * interval '1 day')
"""
ERROR_SQL = """
SELECT coalesce(nullif(split_part(note, ' ', 1), ''), '(빈 기록)') AS code,
       count(*) AS calls
FROM api_calls
WHERE api='tour' AND op='detailIntro2' AND NOT ok
  AND ts >= now() - (%s * interval '1 day')
GROUP BY 1 ORDER BY calls DESC LIMIT 10
"""
SAMPLE_SQL = """
WITH ranked AS (
  SELECT content_id, content_type, area_code, title, intro_status, intro_reason, intro_tries,
         row_number() OVER (PARTITION BY content_type ORDER BY content_id) AS rn
  FROM places WHERE intro_status IN ('failed', 'unavailable')
)
SELECT content_id, content_type, area_code, title, intro_status, intro_reason, intro_tries
FROM ranked WHERE rn <= 3 ORDER BY rn, content_type, content_id LIMIT %s
"""


def collect(conn, days: int, sample: int) -> dict:
    if not 1 <= days <= 90 or not 0 <= sample <= 20:
        raise ValueError("days는 1~90, sample은 0~20이어야 합니다")
    conn.execute("SET TRANSACTION READ ONLY")
    conn.execute("SET LOCAL statement_timeout = '10s'")
    return {
        "types": conn.execute(TYPE_SQL).fetchall(),
        "areas": conn.execute(AREA_SQL).fetchall(),
        "indexes": conn.execute(INDEX_SQL).fetchall(),
        "recent_calls": conn.execute(CALL_SQL, (days,)).fetchone(),
        "recent_errors": conn.execute(ERROR_SQL, (days,)).fetchall(),
        "samples": conn.execute(SAMPLE_SQL, (sample,)).fetchall() if sample else [],
    }


def pct(part: int, whole: int) -> str:
    return f"{part / whole * 100:.1f}%" if whole else "—"


def render(data: dict, *, days: int, reviewed: int, labels: int) -> str:
    kinds = data["types"]
    total = sum(r["total"] for r in kinds)
    failed = sum(r["intro_failed"] for r in kinds)
    unavailable = sum(r["intro_unavailable"] for r in kinds)
    legacy = sum(r["intro_legacy"] for r in kinds)
    lines = [f"# 전국 관광정보 품질 점검 · {datetime.now(KST):%Y-%m-%d %H:%M} KST", "",
             f"장소 {total:,}건 · 원천 소개정보 없음 {unavailable:,}건 · "
             f"API 오류 {failed:,}건 · 과거 미분류 {legacy:,}건 · "
             f"검색 정답 검수 {reviewed}/{labels}개", "",
             "## 유형별 수집", "",
             "| 유형 | 장소 | 소개글 | 운영시간 | 휴무 | 주차 | 원천 없음 | API 오류 | 과거 미분류 |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for r in kinds:
        lines.append(f"| {TYPE_NAME.get(r['content_type'], r['content_type'])} | {r['total']:,} | "
                     f"{r['overview']:,} | {r['hours']:,} | {r['restdate']:,} | "
                     f"{r['parking']:,} | {r['intro_unavailable']:,} | {r['intro_failed']:,} | "
                     f"{r['intro_legacy']:,} |")
    lines += ["", "운영시간·휴무·주차의 빈칸은 원천 자료에 값이 없을 수도 있습니다. "
              "항목별 건수를 오류 건수로 해석하지 마세요.", "", "## 지역별 범위", "",
              "| 지역 | 장소 | 소개글 비율 | 주차정보 비율 | 원천 없음 | API 오류·과거 미분류 |",
              "|---|---:|---:|---:|---:|---:|"]
    for r in data["areas"]:
        lines.append(f"| {AREA_NAME.get(r['area_code'], r['area_code'])} | {r['total']:,} | "
                     f"{pct(r['overview'], r['total'])} | {pct(r['parking'], r['total'])} | "
                     f"{r['intro_unavailable']:,} | {r['intro_failed']:,} |")
    lines += ["", "## 검색 색인", ""]
    if data["indexes"]:
        lines += ["| 모델 | 색인된 장소 | 청크 |", "|---|---:|---:|"]
        lines += [f"| {r['model']} | {r['indexed_places']:,} | {r['chunks']:,} |"
                  for r in data["indexes"]]
    else:
        lines.append("색인 없음")
    lines += ["", f"## 최근 {days}일 소개정보 API 오류", ""]
    calls = data["recent_calls"]
    lines.append(f"호출 {calls['calls']:,}건 · 오류 {calls['errors']:,}건"
                 + (f" · 마지막 호출 {calls['last_call'].astimezone(KST):%Y-%m-%d %H:%M} KST"
                    if calls["last_call"] else " · 이 기간 호출 없음"))
    lines.append("")
    if data["recent_errors"]:
        lines += ["| 오류 코드 첫 단어 | 호출 |", "|---|---:|"]
        lines += [f"| {r['code']} | {r['calls']:,} |" for r in data["recent_errors"]]
    else:
        lines.append("기록된 API 오류 없음. 호출이 0건이면 이 기간의 실패 원인을 추정할 수 없습니다.")
    if data["samples"]:
        lines += ["", "## 소개정보 미확보 표본 (유형당 최대 3건)", "",
                  "| ID | 유형 | 지역 | 상태 | 근거 | 시도 | 장소 |", "|---:|---|---|---|---|---:|---|"]
        for r in data["samples"]:
            title = str(r["title"]).replace("|", "\\|").replace("\n", " ")[:50]
            reason = str(r['intro_reason'] or '과거 미분류').replace('|', '\\|').replace('\n', ' ')[:80]
            lines.append(f"| {r['content_id']} | {TYPE_NAME.get(r['content_type'], r['content_type'])} | "
                         f"{AREA_NAME.get(r['area_code'], r['area_code'])} | {r['intro_status']} | "
                         f"{reason} | {r['intro_tries']} | {title} |")
    lines += ["", "이 보고서는 정보의 충실도와 실패 분포입니다. 검색 적합도는 "
              "사람이 검수한 전국 질문·정답으로 별도 측정해야 합니다."]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=30, help="API 오류 집계 기간 (1~90일)")
    parser.add_argument("--sample", type=int, default=12, help="실패 사례 최대 출력 건수 (0~20)")
    parser.add_argument("--out", help="지정한 파일에도 Markdown 보고서를 저장")
    args = parser.parse_args()
    if not 1 <= args.days <= 90 or not 0 <= args.sample <= 20:
        parser.error("days는 1~90, sample은 0~20이어야 합니다")
    labels = yaml.safe_load(LABELS.read_text(encoding="utf-8")) or []
    with connect() as conn:
        data = collect(conn, args.days, args.sample)
    report = render(data, days=args.days, reviewed=sum(bool(r.get("reviewed")) for r in labels),
                    labels=len(labels))
    print(report, end="")
    if args.out:
        Path(args.out).write_text(report, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
