"""코스 대안은 기존 후보만 쓰며 장소가 겹치지 않고 이동 합계를 다시 계산한다."""
import unittest

from app.course import alternate_courses, fallback, route_km


def place(cid, lat, lon, content_type=12):
    return {"content_id": cid, "content_type": content_type, "title": f"장소 {cid}",
            "lat": lat, "lon": lon, "addr": "서울", "image_url": None,
            "overview": "", "indoor": None, "baby_ok": None, "usetime": None, "restdate": None}


class CourseAlternativesTests(unittest.TestCase):
    def test_alternatives_use_distinct_candidates_and_recompute_totals(self):
        anchor = place(1, 37.5, 127.0)
        cands = {
            "sight": [place(2, 37.501, 127.001), place(3, 37.502, 127.002)],
            "meal": [place(4, 37.503, 127.003, 39), place(5, 37.504, 127.004, 39)],
            "cafe": [place(6, 37.505, 127.005, 39), place(7, 37.506, 127.006, 39)],
        }
        chosen = fallback(anchor, cands)
        primary = {p["content_id"] for _, p, _ in chosen}
        alts = alternate_courses(anchor, cands, chosen, 25)
        self.assertEqual(len(alts), 2)
        signatures = set()
        for alt in alts:
            stops = alt["stops"]
            ids = frozenset(s["content_id"] for s in stops)
            self.assertEqual(len(ids), 3)
            self.assertGreaterEqual(len(ids - primary), 2)
            self.assertNotIn(ids, signatures)
            signatures.add(ids)
            self.assertEqual(alt["totals"]["move_km"], round(route_km(anchor, stops), 1))
            self.assertEqual(alt["totals"]["total_min"],
                             alt["totals"]["move_min"] + alt["totals"]["stay_min"])

    def test_no_alternative_without_other_candidates(self):
        anchor = place(1, 37.5, 127.0)
        cands = {"sight": [place(2, 37.501, 127.001)]}
        self.assertEqual(alternate_courses(anchor, cands, fallback(anchor, cands), 25), [])


if __name__ == "__main__":
    unittest.main()
