"""이미 공식 근거를 확인한 세 장소의 교정값을 점검하거나 일괄 공개한다.

기본 실행은 읽기 전용이다. --apply는 세 곳 모두의 관리자 기록이 현재 원문과
일치할 때만 한 트랜잭션에서 공개한다. 새 장소는 수동 검수 후 관리자에서 공개한다.
"""
import argparse

from ingest.db import connect
from app import quality


CORRECTIONS = (
    (125648, "indoor", False,
     "https://www.ygtour.kr/Home/Home/H30000/H30100/placeDetail?place_no=623"),
    (126122, "indoor", False,
     "https://www.visitbusan.net/kr/index.do?menuCd=DOM_000000201001001000&uc_seq=286"),
    (2647847, "usetime", "18:00~01:00 (익일, 동·하절기 동일)",
     "https://yeosu.go.kr/tour/leisure/bambada/gun_carriage"),
)


def inspect(conn):
    found = []
    for content_id, field, value, source_url in CORRECTIONS:
        place = quality.place(conn, content_id)
        if place is None:
            raise RuntimeError(f"#{content_id}: 장소가 없습니다")
        check = place["checks"].get(field)
        if not check or check["stale"] or check["verdict"] != "mismatch":
            raise RuntimeError(f"#{content_id} {field}: 현재 원문에 대한 불일치 검수가 필요합니다")
        if check["source_kind"] != "official_site" or check["evidence_url"] != source_url:
            raise RuntimeError(f"#{content_id} {field}: 검수한 공식 출처가 다릅니다")
        if check["published_at"]:
            current = check["corrected_bool"] if field == "indoor" else check["corrected_text"]
            if current != value:
                raise RuntimeError(f"#{content_id} {field}: 다른 교정값이 이미 공개 중입니다")
            state = "이미 공개됨"
        else:
            state = "공개 가능"
        found.append((content_id, field, value, place["title"], state))
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="세 교정값을 한 번에 공개")
    args = parser.parse_args()
    with connect() as conn, conn.transaction():
        rows = inspect(conn)
        for content_id, field, value, title, state in rows:
            print(f"#{content_id} {title} · {field} · {state}")
        if args.apply:
            for content_id, field, value, _, state in rows:
                if state == "이미 공개됨":
                    continue
                status = quality.publish_correction(conn, content_id, field, value)
                if status != "ok":
                    raise RuntimeError(f"#{content_id} {field}: 공개 실패 ({status}); 전체 취소")
            print("공개 적용 완료")
        else:
            print("읽기 전용 점검 완료. 적용하려면 --apply를 붙이세요.")


if __name__ == "__main__":
    main()
