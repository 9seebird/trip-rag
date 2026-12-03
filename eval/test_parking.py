"""주차장 위치 후보는 검증된 카카오 PK6 장소만 선택할 때 조회한다."""
import unittest
from unittest.mock import patch

from fastapi import HTTPException, Response

from app import kakao, main


class Conn:
    def __init__(self, row=None):
        self.row = row
        self.sql = ""

    def __enter__(self): return self
    def __exit__(self, *_): return False
    def execute(self, sql, *_):
        self.sql = sql
        return self
    def fetchone(self): return self.row


class KakaoResponse:
    status_code = 200
    text = ""

    def json(self):
        def row(name, distance, x="126.98", y="37.56", url="http://place.map.kakao.com/123", category="PK6"):
            return {"place_name": name, "distance": distance, "x": x, "y": y,
                    "place_url": url, "category_group_code": category, "road_address_name": "서울 중구"}
        return {"documents": [
            row("먼 곳", "900"), row("가까운 곳", "100"), row("중간", "400"), row("넷째", "1100"),
            row("음식점", "50", category="FD6"), row("외부 링크", "200", url="https://example.com/123"),
            row("좌표 오류", "300", x="nan"), row("반경 밖", "1600"),
        ]}


class ParkingTests(unittest.TestCase):
    def test_kakao_parking_filters_sorts_and_does_not_claim_live_data(self):
        with patch.object(kakao, "KEY", "test-key"), patch.object(kakao, "used_today", return_value=0), \
             patch.object(kakao, "log_call"), patch.object(kakao.httpx, "get", return_value=KakaoResponse()) as get:
            result = kakao.parking(Conn(), 37.56, 126.98)
        self.assertEqual(get.call_args.args[0], kakao.CATEGORY_URL)
        self.assertEqual(get.call_args.kwargs["params"]["category_group_code"], "PK6")
        self.assertEqual([item["name"] for item in result["items"]], ["가까운 곳", "중간", "먼 곳"])
        self.assertEqual(result["items"][0]["kakao_url"], "https://place.map.kakao.com/123")
        self.assertNotIn("price", result["items"][0])
        self.assertNotIn("available_spaces", result["items"][0])

    def test_no_key_or_shared_quota_skips_network(self):
        with patch.object(kakao, "KEY", ""):
            self.assertEqual(kakao.parking(Conn(), 37.56, 126.98)["status"], "disabled")
        with patch.object(kakao, "KEY", "test-key"), \
             patch.object(kakao, "used_today", return_value=kakao.DAILY_LIMIT), \
             patch.object(kakao.httpx, "get") as get:
            self.assertEqual(kakao.parking(Conn(), 37.56, 126.98)["status"], "limit")
        get.assert_not_called()

    def test_api_uses_database_place_and_includes_tourapi_text(self):
        conn = Conn({"lat": 37.56, "lon": 126.98, "parking": "유료 주차장"})
        with patch.object(main, "connect", return_value=conn), \
             patch.object(main.kakao, "parking", return_value={"status": "ok", "items": []}) as find:
            response = Response()
            data = main.parking(response, 123)
        self.assertEqual(data["parking_text"], "유료 주차장")
        self.assertEqual(data["center"], {"lat": 37.56, "lon": 126.98})
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertIn("WHERE content_id = %s", conn.sql)
        find.assert_called_once_with(conn, 37.56, 126.98)

    def test_unknown_place_does_not_query_kakao(self):
        with patch.object(main, "connect", return_value=Conn()), \
             patch.object(main.kakao, "parking") as find:
            with self.assertRaises(HTTPException) as error:
                main.parking(Response(), 999)
        self.assertEqual(error.exception.status_code, 404)
        find.assert_not_called()


if __name__ == "__main__":
    unittest.main()
