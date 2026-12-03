"""관리자 판정이 끝난 전국 질문만 평가용 YAML로 내보낸다.

    python -m eval.export_quality_labels
    python -m eval.run_eval --labels eval/national-reviewed-labels.yaml
"""
import argparse
from pathlib import Path

import yaml

from app.quality import labels
from ingest.db import connect

DEFAULT = Path(__file__).with_name("national-reviewed-labels.yaml")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=DEFAULT)
    args = parser.parse_args()
    with connect() as conn:
        rows, total = labels(conn)
    if not rows:
        print("검수 완료·적합 후보가 있는 질문이 없습니다. 기존 정답 파일은 덮어쓰지 않습니다.")
        return 2
    args.out.write_text("# 관리자에서 사람 판정을 완료한 질문만 포함합니다.\n"
                        + yaml.safe_dump(rows, allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(f"{args.out}: {total}개 중 평가 가능한 질문 {len(rows)}개 저장")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
