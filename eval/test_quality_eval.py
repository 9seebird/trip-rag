"""전국 품질 평가에서 미검수 정답이나 부분 재생성이 기존 자료를 오염시키지 않는지 확인한다."""
import contextlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from eval import build_pool, run_eval


class QualityEvalTests(unittest.TestCase):
    def test_unreviewed_labels_cannot_be_reported_as_quality_score(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "labels.yaml"
            path.write_text(yaml.safe_dump([{"id": "n01", "q": "서울 박물관", "kind": "condition",
                                             "expect": [{"id": 1, "title": "박물관"}], "reviewed": False}]),
                            encoding="utf-8")
            with patch.object(sys, "argv", ["run_eval", "--labels", str(path)]), \
                 patch.object(run_eval, "connect", side_effect=AssertionError("DB should not be used")):
                self.assertEqual(run_eval.main(), 2)

    def test_one_question_regeneration_preserves_other_reviewed_labels(self):
        with tempfile.TemporaryDirectory() as directory:
            question_path = Path(directory) / "questions.yaml"
            label_path = Path(directory) / "labels.yaml"
            question_path.write_text(yaml.safe_dump([
                {"id": "n01", "q": "서울 박물관", "kind": "condition", "area_code": 1},
                {"id": "n02", "q": "부산 바다", "kind": "situation", "area_code": 6},
            ], allow_unicode=True), encoding="utf-8")
            previous = [
                {"id": "n01", "q": "서울 박물관", "expect": [{"id": 11, "title": "기존 정답"}], "reviewed": True},
                {"id": "n02", "q": "부산 바다", "expect": [{"id": 22, "title": "옛 후보"}], "reviewed": False},
            ]
            label_path.write_text(yaml.safe_dump(previous, allow_unicode=True), encoding="utf-8")
            candidate = {"content_id": 23, "title": "새 후보"}
            with patch.object(sys, "argv", ["build_pool", "--questions", str(question_path),
                                            "--labels", str(label_path), "--only", "n02"]), \
                 patch.object(build_pool, "connect", return_value=contextlib.nullcontext(None)), \
                 patch.object(build_pool, "pool", return_value=([candidate], {})), \
                 patch.object(build_pool, "judge", return_value=[23, 999]):
                build_pool.main()
            updated = yaml.safe_load(label_path.read_text(encoding="utf-8"))
            self.assertEqual(updated[0], previous[0])
            self.assertEqual(updated[1]["expect"], [{"id": 23, "title": "새 후보"}])
            self.assertEqual(updated[1]["area_code"], 6)

    def test_reviewed_question_does_not_call_model_again(self):
        with tempfile.TemporaryDirectory() as directory:
            question_path = Path(directory) / "questions.yaml"
            label_path = Path(directory) / "labels.yaml"
            question_path.write_text(yaml.safe_dump([{"id": "n01", "q": "서울 박물관"}], allow_unicode=True),
                                     encoding="utf-8")
            previous = [{"id": "n01", "q": "서울 박물관",
                         "expect": [{"id": 11, "title": "검수 정답"}], "reviewed": True}]
            label_path.write_text(yaml.safe_dump(previous, allow_unicode=True), encoding="utf-8")
            with patch.object(sys, "argv", ["build_pool", "--questions", str(question_path),
                                            "--labels", str(label_path)]), \
                 patch.object(build_pool, "connect", return_value=contextlib.nullcontext(None)), \
                 patch.object(build_pool, "pool", side_effect=AssertionError("no search")):
                build_pool.main()
            self.assertEqual(yaml.safe_load(label_path.read_text(encoding="utf-8")), previous)


if __name__ == "__main__":
    unittest.main()
