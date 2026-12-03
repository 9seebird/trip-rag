"""반나절 코스의 선택된 순서를 카카오모빌리티 자동차 경로로 확인한다.

DB 장소 좌표만 사용하고, 코스가 화면에 나온 뒤 한 번 조회한다. 조회 실패 시
직선거리 기반 코스는 그대로 남긴다. 비용을 막기 위해 별도 일일 한도와 1시간 캐시를 둔다.
"""
import math
import os
import time
from datetime import datetime, timezone

import httpx

from ingest.db import log_call, used_today
from . import cache


URL = "https://apis-navi.kakaomobility.com/v1/directions"
KEY = os.getenv("KAKAO_REST_KEY", "").strip()
DAILY_LIMIT = max(0, int(os.getenv("KAKAO_ROUTE_DAILY_LIMIT", "800")))
MAX_POINTS_PER_LEG = 1200


def _path(section):
    points = []
    for road in section.get("roads") or []:
        vertices = road.get("vertexes") if isinstance(road, dict) else None
        if not isinstance(vertices, list) or len(vertices) % 2:
            continue
        for lon, lat in zip(vertices[::2], vertices[1::2]):
            try:
                lon, lat = float(lon), float(lat)
            except (TypeError, ValueError):
                continue
            if math.isfinite(lat) and math.isfinite(lon) and 33 <= lat <= 39 and 124 <= lon <= 132:
                point = [round(lat, 6), round(lon, 6)]
                if not points or points[-1] != point:
                    points.append(point)
    if len(points) > MAX_POINTS_PER_LEG:
        last = points[-1]
        step = math.ceil((len(points) - 1) / (MAX_POINTS_PER_LEG - 1))
        points = points[::step]
        if points[-1] != last:
            points.append(last)
    return points


def _parse(body, expected_legs):
    routes = body.get("routes") if isinstance(body, dict) else None
    if not isinstance(routes, list) or not routes or not isinstance(routes[0], dict):
        return None
    route = routes[0]
    if route.get("result_code") not in (None, 0):
        return None
    sections = route.get("sections")
    if not isinstance(sections, list) or len(sections) != expected_legs:
        return None
    legs, paths = [], []
    for section in sections:
        if not isinstance(section, dict):
            return None
        distance, duration = section.get("distance"), section.get("duration")
        if (isinstance(distance, bool) or isinstance(duration, bool)
                or not isinstance(distance, int) or not isinstance(duration, int)
                or not 0 <= distance <= 1_500_000 or not 0 <= duration <= 172_800):
            return None
        legs.append({"distance_m": distance, "duration_sec": duration})
        paths.append(_path(section))
    return {"status": "ok", "legs": legs, "paths": paths,
            "distance_m": sum(leg["distance_m"] for leg in legs),
            "duration_sec": sum(leg["duration_sec"] for leg in legs),
            "fetched_at": datetime.now(timezone.utc).isoformat()}


def get(conn, ids):
    """선택 순서의 2~4개 DB 장소를 한 경로 요청으로 조회한다."""
    rows = conn.execute("SELECT content_id, lat, lon FROM places WHERE content_id = ANY(%s)", (ids,)).fetchall()
    by_id = {int(row["content_id"]): row for row in rows}
    places = [by_id.get(cid) for cid in ids]
    if len(places) != len(ids) or any(place is None for place in places):
        return {"status": "invalid", "legs": []}
    for place in places:
        try:
            lat, lon = float(place["lat"]), float(place["lon"])
        except (TypeError, ValueError):
            return {"status": "invalid", "legs": []}
        if (not math.isfinite(lat) or not math.isfinite(lon)
                or not 33 <= lat <= 39 or not 124 <= lon <= 132):
            return {"status": "invalid", "legs": []}
    if not KEY:
        return {"status": "disabled", "legs": []}

    key = cache.make_key("road_route", ids=ids,
                         coords=[[round(float(place["lat"]), 6), round(float(place["lon"]), 6)]
                                 for place in places])
    hit = cache.get(conn, "road_route", key)
    if hit:
        return hit | {"cached": True}
    if used_today(conn, "kakao_mobility") >= DAILY_LIMIT:
        return {"status": "limit", "legs": []}

    coord = lambda place: f'{float(place["lon"]):.7f},{float(place["lat"]):.7f}'
    params = {"origin": coord(places[0]), "destination": coord(places[-1]),
              "priority": "RECOMMEND", "summary": "false", "alternatives": "false"}
    if len(places) > 2:
        params["waypoints"] = "|".join(coord(place) for place in places[1:-1])
    started = time.monotonic()
    try:
        response = httpx.get(URL, params=params, headers={"Authorization": f"KakaoAK {KEY}"}, timeout=7.0)
        elapsed_ms = int((time.monotonic() - started) * 1000)
        parsed = _parse(response.json(), len(ids) - 1) if response.status_code == 200 else None
        log_call(conn, "kakao_mobility", "course_route", bool(parsed), response.status_code, elapsed_ms,
                 note=None if parsed else f"http:{response.status_code} or invalid route")
        if parsed:
            cache.put(conn, "road_route", key, parsed)
            return parsed
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
        log_call(conn, "kakao_mobility", "course_route", False, None,
                 int((time.monotonic() - started) * 1000), note=type(exc).__name__)
    return {"status": "unavailable", "legs": []}
