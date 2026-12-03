"""TourAPI 빈 결과와 실제 오류가 다른 수집 상태로 남는지 확인한다."""
import unittest

from ingest import fetch_intro
from ingest.tourapi import TourApiError


class Conn:
    def __init__(self):
        self.sql = ""
        self.params = None

    def execute(self, sql, params):
        self.sql = sql
        self.params = params


class IntroOutcomeTests(unittest.TestCase):
    def test_successful_empty_response_is_unavailable(self):
        conn = Conn()
        fetch_intro.record_empty(conn, 123)
        self.assertIn("intro_status='unavailable'", conn.sql)
        self.assertIn("intro_reason='empty_items'", conn.sql)
        self.assertIn("intro_checked_at=now()", conn.sql)
        self.assertEqual(conn.params, (123,))

    def test_api_error_is_retryable_and_reason_is_bounded(self):
        conn = Conn()
        fetch_intro.record_error(conn, 123, TourApiError("NETWORK", "secret response is not stored"))
        self.assertIn("intro_status='failed'", conn.sql)
        self.assertEqual(conn.params, ("api_error:NETWORK", 123))

    def test_success_clears_prior_error(self):
        conn = Conn()
        fetch_intro.save(conn, 123, 12, {"usetime": "09:00~18:00"})
        self.assertIn("intro_status = 'done', intro_reason = NULL", conn.sql)
        self.assertEqual(conn.params[-1], 123)


if __name__ == "__main__":
    unittest.main()
