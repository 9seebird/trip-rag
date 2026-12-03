"""공개 검색의 전국 17지역 결과를 작은 검수 표로 저장한다.

지역 일치·빈 결과만 기계적으로 확인한다. 제목이나 스니펫만으로 방문 적합도
점수를 매기지 않는다. 공개 요청 제한(기본 IP당 분당 12회)을 피해 천천히 호출한다.

    python -m eval.national_smoke --base-url https://trip.trendkit.app \
        --out eval/national-review.md
"""
import argparse
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import yaml

from app.extract import AREA_NAME

QUESTIONS = Path(__file__).with_name("national_questions.yaml")
KST = timezone(timedelta(hours=9))


def collect(base_url: str, questions: list[dict], *, delay: float = 6.0) -> list[dict]:
    rows = []
    with httpx.Client(timeout=25.0, follow_redirects=False) as client:
        for index, question in enumerate(questions):
            if index:
                time.sleep(delay)
            response = client.get(f"{base_url.rstrip('/')}/api/find", params={
                "q": question["q"], "area": question["area_code"], "limit": 5,
            })
            response.raise_for_status()
            result = response.json()
            items = result.get("items") or []
            expected = int(question["area_code"])
            rows.append({
                "id": question["id"], "q": question["q"], "expected": expected,
                "weak": bool(result.get("weak")),
                "dropped": result.get("dropped_filters") or [],
                "items": [{
                    "id": item.get("content_id"), "title": item.get("title"),
                    "area": item.get("area_code"),
                    "snippet": str(item.get("snippet") or "").replace("\n", " ")[:120],
                } for item in items],
            })
    return rows


def render(rows: list[dict]) -> str:
    matches = sum(1 for row in rows for item in row["items"]
                  if item["area"] == row["expected"])
    count = sum(len(row["items"]) for row in rows)
    empty = sum(not row["items"] for row in rows)
    weak = sum(row["weak"] for row in rows)
    lines = [f"# 전국 검색 후보 검수 · {datetime.now(KST):%Y-%m-%d %H:%M} KST", "",
             f"질문 {len(rows)}개 · 결과 {count}건 · 지역 일치 {matches}/{count}건 · "
             f"빈 결과 {empty}개 · 약한 검색 {weak}개", "",
             "장소 소개 일부의 출처는 한국관광공사 TourAPI를 이용하는 반나절 검색 API입니다.", "",
             "지역 일치는 자동 확인한 값입니다. 장소 적합도는 검수 전이며 이 문서를 품질 점수로 인용하지 마세요.", ""]
    for row in rows:
        lines += [f"## {row['id']} · {row['q']}", "",
                  f"예상 지역: {AREA_NAME.get(row['expected'], row['expected'])} · "
                  f"약한 검색: {'예' if row['weak'] else '아니요'} · "
                  f"완화된 조건: {', '.join(row['dropped']) or '없음'}", "",
                  "| ID | 장소 | 지역 | 소개 일부 | 적합한가? |",
                  "|---:|---|---|---|---|"]
        for item in row["items"]:
            cells = [item["id"], item["title"], AREA_NAME.get(item["area"], item["area"]),
                     item["snippet"]]
            cells = [str(value or "").replace("|", "\\|") for value in cells]
            lines.append(f"| {' | '.join(cells)} | 미검수 |")
        if not row["items"]:
            lines.append("| — | 결과 없음 | — | — | — |")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True, help="검색 API가 열려 있는 사이트 주소")
    parser.add_argument("--out", type=Path, required=True, help="검수용 Markdown 저장 경로")
    parser.add_argument("--delay", type=float, default=6.0, help="요청 사이 대기 초 (기본 6초)")
    args = parser.parse_args()
    if args.delay < 5.1:
        parser.error("공개 분당 요청 제한을 위해 --delay는 5.1초 이상이어야 합니다")
    questions = yaml.safe_load(QUESTIONS.read_text(encoding="utf-8"))
    rows = collect(args.base_url, questions, delay=args.delay)
    args.out.write_text(render(rows), encoding="utf-8")
    print(f"{args.out}: {len(rows)}지역, {sum(len(row['items']) for row in rows)}개 후보 저장")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
