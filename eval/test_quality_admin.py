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

    def test_correction_requires_admin_auth_and_current_official_review(self):
        endpoint = "/api/admin/quality/place/123/indoor/correction"
        with patch.object(main, "ADMIN_TOKEN", "test-token"), \
             patch.object(main, "connect", side_effect=AssertionError("DB should not be touched")):
            self.assertEqual(self.client.patch(endpoint, json={"value": False}).status_code, 401)
        with patch.object(main, "ADMIN_TOKEN", "test-token"), \
             patch.object(main, "connect", return_value=contextlib.nullcontext(None)), \
             patch.object(main.quality, "publish_correction", return_value="stale"):
            response = self.client.patch(endpoint, headers={"X-Admin-Token": "test-token"},
                                         json={"value": False})
        self.assertEqual(response.status_code, 422)

    def test_correction_publish_and_retract_are_private_and_not_cached(self):
        endpoint = "/api/admin/quality/place/123/usetime/correction"
        headers = {"X-Admin-Token": "test-token"}
        with patch.object(main, "ADMIN_TOKEN", "test-token"), \
             patch.object(main, "connect", return_value=contextlib.nullcontext(None)), \
             patch.object(main.quality, "publish_correction", return_value="ok") as publish, \
             patch.object(main.quality, "retract_correction", return_value=True):
            response = self.client.patch(endpoint, headers=headers, json={"value": "18:00~01:00"})
            removed = self.client.delete(endpoint, headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        publish.assert_called_once_with(None, 123, "usetime", "18:00~01:00")
        self.assertEqual(removed.status_code, 200)
        self.assertEqual(removed.headers["cache-control"], "no-store")


if __name__ == "__main__":
    unittest.main()
