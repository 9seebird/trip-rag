"""180일 지난 문의·개선 제안을 운영 DB에서 정리한다.

매일 수집 cron에서 실행하고, API 시작·접수·관리 조회 때도 같은 조건으로 정리한다.
"""
from .db import connect


def main():
    with connect() as conn:
        removed = conn.execute("DELETE FROM inquiries WHERE expires_at <= now()").rowcount
    print(f"기간 지난 문의 정리: {removed}건")


if __name__ == "__main__":
    main()
