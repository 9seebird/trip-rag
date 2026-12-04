"""숙소를 기준으로 1~3일 여행 후보를 짠다.

한국관광공사 장소 DB만 방문지 후보로 사용한다. 모델이나 길찾기 API를 부르지 않는다.
시간은 직선거리 보정 추정치이며, 화면에서 실제 경로가 아님을 밝힌다.
"""
from __future__ import annotations

import math
import re
from datetime import date, timedelta

from .course import CAFE_CAT3, CAFE_RE, RESTRICTED_MEAL_RE, haversine, is_cafe
from .hours import parse as parse_hours

TYPES = [12, 14, 15, 28, 39]
STYLE_WORDS = {
    "nature": re.compile(r"숲|산|바다|해변|해수욕|호수|공원|정원|수목원|폭포|계곡|산책|둘레길"),
    "culture": re.compile(r"박물관|미술관|전시|역사|유적|사찰|궁|문화|기념관|성곽"),
    "photo": re.compile(r"전망|야경|포토|풍경|해변|바다|정원|공원|마을|등대"),
    "activity": re.compile(r"체험|레포츠|액티비티|자전거|카약|승마|요트|캠핑"),
}
PACE_SLOTS = {
    "relaxed": ["sight", "meal", "sight"],
    "balanced": ["sight", "meal", "sight", "cafe"],
    "full": ["sight", "sight", "meal", "sight", "cafe"],
}
STAY = {
    "relaxed": {"sight": 160, "meal": 100, "cafe": 70},
    "balanced": {"sight": 140, "meal": 90, "cafe": 60},
    "full": {"sight": 110, "meal": 75, "cafe": 50},
}
RESTRICTED_MEAL = re.compile(RESTRICTED_MEAL_RE)


def minutes(value: str) -> int:
    hour, minute = map(int, value.split(":"))
    return hour * 60 + minute


def clock(value: int) -> str:
    return f"{value // 60:02d}:{value % 60:02d}"


def travel_minutes(a: dict, b: dict) -> int:
    km = haversine(float(a["lat"]), float(a["lon"]), float(b["lat"]), float(b["lon"]))
    return max(5, math.ceil(km * 1.3 / 35 * 60 / 5) * 5) if km >= .1 else 0


def closed_on(hours: dict | None, day: date) -> bool:
    if not hours or hours.get("always_open"):
        return False
    weekday = day.weekday()
    if weekday in hours.get("closed_dow", []):
        return True
    nth = (day.day - 1) // 7 + 1
    last = (day + timedelta(days=7)).month != day.month
    return any(dow == weekday and (week == nth or week == -1 and last)
               for week, dow in hours.get("closed_nth", []))


def load_candidates(conn, hotel: dict, radius_km: float = 30) -> list[dict]:
    lat, lon = float(hotel["lat"]), float(hotel["lon"])
    lat_delta = radius_km / 111
    lon_delta = radius_km / (111 * max(.2, math.cos(math.radians(lat))))
    rows = conn.execute("""
        WITH nearby AS (
          SELECT content_id, content_type, title, addr, lat, lon, image_url, overview, cat3,
                 public_indoor AS indoor, baby_ok, pet_allowed,
                 public_usetime AS usetime, public_restdate AS restdate,
                 public_corrections, event_start, event_end,
                 6371 * 2 * asin(sqrt(
                   power(sin(radians(lat - %(lat)s) / 2), 2) +
                   cos(radians(%(lat)s)) * cos(radians(lat)) *
                   power(sin(radians(lon - %(lon)s) / 2), 2))) AS km
          FROM public_places
          WHERE content_type = ANY(%(types)s) AND lat BETWEEN %(lat_min)s AND %(lat_max)s
            AND lon BETWEEN %(lon_min)s AND %(lon_max)s
            AND NOT (content_type = 39 AND title ~* %(restricted_meal)s)
        ), ranked AS (
          SELECT *, row_number() OVER (
            PARTITION BY content_type,
              CASE WHEN content_type = 39 AND (cat3 = %(cafe_cat)s OR title ~* %(cafe_re)s)
                   THEN 1 ELSE 0 END
            ORDER BY km, content_id) rank
          FROM nearby WHERE km <= %(radius)s
        )
        SELECT * FROM ranked WHERE rank <= 70 ORDER BY km, content_id
    """, {"lat": lat, "lon": lon, "types": TYPES, "lat_min": lat - lat_delta,
           "lat_max": lat + lat_delta, "lon_min": lon - lon_delta,
           "lon_max": lon + lon_delta, "radius": radius_km,
           "cafe_cat": CAFE_CAT3, "cafe_re": CAFE_RE,
           "restricted_meal": RESTRICTED_MEAL_RE}).fetchall()
    return [dict(row) for row in rows]


def slot_of(place: dict) -> str:
    if place["content_type"] == 39:
        return "cafe" if is_cafe(place) else "meal"
    return "sight"


def available(place: dict, day: date, companions: set[str]) -> bool:
    if slot_of(place) == "meal" and RESTRICTED_MEAL.search(place.get("title") or ""):
        return False
    if "pet" in companions and place.get("pet_allowed") is False:
        return False
    if "kids" in companions and place.get("baby_ok") is False:
        return False
    if place["content_type"] == 15:
        if not place.get("event_start") or not place.get("event_end"):
            return False
        if not place["event_start"] <= day <= place["event_end"]:
            return False
    return not closed_on(parse_hours(place.get("usetime"), place.get("restdate")), day)


def style_score(place: dict, styles: set[str], companions: set[str]) -> float:
    title = place.get("title") or ""
    content_type = place["content_type"]
    score = 0.0
    for style in styles:
        if style == "food" and content_type == 39:
            score += 2
        if style == "culture" and content_type == 14:
            score += 3
        if style == "activity" and content_type == 28:
            score += 3
        if style in STYLE_WORDS and STYLE_WORDS[style].search(title):
            score += 3
    if "kids" in companions and place.get("baby_ok") is True:
        score += 1
    if "pet" in companions and place.get("pet_allowed") is True:
        score += 2
    if "solo" in companions and content_type in (12, 14):
        score += .5
    if "partner" in companions and STYLE_WORDS["photo"].search(title):
        score += 1.5
    if "friends" in companions and (content_type == 28 or STYLE_WORDS["activity"].search(title)):
        score += 1.5
    if place.get("image_url"):
        score += .3
    if place.get("overview"):
        score += .2
    if content_type == 14 and "도서관" in title:
        score -= 8
    return score


def timing(place: dict, day: date, previous: dict, hotel: dict, current: int,
           end: int, pace: str) -> tuple[int, int, int] | None:
    leg = travel_minutes(previous, place)
    arrive = current + leg
    hours = parse_hours(place.get("usetime"), place.get("restdate"))
    if hours and hours.get("open") is not None:
        if arrive < hours["open"]:
            if hours["open"] - arrive > 45:
                return None
            arrive = hours["open"]
        if arrive + STAY[pace][slot_of(place)] > hours["close"]:
            return None
    leave = arrive + STAY[pace][slot_of(place)]
    if leave + travel_minutes(place, hotel) > end:
        return None
    return leg, arrive, leave


def public_stop(place: dict, leg: int, arrive: int, leave: int,
                styles: set[str], companions: set[str]) -> dict:
    notes = []
    if "pet" in companions and place.get("pet_allowed") is not True:
        notes.append("반려견 동반 가능 여부 확인")
    if "kids" in companions and place.get("baby_ok") is not True:
        notes.append("아이 동반 시설 정보 확인")
    if not parse_hours(place.get("usetime"), place.get("restdate")):
        notes.append("운영시간·휴무 확인")
    matching = [s for s in styles if s in STYLE_WORDS and STYLE_WORDS[s].search(place.get("title") or "")]
    reason = "선택한 취향과 가까운 위치를 고려했어요" if matching else "동선과 장소 유형을 고려했어요"
    return {"content_id": place["content_id"], "title": place["title"],
            "type": place["content_type"], "slot": slot_of(place),
            "addr": place.get("addr") or "", "lat": place["lat"], "lon": place["lon"],
            "image": place.get("image_url"), "arrive": clock(arrive), "leave": clock(leave),
            "leg_min": leg, "reason": reason, "notes": notes,
            "corrections": place.get("public_corrections") or {}}


def build(conn, spec: dict) -> dict:
    """일정당 후보 조회 한 번, 모델·외부 경로 호출 없이 결정적으로 생성한다."""
    hotel = spec["hotel"]
    pool = load_candidates(conn, hotel)
    by_id = {p["content_id"]: p for p in pool}
    styles = set(spec.get("styles") or [])
    companions = set(spec.get("companions") or [])
    fixed = spec.get("fixed_days") or [None] * spec["days"]
    fixed_ids = {cid for group in fixed if group for cid in group}
    excluded = set(spec.get("excluded_ids") or [])
    pinned = set(spec.get("pinned_ids") or [])
    used = set(fixed_ids)
    out_days = []
    for index in range(spec["days"]):
        day = spec["start_date"] + timedelta(days=index)
        start = minutes(spec["arrival_time"]) if index == 0 else 9 * 60 + 30
        end = minutes(spec["departure_time"]) if index == spec["days"] - 1 else 19 * 60
        current, previous = start, hotel
        stops, notes = [], []
        if fixed[index] is not None:
            choices = [by_id[cid] for cid in fixed[index] if cid in by_id]
            if len(choices) < len(fixed[index]):
                notes.append("저장한 장소 중 현재 후보에 없는 곳은 제외했어요.")
            slots = [slot_of(p) for p in choices]
        else:
            choices = []
            slots = PACE_SLOTS[spec["pace"]]
        pinned_places = [by_id[cid] for cid in spec.get("pinned_ids") or [] if cid in by_id] if fixed[index] is None else []
        for slot in slots:
            if fixed[index] is not None:
                place = choices.pop(0)
                candidate_time = timing(place, day, previous, hotel, current, end, spec["pace"])
                if not candidate_time:
                    notes.append(f"{place['title']}의 방문 시간이나 숙소 복귀 시간을 확인하세요.")
                    leg = travel_minutes(previous, place)
                    arrive = current + leg
                    leave = arrive + STAY[spec["pace"]][slot_of(place)]
                else:
                    leg, arrive, leave = candidate_time
            else:
                possible = []
                for place in pool:
                    cid = place["content_id"]
                    if cid in used or cid in excluded or cid in {s["content_id"] for s in stops}:
                        continue
                    if slot_of(place) != slot or not available(place, day, companions):
                        continue
                    candidate_time = timing(place, day, previous, hotel, current, end, spec["pace"])
                    if not candidate_time:
                        continue
                    leg, arrive, leave = candidate_time
                    is_pinned = cid in pinned
                    score = (100 if is_pinned else 0) + style_score(place, styles, companions) * 2
                    score -= haversine(previous["lat"], previous["lon"], place["lat"], place["lon"]) * .7
                    score -= haversine(place["lat"], place["lon"], hotel["lat"], hotel["lon"]) * .2
                    possible.append((score, -cid, place, leg, arrive, leave))
                if not possible:
                    notes.append(f"{dict(sight='볼거리', meal='식사', cafe='카페')[slot]} 후보를 일정에 넣지 못했어요.")
                    continue
                _, _, place, leg, arrive, leave = max(possible)
                pinned.discard(place["content_id"])
                used.add(place["content_id"])
            stops.append(public_stop(place, leg, arrive, leave, styles, companions))
            previous, current = place, leave
        if pinned_places and pinned:
            notes.append("고정한 장소 중 방문 시간에 맞지 않는 곳은 넣지 못했어요.")
        return_min = travel_minutes(previous, hotel) if stops else 0
        out_days.append({"date": day.isoformat(), "start": clock(start), "end": clock(end),
                         "stops": stops, "return_min": return_min,
                         "finish": clock(current + return_min),
                         "free_min": max(0, end - current - return_min), "notes": notes})
    return {"hotel": hotel, "days": out_days, "source": "rule",
            "notice": "이동 시간은 직선거리로 어림한 자동차 기준입니다. 실제 경로·교통 상황과 다를 수 있어요."}
