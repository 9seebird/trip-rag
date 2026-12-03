"""매일 자동 수집 — 서버의 cron 이 하루 한 번 부른다 (scripts/daily_collect.sh).

하는 일
  1. 기간 축제(searchFestival2)를 먼저 받아 축제 기간을 적는다.
  2. 지정한 지역(--areas)의 신규 목록을 우선 받고, 모두 끝났으면 가장 오래된 지역부터
     하루 3지역씩 순환 재수집한다. area_lists.done_at 이 마지막 완료 시각이다.
     받다가 한도에 걸리면 완료 시각을 바꾸지 않아 다음 날 같은 지역을 다시 받는다.
  3. 상세(detailCommon2) → 소개정보(detailIntro2) 순으로 남은 한도만큼 이어서 받는다.
     어디까지 했는지는 DB(detail_status, intro_status)가 기억하므로 매일 돌리면 알아서 이어간다.
     순서는 유형 우선순위(관광지·문화시설 → 레포츠 → 축제 → 음식점)가 먼저, 같은 유형 안에서는 --areas 순서.
     기존 원인 미분류 소개정보 실패는 신규 수집 뒤 하루 최대 20건씩 다시 확인한다.
  4. 부가 정보: 반려동물 동반(KorPetTourService2) · 무장애(KorWithService2) · 혼잡도 예측(TatsCnctrRateService)
     · 사진 없는 곳 사진(detailImage2).
  5. 지역별로 남은 건수를 찍고 끝난다.

실내/실외 판정(enrich)과 색인(build_index)은 이 스크립트가 아니라 daily_collect.sh 가 이어서 부른다.

한도는 TOUR_DAILY_LIMIT 를 따른다. 스케줄 실행은 기본 5,000회로 부른다.

    docker compose -f docker-compose.prod.yml --profile tools run --rm -T \\
        -e TOUR_DAILY_LIMIT=5000 ingest python -m ingest.daily --areas 39,6,32
"""
import argparse
import subprocess
import sys
from datetime import datetime, timedelta, timezone

from .config import TOUR_DAILY_LIMIT
from .db import connect, tour_used_today
from .migrate import apply as migrate

AREA_LABEL = {1: "서울", 2: "인천", 3: "대전", 4: "대구", 5: "광주", 6: "부산", 7: "울산", 8: "세종",
              31: "경기", 32: "강원", 33: "충북", 34: "충남", 35: "경북", 36: "경남", 37: "전북",
              38: "전남", 39: "제주"}
KST = timezone(timedelta(hours=9))
REFRESH_PER_DAY = 3


def step(*args):
    print(f"\n$ python -m {' '.join(args)}", flush=True)
    return subprocess.run([sys.executable, "-m", *args], check=False).returncode


def lists_needed(conn, areas, refresh_per_day=REFRESH_PER_DAY, now=None):
    """신규 지역을 우선하고, 그 다음 KST 하루 최대 N지역을 오래된 완료 시각 순으로 고른다."""
    if not areas:
        return []
    rows = conn.execute("SELECT area_code, done, done_at FROM area_lists WHERE area_code = ANY(%s)",
                        (areas,)).fetchall()
    by_area = {r["area_code"]: r for r in rows}
    missing = [a for a in areas if a not in by_area or not by_area[a]["done"]]
    if missing:
        return [(a, "new") for a in missing]
    today = (now or datetime.now(KST)).astimezone(KST).date()
    completed_today = sum(r["done_at"] is not None and r["done_at"].astimezone(KST).date() == today
                          for r in rows)
    slots = max(0, min(refresh_per_day, len(areas)) - completed_today)
    position = {a: i for i, a in enumerate(areas)}
    oldest = sorted(rows, key=lambda r: (r["done_at"] or datetime(1970, 1, 1, tzinfo=timezone.utc),
                                         position[r["area_code"]]))
    return [(r["area_code"], "refresh") for r in oldest[:slots]]


def status(conn, areas):
    rows = conn.execute("""
        SELECT area_code, count(*) total,
               count(*) FILTER (WHERE detail_status = 'pending') detail_left,
               count(*) FILTER (WHERE intro_status  = 'pending') intro_left
        FROM places GROUP BY area_code ORDER BY area_code""").fetchall()
    have = {r["area_code"] for r in rows}
    print("\n지역별 남은 건수")
    for r in rows:
        name = AREA_LABEL.get(r["area_code"], "?")
        print(f"  {r['area_code']:>3} {name:<3} · 전체 {r['total']:>5}"
              f" · 상세 남음 {r['detail_left']:>5} · 소개 남음 {r['intro_left']:>5}")
    waiting = [a for a in areas if a not in have]
    if waiting:
        print("  목록 대기: " + ", ".join(f"{a} {AREA_LABEL.get(a, '?')}" for a in waiting))
    left = sum(r["detail_left"] + r["intro_left"] for r in rows)
    print(f"  → 남은 호출 약 {left}회 (목록 대기 지역 제외), 하루 {TOUR_DAILY_LIMIT}회 기준 약"
          f" {-(-left // TOUR_DAILY_LIMIT)}일")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--areas", default="6", help="쉼표로. 6=부산 32=강원 39=제주 (scripts/areas.txt 참고)")
    args = ap.parse_args()
    areas = [int(a) for a in args.areas.split(",") if a.strip()]
    areas = list(dict.fromkeys(areas))          # 중복 제거, 순서 유지
    area_arg = ",".join(map(str, areas))

    with connect() as conn:
        migrate(conn, quiet=True)               # area_lists 등 새 표가 없으면 만든다
        print(f"오늘(KST) 사용 {tour_used_today(conn)}/{TOUR_DAILY_LIMIT} · 지역 {area_arg}")

    # 목록 재확인보다 매일의 축제 기간이 우선이다.
    festival_status = step("ingest.fetch_festival", "--areas", area_arg)

    list_status = 0
    with connect() as conn:
        need_list = lists_needed(conn, areas)
        print("오늘 목록: " + (", ".join(f"{AREA_LABEL.get(a, a)} {reason}" for a, reason in need_list)
                           if need_list else "재수집 대상 없음"))
        for a, reason in need_list:
            conn.execute("""INSERT INTO area_lists (area_code) VALUES (%s)
                            ON CONFLICT (area_code) DO UPDATE SET started_at = now()""", (a,))
            code = step("ingest.fetch_list", "--area", str(a))
            if code != 0:
                list_status = code
                print(f"\n지역 {a} 목록 {reason} 미완료(종료코드 {code}) — 완료 시각을 유지하고 내일 다시 시도")
                break
            conn.execute("UPDATE area_lists SET done = TRUE, done_at = now() WHERE area_code = %s", (a,))

    step("ingest.fetch_detail", "--budget", str(TOUR_DAILY_LIMIT), "--areas", area_arg)
    step("ingest.fetch_intro", "--budget", str(TOUR_DAILY_LIMIT), "--areas", area_arg)
    step("ingest.fetch_intro", "--retry-legacy", "--budget", "20", "--areas", area_arg)
    # 부가 정보 — 반려동물·무장애는 서비스마다 한도가 따로, 사진은 TourAPI 남은 몫으로
    step("ingest.fetch_extra", "pet", "--areas", area_arg)
    step("ingest.fetch_extra", "access", "--areas", area_arg)
    # 혼잡도 예측 — 법정동 코드를 먼저 채우고(TourAPI 남은 몫, 하루 최대 200회) 시군구별 예측을 받는다
    step("ingest.fetch_crowd", "--areas", area_arg)
    step("ingest.fetch_extra", "images", "--areas", area_arg, "--budget", str(TOUR_DAILY_LIMIT))

    with connect() as conn:
        print(f"\n오늘(KST) 사용 {tour_used_today(conn)}/{TOUR_DAILY_LIMIT}")
        status(conn, areas)
    if festival_status or list_status not in (0, 2):
        print(f"축제 종료코드 {festival_status} · 지역 목록 종료코드 {list_status}"
              " — 이어지는 작업은 마쳤지만 오늘 수집은 실패로 보고합니다")
        raise SystemExit(festival_status or list_status)


if __name__ == "__main__":
    main()
