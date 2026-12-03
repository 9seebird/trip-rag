"""품질 검수 API는 관리자 인증과 확인 근거를 요구한다."""
import contextlib
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import main


class QualityAdminTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)

    def test_quality_list_requires_admin_token(self):
        with patch.object(main, "ADMIN_TOKEN", "test-token"), \
             patch.object(main, "connect", side_effect=AssertionError("DB should not be touched")):
            self.assertEqual(self.client.get("/api/admin/quality/questions").status_code, 401)

    def test_quality_questions_and_export_are_private(self):
        with patch.object(main, "ADMIN_TOKEN", "test-token"), \
             patch.object(main, "connect", return_value=contextlib.nullcontext(None)), \
             patch.object(main.quality, "questions", return_value={"questions": []}), \
             patch.object(main.quality, "labels", return_value=([{"id": "n01", "reviewed": True}], 17)):
            headers = {"X-Admin-Token": "test-token"}
            response = self.client.get("/api/admin/quality/questions", headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["cache-control"], "no-store")
            export = self.client.get("/api/admin/quality/labels", headers=headers)
            self.assertEqual(export.status_code, 200)
            self.assertIn("application/x-yaml", export.headers["content-type"])
            self.assertIn("reviewed: true", export.text)

    def test_confirmation_without_evidence_is_rejected_before_database_access(self):
        with patch.object(main, "ADMIN_TOKEN", "test-token"), \
             patch.object(main, "connect", side_effect=AssertionError("DB should not be touched")):
            response = self.client.patch("/api/admin/quality/place/123/parking",
                                         headers={"X-Admin-Token": "test-token"},
                                         json={"verdict": "confirmed"})
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
