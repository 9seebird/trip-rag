"""관리 요청 기록의 날짜 경계·커서·인증을 확인한다."""
import contextlib
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import main


class FakeConnection:
    def __init__(self, rows):
        self.rows = rows
        self.queries = []

    def execute(self, sql, params=None):
        self.queries.append((sql, params))
        return self

    def fetchall(self):
        return self.rows


class AdminRequestTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)
        self.headers = {"X-Admin-Token": "test-token"}

    def test_auth_and_invalid_range_do_not_touch_database(self):
        with patch.object(main, "ADMIN_TOKEN", "test-token"), \
             patch.object(main, "connect", side_effect=AssertionError("DB should not be touched")):
            self.assertEqual(self.client.get("/api/admin/requests?from=2026-12-01&to=2026-12-03").status_code, 401)
            bad = self.client.get("/api/admin/requests?from=2026-12-04&to=2026-12-03",
                                  headers=self.headers)
            self.assertEqual(bad.status_code, 422)

    def test_date_kind_and_cursor_are_bounded(self):
        rows = [{"id": 100 - i, "ts": datetime(2026, 12, 3, tzinfo=timezone.utc),
                 "kind": "find", "q": "질문", "area": None, "near": False,
                 "results": 5, "took_ms": 12, "cached": True, "ok": True,
                 "note": None} for i in range(41)]
        conn = FakeConnection(rows)
        with patch.object(main, "ADMIN_TOKEN", "test-token"), \
             patch.object(main, "connect", return_value=contextlib.nullcontext(conn)):
            response = self.client.get("/api/admin/requests?from=2026-12-01&to=2026-12-03&kind=find&before=200",
                                       headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(len(response.json()["items"]), 40)
        self.assertEqual(response.json()["next_cursor"], 61)
        sql, params = conn.queries[1]
        self.assertIn("AT TIME ZONE 'Asia/Seoul'", sql)
        self.assertIn("ORDER BY l.id DESC LIMIT 41", sql)
        self.assertEqual([str(params[0]), str(params[1]), *params[2:]],
                         ["2026-12-01", "2026-12-03", "find", 200])
        self.assertIn("statement_timeout", conn.queries[0][0])


if __name__ == "__main__":
    unittest.main()
