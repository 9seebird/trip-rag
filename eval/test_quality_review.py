"""품질 검수는 미확인 후보를 정답으로 내보내지 않고 근거·원천 변경을 구분한다."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import quality
from eval import export_quality_labels


class Conn:
    def __init__(self, snapshots=(), judgments=()):
        self.snapshots = snapshots
        self.judgments = judgments
        self.params = None
        self.sql = ""

    def execute(self, sql, params=None):
        self.sql, self.params = sql, params
        return self

    def fetchall(self):
        if "quality_question_snapshots" in self.sql:
            return self.snapshots
        if "quality_relevance" in self.sql:
            return self.judgments
        return []

    def fetchone(self):
        return None


class QualityReviewTests(unittest.TestCase):
    def setUp(self):
        self.data = {"captured_at": "2026-12-03T16:00:00+09:00", "questions": [{
            "id": "n01", "q": "서울에서 비 오는 날 아이와 갈 실내 박물관", "expected": 1,
            "weak": False, "dropped": [], "items": [
                {"id": 1, "title": "박물관", "area": 1, "snippet": "전시"},
                {"id": 2, "title": "야외 공원", "area": 1, "snippet": "산책"},
            ]}]}

    def test_unreviewed_and_uncertain_question_cannot_be_exported(self):
        with patch.object(quality, "snapshot", return_value=self.data):
            conn = Conn(judgments=[{"question_id": "n01", "content_id": 1, "verdict": "good",
                                    "candidate_hash": quality.candidate_hash(self.data["questions"][0],
                                                                             self.data["questions"][0]["items"][0]),
                                    "note": "", "judged_at": None}])
            self.assertFalse(quality.questions(conn)["questions"][0]["complete"])
            labels, total = quality.labels(conn)
        self.assertEqual((labels, total), ([], 1))

    def test_fully_reviewed_question_exports_good_and_bad_separately(self):
        judgments = [{"question_id": "n01", "content_id": item["id"], "verdict": verdict,
                      "candidate_hash": quality.candidate_hash(self.data["questions"][0], item),
                      "note": "", "judged_at": None}
                     for item, verdict in zip(self.data["questions"][0]["items"], ("good", "bad"))]
        with patch.object(quality, "snapshot", return_value=self.data):
            labels, total = quality.labels(Conn(judgments=judgments))
        self.assertEqual(total, 1)
        self.assertTrue(labels[0]["reviewed"])
        self.assertEqual([r["id"] for r in labels[0]["expect"]], [1])
        self.assertEqual([r["id"] for r in labels[0]["reject"]], [2])

    def test_changed_candidate_text_requires_new_judgment(self):
        judgments = [{"question_id": "n01", "content_id": 1, "verdict": "good",
                      "candidate_hash": "old-content", "note": "", "judged_at": None}]
        with patch.object(quality, "snapshot", return_value=self.data):
            item = quality.questions(Conn(judgments=judgments))["questions"][0]["items"][0]
        self.assertTrue(item["stale_judgment"])
        self.assertIsNone(item["judgment"])

    def test_refresh_pools_three_methods_without_model_judgment(self):
        current = {"content_id": 1, "title": "박물관", "area_code": 1, "snippet": "전시"}
        other = {"content_id": 2, "title": "과학관", "area_code": 1, "snippet": "과학"}
        conn = Conn()
        with patch("app.search.find", return_value={"items": [current], "weak": False,
                                                    "dropped_filters": []}), \
             patch("app.search.keyword_search", return_value=[current, other]), \
             patch("app.search.vector_candidates", return_value=[other]):
            self.assertEqual(quality.refresh_question(conn, "n01"), "ok")
        items = json.loads(conn.params[1])
        self.assertEqual([p["id"] for p in items], [1, 2])
        self.assertEqual(items[0]["sources"], ["현재 검색", "키워드"])
        self.assertEqual(items[1]["sources"], ["키워드", "의미 검색"])

    def test_evidence_url_must_be_web_address_and_official_check_needs_it(self):
        self.assertFalse(quality.evidence_valid("confirmed", "official_site", None, ""))
        self.assertFalse(quality.evidence_valid("confirmed", "other", None, "충분히 긴 근거"))
        self.assertFalse(quality.evidence_valid("mismatch", "other", "javascript:alert(1)", "충분히 긴 근거"))
        self.assertTrue(quality.evidence_valid("confirmed", "official_site", "https://example.org/hours", ""))
        self.assertTrue(quality.evidence_valid("unknown", None, None, ""))

    def test_export_does_not_replace_file_when_nothing_is_reviewed(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "labels.yaml"
            target.write_text("keep me", encoding="utf-8")
            with patch.object(sys, "argv", ["export_quality_labels", "--out", str(target)]), \
                 patch.object(export_quality_labels, "connect", return_value=ConnContext()), \
                 patch.object(export_quality_labels, "labels", return_value=([], 17)):
                self.assertEqual(export_quality_labels.main(), 2)
            self.assertEqual(target.read_text(encoding="utf-8"), "keep me")


class ConnContext:
    def __enter__(self): return None
    def __exit__(self, *_): return False


if __name__ == "__main__":
    unittest.main()
