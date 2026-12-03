"""주변 숙소는 카카오 숙박 후보만 받고 예약 서비스로 검색 연결한다."""
import unittest
from unittest.mock import patch

from fastapi import HTTPException, Response

from app import kakao, main, pages


class Conn:
    def __init__(self, place=None):
        self.place = place
        self.sql = ""

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql, *_):
        self.sql = sql
        return self

    def fetchone(self):
        return self.place

    def fetchall(self):
        return []


class KakaoResponse:
    status_code = 200
    text = ""

    def json(self):
        return {"documents": [
            {"place_name": "숙소 A", "road_address_name": "서울 종로구", "distance": "420",
             "x": "126.981", "y": "37.572", "place_url": "http://place.map.kakao.com/123",
             "rating": 5, "price": 10000},
            {"place_name": "위험 링크", "distance": "200",
             "x": "126.982", "y": "37.573", "place_url": "https://example.com/redirect"},
            {"place_name": "잘못된 좌표", "distance": "200", "x": "nan", "y": "37.573",
             "place_url": "https://place.map.kakao.com/999"},
        ]}


class LodgingsTests(unittest.TestCase):
    def test_kakao_category_query_and_minimal_fields(self):
        with patch.object(kakao, "KEY", "test-key"), patch.object(kakao, "used_today", return_value=0), \
             patch.object(kakao, "log_call") as log, patch.object(kakao.httpx, "get", return_value=KakaoResponse()) as get:
            result = kakao.lodgings(Conn(), 37.57, 126.98)
        self.assertEqual(get.call_args.args[0], kakao.CATEGORY_URL)
        self.assertEqual(get.call_args.kwargs["params"], {
            "category_group_code": "AD5", "x": 126.98, "y": 37.57,
            "radius": 10000, "sort": "distance", "size": 6})
        self.assertEqual(result, {"status": "ok", "items": [
            {"name": "숙소 A", "addr": "서울 종로구", "distance_m": 420,
             "lat": 37.572, "lon": 126.981,
             "kakao_url": "https://place.map.kakao.com/123"}]})
        log.assert_called_once()

    def test_no_key_or_quota_does_not_call_kakao(self):
        with patch.object(kakao, "KEY", ""):
            self.assertEqual(kakao.lodgings(Conn(), 37.57, 126.98)["status"], "disabled")
        with patch.object(kakao, "KEY", "test-key"), \
             patch.object(kakao, "used_today", return_value=kakao.DAILY_LIMIT), \
             patch.object(kakao.httpx, "get") as get:
            self.assertEqual(kakao.lodgings(Conn(), 37.57, 126.98)["status"], "limit")
        get.assert_not_called()

    def test_endpoint_uses_saved_place_coordinates(self):
        conn = Conn({"lat": 37.57, "lon": 126.98})
        with patch.object(main, "connect", return_value=conn), \
             patch.object(main.kakao, "lodgings", return_value={"status": "ok", "items": []}) as find:
            response = Response()
            self.assertEqual(main.lodgings(response, 123), {"status": "ok", "items": [],
                                                            "center": {"lat": 37.57, "lon": 126.98}})
            self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertIn("WHERE content_id = %s", conn.sql)
        find.assert_called_once_with(conn, 37.57, 126.98)

    def test_missing_place_does_not_call_kakao(self):
        with patch.object(main, "connect", return_value=Conn()), \
             patch.object(main.kakao, "lodgings") as find:
            with self.assertRaises(HTTPException) as error:
                main.lodgings(Response(), 123)
        self.assertEqual(error.exception.status_code, 404)
        find.assert_not_called()

    def test_public_place_has_lodging_entrypoint(self):
        row = {"content_id": 123, "content_type": 39, "title": "가게",
               "addr": "서울 종로구", "area_code": 1, "lat": 37.57,
               "lon": 126.98, "image_url": None, "overview": "소개"}
        with patch.object(pages, "cached", side_effect=lambda _, build: build(Conn(row))):
            html = pages.place_page(123).body.decode()
        self.assertIn('href="/?lodgings=123"', html)


if __name__ == "__main__":
    unittest.main()
