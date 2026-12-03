"""반나절 자동차 도로 경로는 DB 좌표·구간 응답·호출 한도를 지킨다."""
import unittest
from unittest.mock import patch

from fastapi import HTTPException, Response
from fastapi.testclient import TestClient

from app import main, road_route


class Conn:
    def __init__(self, rows):
        self.rows = rows
        self.sql = ""

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql, *_):
        self.sql = sql
        return self

    def fetchall(self):
        return self.rows


class KakaoResponse:
    status_code = 200

    def json(self):
        return {"routes": [{"result_code": 0, "sections": [
            {"distance": 9000, "duration": 1500,
             "roads": [{"vertexes": [129.0, 35.0, 129.01, 35.01]}]},
            {"distance": 8700, "duration": 1380,
             "roads": [{"vertexes": [129.01, 35.01, 129.02, 35.02]}]},
        ]}]}


class RoadRouteTests(unittest.TestCase):
    def setUp(self):
        self.rows = [{"content_id": 1, "lat": 35.0, "lon": 129.0},
                     {"content_id": 2, "lat": 35.01, "lon": 129.01},
                     {"content_id": 3, "lat": 35.02, "lon": 129.02}]

    def test_one_request_returns_ordered_road_legs_and_geometry(self):
        conn = Conn(self.rows[::-1])
        with patch.object(road_route, "KEY", "test-key"), \
             patch.object(road_route, "used_today", return_value=0), \
             patch.object(road_route.cache, "get", return_value=None), \
             patch.object(road_route.cache, "put") as put, \
             patch.object(road_route, "log_call") as log, \
             patch.object(road_route.httpx, "get", return_value=KakaoResponse()) as get:
            result = road_route.get(conn, [1, 2, 3])
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["distance_m"], 17700)
        self.assertEqual(result["duration_sec"], 2880)
        self.assertEqual(result["paths"][0], [[35.0, 129.0], [35.01, 129.01]])
        self.assertEqual(get.call_args.args[0], road_route.URL)
        self.assertEqual(get.call_args.kwargs["params"]["waypoints"], "129.0100000,35.0100000")
        self.assertEqual(get.call_args.kwargs["params"]["summary"], "false")
        self.assertNotIn("test-key", str(result))
        put.assert_called_once()
        log.assert_called_once()

    def test_invalid_place_and_quota_never_call_external_api(self):
        with patch.object(road_route, "KEY", "test-key"), \
             patch.object(road_route.httpx, "get") as get:
            self.assertEqual(road_route.get(Conn(self.rows[:1]), [1, 2])["status"], "invalid")
            with patch.object(road_route.cache, "get", return_value=None), \
                 patch.object(road_route, "used_today", return_value=road_route.DAILY_LIMIT):
                self.assertEqual(road_route.get(Conn(self.rows), [1, 2, 3])["status"], "limit")
        get.assert_not_called()

    def test_bad_api_shape_keeps_estimate(self):
        self.assertIsNone(road_route._parse({"routes": [{"result_code": 0, "sections": []}]}, 2))
        self.assertIsNone(road_route._parse({"routes": [{"result_code": 0, "sections": [
            {"distance": -1, "duration": 100}, {"distance": 4, "duration": 5}]}]}, 2))

    def test_public_endpoint_rejects_duplicate_or_extra_places(self):
        with self.assertRaises(HTTPException):
            main.course_route(Response(), "1,2,2")
        with self.assertRaises(HTTPException):
            main.course_route(Response(), "1,2,3,4,5")

    def test_public_endpoint_passes_only_ordered_ids_to_route_service(self):
        with patch.object(main, "connect", return_value=Conn(self.rows)) as connect, \
             patch.object(main.road_route, "get", return_value={"status": "limit", "legs": []}) as route:
            response = TestClient(main.app).get("/api/course/route?ids=3,1,2")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.json()["status"], "limit")
        self.assertEqual(route.call_args.args[1], [3, 1, 2])
        connect.assert_called_once()


if __name__ == "__main__":
    unittest.main()
