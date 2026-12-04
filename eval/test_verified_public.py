"""공개 API와 장소 페이지는 검수된 값과 출처를 함께 표시한다."""
import unittest
from unittest.mock import patch

from app import pages, search


ROW = {
    "content_id": 1, "title": "합성 해변", "addr": "부산광역시 예시구", "area_code": 6,
    "content_type": 12, "lat": None, "lon": None, "image_url": None,
    "overview": "해변 산책로", "indoor": True, "public_indoor": False,
    "usetime": "17:00~24:00", "public_usetime": "18:00~01:00 (익일)",
    "restdate": None, "public_restdate": None, "parking": None, "public_parking": None,
    "public_corrections": {
        "indoor": {"source_url": "https://example.org/beach", "verified_at": "2026-12-04T02:00:00+00:00"},
        "usetime": {"source_url": "https://example.org/hours", "verified_at": "2026-12-04T02:00:00+00:00"},
    },
    "event_start": None, "event_end": None,
}


class Conn:
    def execute(self, query, *_):
        self.query = query
        return self

    def fetchone(self):
        return ROW


class VerifiedPublicTests(unittest.TestCase):
    def test_api_row_recomputes_hours_from_verified_time(self):
        row = search._row(ROW)
        self.assertIs(row["indoor"], False)
        self.assertEqual(row["usetime"], "18:00~01:00 (익일)")
        self.assertEqual(row["hours"]["close"], 25 * 60)
        self.assertIn("indoor", row["corrections"])

    def test_place_page_uses_verified_value_and_cites_official_source(self):
        with patch.object(pages, "cached", side_effect=lambda _, build: build(Conn())):
            source = pages.place_page(1).body.decode()
        self.assertIn("18:00~01:00 (익일)", source)
        self.assertNotIn("17:00~24:00", source)
        self.assertIn("https://example.org/hours", source)
        self.assertIn("https://example.org/beach", source)
        self.assertIn("2026.12.04 확인", source)
        self.assertNotIn('<span class="tag">실내</span>', source)


if __name__ == "__main__":
    unittest.main()
