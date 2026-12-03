"""Optional real-Postgres check. Use a disposable local DB; all rows live in a temp table."""
import os
import re
import unittest
from datetime import date, timedelta
from unittest.mock import patch
from urllib.parse import urlparse

import psycopg
from psycopg.rows import dict_row
from app import pages


URL = os.getenv("TRIP_SEO_TEST_DATABASE_URL", "")


@unittest.skipUnless(URL, "Set TRIP_SEO_TEST_DATABASE_URL to a disposable local Postgres")
class SeoSqlTests(unittest.TestCase):
    def test_real_eligibility_query_pagination_and_sitemap(self):
        self.assertIn(urlparse(URL).hostname, {"127.0.0.1", "localhost", "::1"})
        fixed_today = date(2026, 12, 3)
        with psycopg.connect(URL, row_factory=dict_row) as conn:
            conn.execute("""CREATE TEMP TABLE places (
                content_id integer PRIMARY KEY, title text, overview text, addr text,
                image_url text, area_code integer, content_type integer,
                lat numeric, lon numeric, event_start date, event_end date
            ) ON COMMIT DROP""")
            with conn.cursor() as cur:
                cur.executemany("INSERT INTO places(content_id,title,overview,area_code,content_type,event_end) VALUES(%s,%s,%s,%s,%s,%s)",
                    [(n, f"합성 장소 {n}", "<p>짧지만 유효한 소개</p>", 1, 12, None) for n in range(1, 51)] + [
                    (51, "오늘까지 축제", "소개", 1, 15, fixed_today),
                    (52, "끝난 축제", "소개", 1, 15, fixed_today - timedelta(days=1)),
                    (53, "일정 없는 축제", "소개", 1, 15, None),
                    (54, "빈 소개", " \n\t<br>&nbsp;&#160;", 1, 12, None),
                    (55, "\n\t ", "소개", 1, 12, None),
                    (56, "소개 없음", None, 1, 12, None),
                    (57, "다른 지역", "소개", 6, 12, None),
                    (58, "제목 없음", "소개", 1, 12, None),
                ])
            conn.execute("UPDATE places SET title=NULL WHERE content_id=58")
            with patch.object(pages, "cached", side_effect=lambda _, build: build(conn)), patch.object(pages, "today", return_value=fixed_today):
                linked = []
                for number in (1, 2, 3):
                    source = pages.area_places("seoul", number).body.decode()
                    linked += list(map(int, re.findall(r'href="/place/(\d+)"', source)))
                self.assertEqual(linked, list(range(1, 52)))
                source = pages.sitemap().body.decode()
                indexed = list(map(int, re.findall(r'<loc>https://trip.trendkit.app/place/(\d+)</loc>', source)))
                self.assertEqual(indexed, list(range(1, 52)) + [57])
                self.assertIn('/area/busan/places/1', source)
            # Only a temp table is used; ON COMMIT DROP removes the fixture at exit.


if __name__ == "__main__": unittest.main()
