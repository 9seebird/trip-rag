"""숙소 기준 일정의 날짜·휴무·중복·수정 동작을 확인한다."""
import unittest
from datetime import date, datetime, timedelta
from unittest.mock import patch

from fastapi import HTTPException, Response

from app import trip_plan, kakao, main, limits


HOTEL = {"name": "시험 숙소", "addr": "서울", "lat": 37.56, "lon": 126.98}


def places():
    rows = []
    for kind, count in ((12, 24), (39, 24)):
        for i in range(count):
            cafe = kind == 39 and i % 2 == 0
            rows.append({"content_id": kind * 1000 + i, "content_type": kind,
                         "title": f"{'카페' if cafe else '식당' if kind == 39 else '공원'} {i}",
                         "addr": "서울", "lat": 37.56 + .001 * (i + 1),
                         "lon": 126.98 + .0005 * (i + 1), "cat3": "A05020900" if cafe else "",
                         "image_url": None, "overview": "", "usetime": None,
                         "restdate": None, "event_start": None, "event_end": None,
                         "pet_allowed": None, "baby_ok": None})
    return rows


def spec(days=3):
    return {"hotel": HOTEL, "start_date": date(2026, 12, 3), "days": days,
            "arrival_time": "10:00", "departure_time": "18:00",
            "companions": [], "styles": ["nature"], "pace": "balanced"}


class TripPlanTests(unittest.TestCase):
    def test_closed_day_and_festival_date_are_respected(self):
        thursday = date(2026, 12, 3)
        self.assertTrue(trip_plan.closed_on({"closed_dow": [3]}, thursday))
        self.assertTrue(trip_plan.closed_on({"closed_nth": [[1, 3]]}, thursday))
        self.assertFalse(trip_plan.closed_on({"closed_nth": [[2, 3]]}, thursday))
        festival = places()[0] | {"content_type": 15, "event_start": thursday + timedelta(days=1),
                                  "event_end": thursday + timedelta(days=2)}
        self.assertFalse(trip_plan.available(festival, thursday, set()))
        self.assertTrue(trip_plan.available(festival, thursday + timedelta(days=1), set()))

    def test_three_days_have_unique_places_and_return_to_hotel_in_time(self):
        with patch.object(trip_plan, "load_candidates", return_value=places()):
            result = trip_plan.build(None, spec())
        self.assertEqual(len(result["days"]), 3)
        ids = [stop["content_id"] for day in result["days"] for stop in day["stops"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual([len(day["stops"]) for day in result["days"]], [4, 4, 4])
        for day in result["days"]:
            self.assertLessEqual(day["finish"], day["end"])

    def test_fixed_days_survive_one_day_regeneration(self):
        with patch.object(trip_plan, "load_candidates", return_value=places()):
            first = trip_plan.build(None, spec())
            old = [s["content_id"] for s in first["days"][1]["stops"]]
            request = spec() | {
                "fixed_days": [[s["content_id"] for s in first["days"][0]["stops"]],
                               None, [s["content_id"] for s in first["days"][2]["stops"]]],
                "pinned_ids": old[:-1], "excluded_ids": [old[-1]]}
            changed = trip_plan.build(None, request)
        self.assertEqual([s["content_id"] for s in changed["days"][0]["stops"]], request["fixed_days"][0])
        self.assertEqual([s["content_id"] for s in changed["days"][2]["stops"]], request["fixed_days"][2])
        new_ids = [s["content_id"] for s in changed["days"][1]["stops"]]
        self.assertTrue(set(old[:-1]) <= set(new_ids))
        self.assertNotIn(old[-1], new_ids)

    def test_known_pet_rejection_and_unknown_warning(self):
        row = places()[0]
        self.assertFalse(trip_plan.available(row | {"pet_allowed": False}, date(2026, 12, 3), {"pet"}))
        self.assertTrue(trip_plan.available(row, date(2026, 12, 3), {"pet"}))
        self.assertIn("반려견 동반 가능 여부 확인", trip_plan.public_stop(row, 5, 600, 670, set(), {"pet"})["notes"])

    def test_private_cafeteria_is_excluded_and_nature_beats_library(self):
        day = date(2026, 12, 3)
        restaurant = next(p for p in places() if p["content_type"] == 39 and not trip_plan.is_cafe(p))
        cafeteria = restaurant | {"title": "남산도서관 구내식당"}
        self.assertFalse(trip_plan.available(cafeteria, day, set()))
        park = places()[0] | {"title": "남산공원"}
        library = park | {"content_id": 999, "content_type": 14, "title": "남산도서관"}
        self.assertGreater(trip_plan.style_score(park, {"nature"}, set()),
                           trip_plan.style_score(library, {"nature"}, set()))

    def test_each_pace_uses_its_stay_times_and_reports_free_time(self):
        sight = places()[0]
        day = date(2026, 12, 3)
        relaxed = trip_plan.timing(sight, day, HOTEL, HOTEL, 600, 1140, "relaxed")
        full = trip_plan.timing(sight, day, HOTEL, HOTEL, 600, 1140, "full")
        self.assertEqual(relaxed[2] - relaxed[1], 160)
        self.assertEqual(full[2] - full[1], 110)
        with patch.object(trip_plan, "load_candidates", return_value=places()):
            result = trip_plan.build(None, spec(days=1))
        only_day = result["days"][0]
        self.assertEqual(only_day["free_min"], trip_plan.minutes(only_day["end"]) -
                         trip_plan.minutes(only_day["finish"]))

    def test_hotel_search_filters_category_coordinates_and_url(self):
        class Response:
            status_code = 200
            text = ""

            def json(self):
                return {"documents": [
                    {"place_name": "호텔 A", "category_group_code": "AD5", "y": "37.56", "x": "126.98",
                     "place_url": "http://place.map.kakao.com/123", "road_address_name": "서울"},
                    {"place_name": "다른 장소", "category_group_code": "FD6", "y": "37.56", "x": "126.98",
                     "place_url": "http://place.map.kakao.com/456"},
                    {"place_name": "외부 링크", "category_group_code": "AD5", "y": "37.56", "x": "126.98",
                     "place_url": "https://example.com/redirect"}]}
        with patch.object(kakao, "KEY", "test"), patch.object(kakao, "used_today", return_value=0), \
             patch.object(kakao, "log_call"), patch.object(kakao.httpx, "get", return_value=Response()) as get:
            result = kakao.search_hotels(None, "서울 호텔")
        self.assertEqual(get.call_args.kwargs["params"]["category_group_code"], "AD5")
        self.assertEqual(result["items"], [{"name": "호텔 A", "addr": "서울", "lat": 37.56,
                                           "lon": 126.98, "kakao_url": "https://place.map.kakao.com/123"}])

    def test_plan_endpoint_rejects_duplicate_saved_places_before_db(self):
        request = main.TripPlanRequest(
            hotel=HOTEL, start_date=datetime.now(limits.KST).date(), days=2,
            arrival_time="10:00", departure_time="18:00", fixed_days=[[12001], [12001]])
        with patch.object(main, "connect", side_effect=AssertionError("DB should not be called")):
            with self.assertRaises(HTTPException) as error:
                main.plan_trip(request, Response())
        self.assertEqual(error.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
