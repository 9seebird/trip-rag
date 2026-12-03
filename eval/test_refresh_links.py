"""외부 후기 링크와 일일 축제 수집 실패 전파를 DB·외부 API 없이 확인한다."""
import sys
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from app import pages
from app.pages import review_urls
from ingest import daily, fetch_festival


class DummyConn:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, *_):
        return self

    def fetchone(self):
        return {"c": 0}


class PlaceConn(DummyConn):
    def fetchone(self):
        return {"content_id": 123, "content_type": 39, "title": "A&B 카페", "addr": "서울 종로구 1/2",
                "area_code": 1, "lat": None, "image_url": None, "overview": "커피를 마실 수 있는 곳"}


class AreaConn(DummyConn):
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows


class RefreshAndLinkTests(unittest.TestCase):
    def test_new_areas_have_priority_over_refresh(self):
        old = datetime(2026, 12, 1, tzinfo=timezone.utc)
        rows = [{"area_code": 1, "done": True, "done_at": old},
                {"area_code": 2, "done": False, "done_at": None}]
        self.assertEqual(daily.lists_needed(AreaConn(rows), [1, 2, 3]),
                         [(2, "new"), (3, "new")])

    def test_refresh_uses_oldest_three_and_same_day_slots(self):
        kst = timezone(timedelta(hours=9))
        now = datetime(2026, 12, 3, 10, tzinfo=kst)
        rows = [{"area_code": a, "done": True, "done_at": now - timedelta(days=day)}
                for a, day in [(1, 1), (2, 5), (3, 2), (4, 4), (5, 3)]]
        conn = AreaConn(rows)
        self.assertEqual(daily.lists_needed(conn, [1, 2, 3, 4, 5], now=now),
                         [(2, "refresh"), (4, "refresh"), (5, "refresh")])
        rows[1]["done_at"] = now
        rows[3]["done_at"] = now
        self.assertEqual(daily.lists_needed(conn, [1, 2, 3, 4, 5], now=now),
                         [(5, "refresh")])
        rows[4]["done_at"] = now
        self.assertEqual(daily.lists_needed(conn, [1, 2, 3, 4, 5], now=now), [])

    def test_review_links_encode_place_and_address(self):
        naver, google = review_urls("A&B 카페", "서울 종로구 1/2")
        self.assertEqual(parse_qs(urlparse(naver).query)["query"], ["A&B 카페 서울 종로구 1/2 후기"])
        self.assertEqual(parse_qs(urlparse(google).query)["api"], ["1"])
        self.assertEqual(parse_qs(urlparse(google).query)["query"], ["A&B 카페, 서울 종로구 1/2"])

    def test_place_page_has_external_review_links(self):
        with patch.object(pages, "cached", side_effect=lambda _, build: build(PlaceConn())):
            html = pages.place_page(123).body.decode()
        self.assertIn("네이버 후기 검색", html)
        self.assertIn("Google 지도에서 찾기", html)
        self.assertIn("/contact?source=/place/123", html)

    def test_festival_request_failure_exits_nonzero(self):
        with patch.object(sys, "argv", ["fetch_festival", "--areas", "39"]), \
             patch.object(fetch_festival, "connect", return_value=DummyConn()), \
             patch.object(fetch_festival, "call", side_effect=RuntimeError("network")):
            with redirect_stdout(StringIO()), self.assertRaises(SystemExit) as error:
                fetch_festival.main()
        self.assertEqual(error.exception.code, 1)

    def test_festival_missing_page_exits_nonzero(self):
        with patch.object(sys, "argv", ["fetch_festival", "--areas", "39"]), \
             patch.object(fetch_festival, "connect", return_value=DummyConn()), \
             patch.object(fetch_festival, "call", return_value={"totalCount": 100, "items": ""}):
            with redirect_stdout(StringIO()), self.assertRaises(SystemExit) as error:
                fetch_festival.main()
        self.assertEqual(error.exception.code, 1)

    def test_daily_reports_festival_failure_after_other_steps(self):
        steps = []

        def run(*args):
            steps.append(args[0])
            return 2 if args[0] == "ingest.fetch_festival" else 0

        with patch.object(sys, "argv", ["daily", "--areas", "39"]), \
             patch.object(daily, "connect", return_value=DummyConn()), \
             patch.object(daily, "migrate"), \
             patch.object(daily, "tour_used_today", return_value=0), \
             patch.object(daily, "lists_needed", return_value=[]), \
             patch.object(daily, "status"), \
             patch.object(daily, "step", side_effect=run):
            with redirect_stdout(StringIO()), self.assertRaises(SystemExit) as error:
                daily.main()
        self.assertEqual(error.exception.code, 2)
        self.assertGreater(steps.index("ingest.fetch_extra"), steps.index("ingest.fetch_festival"))

    def test_daily_reports_unexpected_area_failure_after_other_steps(self):
        steps = []

        def run(*args):
            steps.append(args[0])
            return 1 if args[0] == "ingest.fetch_list" else 0

        with patch.object(sys, "argv", ["daily", "--areas", "39"]), \
             patch.object(daily, "connect", return_value=DummyConn()), \
             patch.object(daily, "migrate"), \
             patch.object(daily, "tour_used_today", return_value=0), \
             patch.object(daily, "lists_needed", return_value=[(39, "refresh")]), \
             patch.object(daily, "status"), \
             patch.object(daily, "step", side_effect=run):
            with redirect_stdout(StringIO()), self.assertRaises(SystemExit) as error:
                daily.main()
        self.assertEqual(error.exception.code, 1)
        self.assertIn("ingest.fetch_extra", steps)


if __name__ == "__main__":
    unittest.main()
