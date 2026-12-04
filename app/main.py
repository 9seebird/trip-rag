import hmac
import os
import time
import re
import yaml
from datetime import date, datetime, timedelta
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictBool, StrictStr

from ingest.config import EMBED_MODEL
from ingest.db import connect
from ingest.migrate import apply as apply_migrations
from . import cache, kakao, limits, pages, quality, road_route, verified, weather
from .course import build as build_course
from .trip_plan import build as build_trip, minutes as trip_minutes
from .extract import AREA_NAME
from .search import _row, attach_crowd, crowd_level, find as run_find, run as run_search

# 운영(PUBLIC=1)에서는 API 문서·통계를 닫는다. 통계에는 비용이 찍힌다.
PUBLIC = os.getenv("PUBLIC", "0") == "1"
KAKAO_JS_KEY = os.getenv("KAKAO_JS_KEY", "")
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "")          # 비어 있으면 관리 API 를 닫는다

app = FastAPI(title="trip-rag", docs_url=None if PUBLIC else "/docs",
              redoc_url=None, openapi_url=None if PUBLIC else "/openapi.json")
limited = [Depends(limits.check)]


@app.on_event("startup")
def _migrate():
    """init.sql 은 DB 첫 기동 때만 돈다. 그 뒤의 스키마 변경은 여기서 따라잡는다."""
    try:
        with connect() as conn:
            applied = apply_migrations(conn, quiet=True)
            conn.execute("DELETE FROM inquiries WHERE expires_at <= now()")
        if applied:
            print(f"[migrate] 적용: {', '.join(applied)}")
    except Exception as e:
        print(f"[migrate] 실패: {e}")
        raise


@app.get("/api/health")
def health():
    with connect() as conn:
        conn.execute("SELECT 1")
    return {"ok": True}


@app.get("/api/config")
def config():
    """화면이 처음 한 번 부른다. 지역 목록은 '검색 가능한(색인된) 곳이 있는 지역' 만."""
    with connect() as conn:
        rows = conn.execute(
            """SELECT p.area_code, count(DISTINCT p.content_id) places,
                      count(DISTINCT c.content_id) indexed
               FROM places p LEFT JOIN chunks c ON c.content_id = p.content_id AND c.model = %s
               GROUP BY p.area_code ORDER BY p.area_code""", (EMBED_MODEL,)).fetchall()
    regions = [{"code": r["area_code"], "name": AREA_NAME.get(r["area_code"], str(r["area_code"])),
                "places": r["places"], "indexed": r["indexed"]}
               for r in rows if r["indexed"] > 0]
    return {"kakao_js_key": KAKAO_JS_KEY, "regions": regions}


@app.get("/api/stats")
def stats():
    if PUBLIC:
        raise HTTPException(404)
    with connect() as conn:
        progress = [dict(r) for r in conn.execute("SELECT * FROM ingest_progress").fetchall()]
        used = conn.execute("SELECT used FROM tour_quota_today").fetchone()["used"]
        models = [dict(r) for r in conn.execute(
            """SELECT model, dim, count(*) chunks, count(DISTINCT content_id) places
               FROM chunks GROUP BY model, dim""").fetchall()]
        cost = conn.execute(
            """SELECT coalesce(sum(cost_krw),0) krw, coalesce(sum(tokens),0) tok
               FROM api_calls WHERE api='bizrouter'""").fetchone()
    return {"tour_calls_today": used, "progress": progress, "models": models,
            "bizrouter_cost_krw": float(cost["krw"]), "bizrouter_tokens": cost["tok"],
            "requests": limits.usage()}


@app.get("/api/find", dependencies=limited)
def find(
    q: str = Query(..., min_length=1, max_length=100),
    area: int | None = None,
    limit: int = Query(12, ge=1, le=20),
    lat: float | None = Query(None, ge=33, le=39, description="'내 근처' — 위도 (국내 범위)"),
    lon: float | None = Query(None, ge=124, le=132),
    radius: float = Query(10, ge=1, le=50, description="'내 근처' 반경 km"),
    off: str | None = Query(None, max_length=60, description="질문에서 뽑았지만 끈 조건. 쉼표로 (area,indoor,pet,access,types,when,side,city)"),
    indoor: bool | None = Query(None, description="조건 칩으로 직접 켠 실내(true)/야외(false)"),
    pet: bool | None = None,
    access: bool | None = None,
):
    """서비스 화면용 검색 (조건 필터 + 의미 검색). 같은 질문은 캐시에서 바로 돌려준다."""
    near = (lat, lon, radius) if lat is not None and lon is not None else None
    qn = " ".join(q.split())
    offs = sorted({f for f in (off or "").split(",") if f in OFFABLE})
    adds = {k: v for k, v in (("indoor", indoor), ("pet", pet or None), ("access", access or None)) if v is not None}
    # 위치는 약 100m 단위로 묶어 캐시를 같이 쓴다. 날짜를 넣는 건 '이번 주말 축제' 같은 질문 때문
    t0 = time.time()
    with connect() as conn:
        key = cache.make_key("find", v=4, correction=verified.revision(conn), q=qn, area=area,
                             limit=limit, day=time.strftime("%Y%m%d"),
                             near=[round(lat, 3), round(lon, 3), radius] if near else None,
                             off=offs or None, add=adds or None)
        hit = cache.get(conn, "find", key)
        if hit:
            cache.log(conn, "find", qn, area, bool(near), 0 if hit.get("weak") else len(hit.get("items", [])),
                      int((time.time() - t0) * 1000), cached=True)
            return hit | {"cached": True}
        try:
            # Gemini 생성 모델 리랭크는 20~40초라 5초 상한에 거의 항상 걸린다 → 리랭커 대신 하이브리드(키워드+의미).
            # 빠른 리랭커가 생기면 use_rerank=True 로 되돌린다 (상한은 search.RERANK_TIMEOUT).
            out = run_find(conn, qn, limit, overrides={"area": area, **adds}, use_rerank=False, near=near,
                           hybrid=True, off=offs)
        except Exception as e:
            cache.log(conn, "find", qn, area, bool(near), None, int((time.time() - t0) * 1000),
                      ok=False, note=str(e))
            raise
        # 우리 데이터에 없는 말이 섞였으면 카카오에서 보충한다 (키가 없으면 꺼짐, app/kakao.py)
        out["outside"] = []
        missing = out["weak"] or out["unknown"] or out["expanded"]
        if kakao.enabled() and (missing or out.get("thin")):
            # 데이터에 없는 말이면 그 말로, 종류만 모자라면('광명 카페' 3곳) '광명 카페' 로 찾는다
            kq = (out.get("lookup") if missing else out.get("thin_lookup")) or qn
            if area and not near and AREA_NAME.get(area) and AREA_NAME[area] not in kq:
                kq = f"{AREA_NAME[area]} {kq}"
            out["outside"] = kakao.keyword(conn, kq, near=near)
        cache.put(conn, "find", key, out)
        cache.log(conn, "find", qn, area, bool(near), 0 if out["weak"] else len(out["items"]),
                  int((time.time() - t0) * 1000))
        return out


OFFABLE = {"area", "indoor", "pet", "access", "types", "when", "baby", "side", "city"}


# ── 결과 피드백 ──────────────────────────────────────────────────────────────
class Feedback(BaseModel):
    q: str = Field(..., min_length=1, max_length=100)
    vote: int = Field(..., ge=-1, le=1)
    content_id: int | None = None          # 없으면 '이 검색 결과 전체'
    rank: int | None = Field(None, ge=1, le=50)
    area: int | None = None


@app.post("/api/feedback", dependencies=limited)
def feedback(f: Feedback):
    """좋아요(1)/별로(-1). 0 이면 같은 (질문, 장소)의 이전 표시를 지운다(취소)."""
    q = " ".join(f.q.split())
    with connect() as conn:
        # 한 사람이 같은 걸 여러 번 누르는 걸 구별할 수 없어(IP 를 안 남긴다) 화면이 한 번만 보내게 한다.
        # 취소는 가장 최근 것 하나만 지운다
        if f.vote == 0:
            conn.execute("""DELETE FROM feedback WHERE id = (
                              SELECT id FROM feedback WHERE q = %s AND content_id IS NOT DISTINCT FROM %s
                              ORDER BY ts DESC LIMIT 1)""", (q, f.content_id))
            return {"ok": True}
        if f.content_id is not None and not conn.execute(
                "SELECT 1 FROM places WHERE content_id = %s", (f.content_id,)).fetchone():
            raise HTTPException(404, "장소가 없습니다")
        conn.execute("INSERT INTO feedback (q, area, content_id, rank, vote) VALUES (%s, %s, %s, %s, %s)",
                     (q, f.area, f.content_id, f.rank, f.vote))
    return {"ok": True}


# ── 문의·개선 제안 ────────────────────────────────────────────────────────────
class Inquiry(BaseModel):
    category: Literal["question", "bug", "improvement", "other"]
    body: str = Field(..., min_length=10, max_length=2000)
    email: str | None = Field(None, max_length=254)
    source_path: str = Field("/", max_length=200)
    search_query: str | None = Field(None, max_length=100)
    email_consent: bool = False
    website: str = Field("", max_length=200)  # 사람에게는 보이지 않는 스팸 방지 칸


@app.post("/api/inquiries")
def create_inquiry(f: Inquiry, request: Request):
    """로그인 없이 접수. 연락처는 답변을 원하는 사람만 동의 후 남긴다."""
    if f.website:
        return {"ok": True}  # 자동 입력 봇에게 저장 여부를 알려주지 않는다
    body = f.body.strip()
    email = (f.email or "").strip().lower() or None
    path = f.source_path.strip()
    query = " ".join((f.search_query or "").split()) or None
    if len(body) < 10:
        raise HTTPException(422, "내용을 10자 이상 적어 주세요.")
    if email and (not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or not f.email_consent):
        raise HTTPException(422, "이메일 형식과 개인정보 수집 동의를 확인해 주세요.")
    if not re.fullmatch(r"/[A-Za-z0-9/_-]{0,199}", path) or "//" in path:
        raise HTTPException(422, "출처 페이지가 올바르지 않습니다.")
    limits.check_inquiry(request)
    with connect() as conn:
        conn.execute("DELETE FROM inquiries WHERE expires_at <= now()")
        conn.execute("""INSERT INTO inquiries (category, body, email, email_consented_at, source_path, search_query)
                        VALUES (%s, %s, %s, CASE WHEN %s THEN now() ELSE NULL END, %s, %s)""",
                     (f.category, body, email, email is not None, path, query))
    return {"ok": True}


# ── 홈 화면: 많이 찾는 검색어 · 이번 주 축제 · 주말에 여유로운 곳 ───────────────────────
_POPULAR = {"t": 0, "v": []}
_SAFE_Q = re.compile(r"^[0-9A-Za-z가-힣\s·,./~!?&()+'-]{2,30}$")


def popular_queries(conn, n=8):
    """최근 7일 검색어 중 결과가 있었고 3번 이상 나온 것. 10분마다 다시 센다.
    누가 찾았는지는 남기지 않으니 '여러 번 나온 말' 만 보여 준다 (개인정보·장난 입력이 한 번으로 뜨지 않게)."""
    if time.time() - _POPULAR["t"] < 600:
        return _POPULAR["v"]
    rows = conn.execute("""SELECT q, count(*) n FROM search_log
                           WHERE kind = 'find' AND ok AND results > 0 AND ts > now() - interval '7 days'
                           GROUP BY q HAVING count(*) >= 3 ORDER BY n DESC, max(ts) DESC LIMIT 40""").fetchall()
    out = [r["q"] for r in rows if _SAFE_Q.match(r["q"]) and not re.search(r"\d{4,}", r["q"])][:n]
    _POPULAR.update(t=time.time(), v=out)
    return out


@app.get("/api/home", dependencies=limited)
def home(area: int | None = None, lat: float | None = Query(None, ge=33, le=39),
         lon: float | None = Query(None, ge=124, le=132)):
    """검색 전 첫 화면. 지역을 고르면 그 지역, '내 근처' 면 반경 30km."""
    key = cache.make_key("home", area=area, day=time.strftime("%Y%m%d%H"),
                         near=[round(lat, 2), round(lon, 2)] if lat is not None and lon is not None else None)
    with connect() as conn:
        hit = cache.get(conn, "home", key)
        if hit:
            return hit | {"popular": popular_queries(conn)}
        where, params = ["TRUE"], {}
        if lat is not None and lon is not None:
            where.append("abs(p.lat - %(lat)s) < 0.27 AND abs(p.lon - %(lon)s) < 0.33")
            params.update(lat=lat, lon=lon)
        elif area:
            where.append("p.area_code = %(area)s"); params["area"] = area
        w = " AND ".join(where)
        # 오늘~7일 안에 하는 축제. 사진 있는 것·곧 시작하는 것 먼저
        fest = conn.execute(f"""
            SELECT p.content_id, p.title, p.addr, p.image_url image, p.area_code, p.content_type, p.lat, p.lon,
                   to_char(p.event_start, 'YYYY-MM-DD') event_start, to_char(p.event_end, 'YYYY-MM-DD') event_end
            FROM places p
            WHERE {w} AND p.content_type = 15 AND p.event_start IS NOT NULL
              AND p.event_start <= (now() AT TIME ZONE 'Asia/Seoul')::date + 7
              AND p.event_end >= (now() AT TIME ZONE 'Asia/Seoul')::date
            ORDER BY (p.image_url IS NULL), p.event_start, p.content_id LIMIT 12""", params).fetchall()
        # 이번 주말(다가오는 토·일) 예측이 낮은 관광지. 사진 있는 곳만 (첫 화면이라)
        calm = []
        try:
            calm = conn.execute(f"""
                WITH wk AS (
                  SELECT c.content_id, avg(c.rate) rate FROM crowd_forecast c
                  WHERE c.content_id IS NOT NULL AND extract(isodow FROM c.ymd) IN (6, 7)
                    AND c.ymd BETWEEN (now() AT TIME ZONE 'Asia/Seoul')::date
                                  AND (now() AT TIME ZONE 'Asia/Seoul')::date + 7
                  GROUP BY c.content_id)
                SELECT p.content_id, p.title, p.addr, p.image_url image, p.area_code, p.content_type,
                       p.lat, p.lon, round(wk.rate::numeric, 1)::float rate
                FROM wk JOIN places p ON p.content_id = wk.content_id
                WHERE {w} AND p.image_url IS NOT NULL AND wk.rate < 50
                ORDER BY wk.rate, p.content_id LIMIT 120""", params).fetchall()
            # 늘 같은 곳만 뜨지 않게 넉넉히(48곳) 뽑아 두고 화면이 매번 섞어 12곳을 보여 준다.
            # 한 시군구에 몰리지 않게 먼저 시군구마다 3곳씩 고르고, 모자라면 덜 붐비는 순으로 채운다
            per, pool, rest = {}, [], []
            for r in calm:
                k = " ".join((r["addr"] or "").split(" ")[:2])
                (pool if per.get(k, 0) < 3 else rest).append(r)
                per[k] = per.get(k, 0) + 1
            calm = (pool + rest)[:48]
        except Exception:
            calm = []
        out = {"festivals": [dict(r) for r in fest],
               "calm": [dict(r) | {"level": crowd_level(r["rate"])} for r in calm]}
        cache.put(conn, "home", key, out)
        return out | {"popular": popular_queries(conn)}


def event_extra(r):
    """축제·행사 소개정보(intro_raw)에서 화면에 쓸 것만: 장소, 주최, 관람 연령, 홈페이지."""
    raw = r.get("intro_raw") or {}
    clean = lambda v: re.sub(r"<br\s*/?>", "\n", re.sub(r"<(?!br)[^>]+>", "", str(v or ""))).strip() or None
    hp = re.search(r'https?://[^"\'<>\s]+', str(raw.get("eventhomepage") or r.get("homepage") or ""))
    return {"event_place": clean(raw.get("eventplace")), "sponsor": clean(raw.get("sponsor1")),
            "agelimit": clean(raw.get("agelimit")), "spendtime": clean(raw.get("spendtimefestival")),
            "event_homepage": hp.group(0) if hp else None}


@app.get("/api/place/{cid}", dependencies=limited)
def place(cid: int):
    """장소 한 곳의 전체 정보 (첫 화면 카드처럼 목록에 소개글이 없을 때 상세 창이 부른다)."""
    with connect() as conn:
        r = conn.execute("SELECT * FROM public_places WHERE content_id = %s", (cid,)).fetchone()
        if not r:
            raise HTTPException(404)
        r = dict(r)
        out = _row(r) | {"image": r.get("image_url")}
        for k in ("event_start", "event_end"):
            if out.get(k) is not None:
                out[k] = str(out[k])
        if r["content_type"] == 15:
            out |= event_extra(r)
        attach_crowd(conn, [out])
        return out


@app.get("/api/lodgings", dependencies=limited)
def lodgings(response: Response, id: int = Query(..., ge=1, description="숙소를 찾을 기준 장소 content_id")):
    """선택한 장소 주변 숙박 후보. 요청할 때만 카카오 로컬 API를 1회 호출한다."""
    response.headers["Cache-Control"] = "no-store"
    with connect() as conn:
        row = conn.execute("SELECT lat, lon FROM places WHERE content_id = %s", (id,)).fetchone()
        if not row:
            raise HTTPException(404, "기준 장소를 찾을 수 없습니다.")
        if row["lat"] is None or row["lon"] is None:
            return {"status": "no_location", "items": []}
        return kakao.lodgings(conn, row["lat"], row["lon"]) | {
            "center": {"lat": float(row["lat"]), "lon": float(row["lon"])}
        }


@app.get("/api/parking", dependencies=limited)
def parking(response: Response, id: int = Query(..., ge=1, description="주차장을 찾을 기준 장소 content_id")):
    """선택한 장소의 주차 설명과 근처 주차장 위치를 요청할 때만 반환한다."""
    response.headers["Cache-Control"] = "no-store"
    with connect() as conn:
        row = conn.execute("SELECT lat, lon, public_parking AS parking FROM public_places WHERE content_id = %s",
                           (id,)).fetchone()
        if not row:
            raise HTTPException(404, "기준 장소를 찾을 수 없습니다.")
        if row["lat"] is None or row["lon"] is None:
            return {"status": "no_location", "items": [], "parking_text": row["parking"]}
        return kakao.parking(conn, row["lat"], row["lon"]) | {
            "center": {"lat": float(row["lat"]), "lon": float(row["lon"])},
            "parking_text": row["parking"],
        }


@app.get("/api/trip/hotels", dependencies=limited)
def trip_hotels(response: Response, q: str = Query(..., min_length=2, max_length=80)):
    """숙소명 명시 검색. 가격·후기·예약 정보는 받지 않는다."""
    response.headers["Cache-Control"] = "no-store"
    with connect() as conn:
        return kakao.search_hotels(conn, q)


class TripHotel(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    addr: str = Field(default="", max_length=150)
    lat: float = Field(ge=33, le=39)
    lon: float = Field(ge=124, le=132)


class TripPlanRequest(BaseModel):
    hotel: TripHotel
    start_date: date
    days: int = Field(ge=1, le=3)
    arrival_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    departure_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    companions: list[Literal["solo", "partner", "friends", "kids", "pet"]] = Field(default_factory=list, max_length=5)
    styles: list[Literal["nature", "culture", "photo", "activity", "food"]] = Field(default_factory=list, max_length=5)
    pace: Literal["relaxed", "balanced", "full"] = "balanced"
    fixed_days: list[list[int] | None] | None = Field(default=None, max_length=3)
    pinned_ids: list[int] = Field(default_factory=list, max_length=15)
    excluded_ids: list[int] = Field(default_factory=list, max_length=30)


@app.post("/api/trip/plan", dependencies=limited)
def plan_trip(payload: TripPlanRequest, response: Response):
    """별도 여러 날 계획. 기존 반나절 코스와 데이터·동작을 공유하지 않는다."""
    response.headers["Cache-Control"] = "no-store"
    today = datetime.now(limits.KST).date()
    if not today <= payload.start_date <= today + timedelta(days=365):
        raise HTTPException(422, "여행 시작일은 오늘부터 1년 안에서 골라 주세요.")
    if payload.days == 1 and trip_minutes(payload.arrival_time) >= trip_minutes(payload.departure_time):
        raise HTTPException(422, "마치는 시각은 시작 시각보다 늦어야 합니다.")
    if payload.fixed_days is not None and len(payload.fixed_days) != payload.days:
        raise HTTPException(422, "저장한 날짜별 장소 수가 여행 일수와 다릅니다.")
    fixed_ids = [cid for group in payload.fixed_days or [] if group for cid in group]
    if any(group is not None and len(group) > 5 for group in payload.fixed_days or []):
        raise HTTPException(422, "하루에 저장할 장소는 최대 5곳입니다.")
    if any(cid <= 0 for cid in fixed_ids) or len(fixed_ids) != len(set(fixed_ids)):
        raise HTTPException(422, "저장한 장소 번호가 올바르지 않습니다.")
    if any(cid <= 0 for cid in payload.pinned_ids + payload.excluded_ids):
        raise HTTPException(422, "장소 번호가 올바르지 않습니다.")
    spec = payload.model_dump()
    started = time.time()
    with connect() as conn:
        out = build_trip(conn, spec)
        cache.log(conn, "trip", results=sum(len(day["stops"]) for day in out["days"]),
                  took_ms=int((time.time() - started) * 1000))
        return out


@app.get("/api/weather", dependencies=limited)
def get_weather(lat: float = Query(..., ge=33, le=39), lon: float = Query(..., ge=124, le=132)):
    """앞으로 12시간 날씨 요약 (기상청 단기예보). 활용신청 전이면 ok=False."""
    with connect() as conn:
        return weather.forecast(conn, lat, lon)


@app.get("/api/weather/week", dependencies=limited)
def get_weather_week(lat: float = Query(..., ge=33, le=39), lon: float = Query(..., ge=124, le=132)):
    """날씨 창: 지금 + 오늘부터 10일 (단기예보 + 중기예보). 중기예보 미신청이면 3~4일치만."""
    with connect() as conn:
        return weather.week(conn, round(lat, 2), round(lon, 2))


@app.get("/api/search", dependencies=limited)
def search(
    q: str = Query(..., min_length=1, max_length=100),
    limit: int = Query(8, ge=1, le=20),
    compare: str = Query("keyword", pattern="^(keyword|rerank|hybrid)$"),
    filters: bool = True,
    pool: int = 30,
    area: int | None = None,
    indoor: bool | None = None,
    pet: bool | None = None,
    baby: bool | None = None,
    types: str | None = Query(None, description="쉼표로. 예: 12,14"),
):
    ov = {"area": area, "indoor": indoor, "pet": pet, "baby": baby,
          "types": [int(t) for t in types.split(",")] if types else None}
    with connect() as conn:
        return run_search(conn, q, limit, compare, filters, pool, ov)


@app.get("/api/course", dependencies=limited)
def course(
    id: int = Query(..., description="기준 장소 content_id"),
    radius: float = Query(5.0, ge=1, le=30, description="후보 반경 km. 후보가 없으면 칸마다 2배·4배로 넓힌다"),
    llm: bool = Query(True, description="false 면 모델 없이 규칙(가장 가까운 곳 + 최단 순서)"),
):
    t0 = time.time()
    with connect() as conn:
        key = cache.make_key("course", id=id, radius=radius, llm=llm, version=3,
                             correction=verified.revision(conn))
        hit = cache.get(conn, "course", key)
        if hit:
            cache.log(conn, "course", str(id), None, results=len(hit.get("stops", [])),
                      took_ms=int((time.time() - t0) * 1000), cached=True)
            return hit | {"cached": True}
        out = build_course(conn, id, radius, llm)
        ok = "error" not in out
        if ok:                                      # 혼잡도 예측이 있는 곳은 붙여 둔다 (코스 날짜 값은 화면이 고른다)
            attach_crowd(conn, [out["start"], *out["stops"],
                                *[s for alt in out["alternatives"] for s in alt["stops"]],
                                *[c for cs in out["candidates"].values() for c in cs]])
        if ok and out.get("source") == "llm":          # 모델이 실패해 규칙으로 짠 코스는 다음에 다시 시도
            cache.put(conn, "course", key, out)
        cache.log(conn, "course", str(id), None, results=len(out.get("stops", [])),
                  took_ms=int((time.time() - t0) * 1000), ok=ok,
                  note=out.get("error") or ("규칙" if out.get("source") == "rule" else None))
        return out


@app.get("/api/course/route", dependencies=limited)
def course_route(response: Response, ids: str = Query(..., min_length=3, max_length=50)):
    """선택된 반나절 코스의 실제 자동차 도로 경로. 조회 실패 시 화면은 직선 추정치를 유지한다."""
    parts = ids.split(",")
    if not 2 <= len(parts) <= 4 or any(not part.isdecimal() for part in parts):
        raise HTTPException(422, "장소 ID는 2~4개여야 합니다")
    content_ids = [int(part) for part in parts]
    if len(set(content_ids)) != len(content_ids) or any(cid <= 0 for cid in content_ids):
        raise HTTPException(422, "중복되거나 잘못된 장소 ID입니다")
    response.headers["Cache-Control"] = "no-store"
    with connect() as conn:
        return road_route.get(conn, content_ids)


# ── 관리 화면 (/admin) ────────────────────────────────────────────────────────
def _admin(token: str | None):
    if not ADMIN_TOKEN:
        raise HTTPException(404)
    if not token or not hmac.compare_digest(token, ADMIN_TOKEN):
        raise HTTPException(401, "관리 토큰이 맞지 않습니다")


@app.get("/api/admin/stats")
def admin_stats(response: Response, days: int = Query(7, ge=1, le=60), x_admin_token: str | None = Header(None)):
    """검색 기록·캐시·모델 호출·수집 현황. 헤더 X-Admin-Token 이 .env 의 ADMIN_TOKEN 과 같아야 한다."""
    _admin(x_admin_token)
    response.headers["Cache-Control"] = "no-store"
    iv = f"{days} days"
    with connect() as conn:
        q = lambda sql, *a: [dict(r) for r in conn.execute(sql, a).fetchall()]
        daily = q("""SELECT to_char(ts AT TIME ZONE 'Asia/Seoul', 'MM-DD') d, kind,
                            count(*) n, count(*) FILTER (WHERE cached) cached,
                            count(*) FILTER (WHERE NOT ok) failed,
                            round(avg(took_ms) FILTER (WHERE NOT cached)) avg_ms,
                            percentile_disc(0.9) WITHIN GROUP (ORDER BY took_ms)
                              FILTER (WHERE NOT cached) p90_ms
                     FROM search_log WHERE ts > now() - %s::interval
                     GROUP BY 1, 2 ORDER BY 1, 2""", iv)
        top = q("""SELECT q, count(*) n, max(results) results FROM search_log
                   WHERE kind = 'find' AND ts > now() - %s::interval
                   GROUP BY q ORDER BY n DESC, q LIMIT 20""", iv)
        zero = q("""SELECT q, count(*) n, max(ts) last FROM search_log
                    WHERE kind = 'find' AND ok AND results = 0 AND ts > now() - %s::interval
                    GROUP BY q ORDER BY n DESC, last DESC LIMIT 20""", iv)
        models = q("""SELECT api, op, count(*) n, count(*) FILTER (WHERE NOT ok) failed,
                             round(avg(ms)) avg_ms
                      FROM api_calls
                      WHERE ts > date_trunc('day', now() AT TIME ZONE 'Asia/Seoul') AT TIME ZONE 'Asia/Seoul'
                      GROUP BY api, op ORDER BY api, op""")
        areas = q("""SELECT p.area_code, count(*) places,
                            count(*) FILTER (WHERE p.detail_status = 'done') detail_done,
                            count(DISTINCT c.content_id) indexed
                     FROM places p LEFT JOIN chunks c ON c.content_id = p.content_id AND c.model = %s
                     GROUP BY p.area_code ORDER BY p.area_code""", EMBED_MODEL)
        festivals = q("""SELECT count(*) FILTER (WHERE event_end >= current_date) upcoming,
                                count(*) FILTER (WHERE event_end IS NOT NULL) dated
                         FROM places WHERE content_type = 15""")[0]
        cache_rows = q("SELECT kind, count(*) n FROM api_cache GROUP BY kind ORDER BY kind")
        extras = q("""SELECT count(*) FILTER (WHERE pet_allowed) pet,
                             count(*) FILTER (WHERE access_listed) access,
                             count(*) FILTER (WHERE image_url IS NULL) no_image
                      FROM places""")[0]
        tour = conn.execute("SELECT used FROM tour_quota_today").fetchone()["used"]
        fb_sum = q("""SELECT count(*) FILTER (WHERE vote = 1) up, count(*) FILTER (WHERE vote = -1) down,
                             count(*) FILTER (WHERE content_id IS NULL AND vote = -1) search_down
                      FROM feedback WHERE ts > now() - %s::interval""", iv)[0]
        fb_recent = q("""SELECT f.ts, f.q, f.vote, f.rank, p.title
                         FROM feedback f LEFT JOIN places p ON p.content_id = f.content_id
                         ORDER BY f.ts DESC LIMIT 30""")
        # 별로가 많은 검색어 — 검색 품질을 먼저 손볼 곳
        fb_bad = q("""SELECT q, count(*) FILTER (WHERE vote = -1) down, count(*) FILTER (WHERE vote = 1) up
                      FROM feedback WHERE ts > now() - %s::interval
                      GROUP BY q HAVING count(*) FILTER (WHERE vote = -1) > 0
                      ORDER BY down DESC, up LIMIT 15""", iv)
        inquiry_new = conn.execute("SELECT count(*) n FROM inquiries WHERE status = 'new'").fetchone()["n"]
        # count(DISTINCT …) 는 22만 행을 한글 정렬해서 34초가 걸렸다 → 묶어서(GROUP BY, 해시) 센다
        crowd = q("""SELECT (SELECT count(*) FROM (SELECT content_id FROM crowd_forecast
                                                   WHERE content_id IS NOT NULL GROUP BY content_id) a) linked,
                            (SELECT count(*) FROM (SELECT name FROM crowd_forecast
                                                   WHERE name IS NOT NULL GROUP BY name) b) names,
                            (SELECT count(*) FROM crowd_lists) sgg,
                            (SELECT count(*) FROM places WHERE ldong_sgg IS NOT NULL) coded""")[0]
    for a in areas:
        a["name"] = AREA_NAME.get(a["area_code"], str(a["area_code"]))
    return {"days": days, "daily": daily, "top": top, "zero": zero,
            "models_today": models, "tour_calls_today": tour, "areas": areas,
            "festivals": festivals, "extras": extras, "cache": cache_rows, "requests": limits.usage(),
            "feedback": {"summary": fb_sum, "recent": fb_recent, "bad": fb_bad}, "crowd": crowd,
            "inquiries_new": inquiry_new}


@app.get("/api/admin/requests")
def admin_requests(response: Response, from_date: date = Query(alias="from"),
                   to_date: date = Query(alias="to"),
                   kind: Literal["all", "find", "course", "trip"] = "all",
                   before: int | None = Query(None, ge=1),
                   x_admin_token: str | None = Header(None)):
    """KST 날짜·종류로 요청 기록을 40건씩 조회한다. 방문자 식별정보는 저장하지 않는다."""
    _admin(x_admin_token)
    if from_date > to_date:
        raise HTTPException(422, "시작일은 종료일보다 늦을 수 없습니다")
    response.headers["Cache-Control"] = "no-store"
    clauses = ["l.ts >= (%s::date::timestamp AT TIME ZONE 'Asia/Seoul')",
               "l.ts < ((%s::date + 1)::timestamp AT TIME ZONE 'Asia/Seoul')"]
    params = [from_date, to_date]
    if kind != "all":
        clauses.append("l.kind = %s")
        params.append(kind)
    if before is not None:
        clauses.append("l.id < %s")
        params.append(before)
    sql = f"""SELECT l.id, l.ts, l.kind, coalesce(p.title, l.q) q, l.area, l.near,
                     l.results, l.took_ms, l.cached, l.ok, l.note
              FROM search_log l
              LEFT JOIN places p ON l.kind = 'course' AND p.content_id::text = l.q
              WHERE {' AND '.join(clauses)}
              ORDER BY l.id DESC LIMIT 41"""
    with connect() as conn:
        conn.execute("SET statement_timeout = '5s'")
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    items = rows[:40]
    return {"items": items, "next_cursor": items[-1]["id"] if len(rows) > 40 else None}


class InquiryUpdate(BaseModel):
    status: Literal["new", "reviewing", "done"]
    admin_note: str = Field("", max_length=1000)


@app.get("/api/admin/inquiries")
def admin_inquiries(response: Response, status: Literal["all", "new", "reviewing", "done"] = "all",
                    before: int | None = Query(None, ge=1), x_admin_token: str | None = Header(None)):
    """최근 30건씩 ID 커서로 읽는다. 전체 접수 내용을 한 번에 읽지 않는다."""
    _admin(x_admin_token)
    response.headers["Cache-Control"] = "no-store"
    with connect() as conn:
        conn.execute("DELETE FROM inquiries WHERE expires_at <= now()")
        open_count = conn.execute("SELECT count(*) n FROM inquiries WHERE status <> 'done'").fetchone()["n"]
        clauses, params = [], []
        if status != "all":
            clauses.append("status = %s")
            params.append(status)
        if before is not None:
            clauses.append("id < %s")
            params.append(before)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        rows = [dict(r) for r in conn.execute("""SELECT id, created_at, category, body, email, source_path,
                            search_query, status, admin_note, updated_at FROM inquiries""" + where +
                            " ORDER BY id DESC LIMIT 31", params).fetchall()]
    return {"items": rows[:30], "next_cursor": rows[29]["id"] if len(rows) > 30 else None,
            "open_count": open_count}


@app.patch("/api/admin/inquiries/{inquiry_id}")
def admin_update_inquiry(inquiry_id: int, data: InquiryUpdate, response: Response,
                         x_admin_token: str | None = Header(None)):
    _admin(x_admin_token)
    response.headers["Cache-Control"] = "no-store"
    with connect() as conn:
        row = conn.execute("""UPDATE inquiries SET status = %s, admin_note = %s, updated_at = now()
                              WHERE id = %s RETURNING id""",
                           (data.status, data.admin_note.strip(), inquiry_id)).fetchone()
    if not row:
        raise HTTPException(404, "접수 기록이 없습니다")
    return {"ok": True}


@app.delete("/api/admin/inquiries/{inquiry_id}")
def admin_delete_inquiry(inquiry_id: int, response: Response, x_admin_token: str | None = Header(None)):
    _admin(x_admin_token)
    response.headers["Cache-Control"] = "no-store"
    with connect() as conn:
        row = conn.execute("DELETE FROM inquiries WHERE id = %s RETURNING id", (inquiry_id,)).fetchone()
    if not row:
        raise HTTPException(404, "접수 기록이 없습니다")
    return {"ok": True}


class RelevanceUpdate(BaseModel):
    verdict: Literal["good", "bad", "uncertain"]
    note: str = Field("", max_length=500)


class FieldCheckUpdate(BaseModel):
    verdict: Literal["confirmed", "mismatch", "unknown"]
    source_kind: Literal["official_site", "phone", "on_site", "other"] | None = None
    evidence_url: str | None = Field(None, max_length=500)
    note: str = Field("", max_length=1000)


class CorrectionUpdate(BaseModel):
    value: StrictBool | StrictStr


@app.get("/api/admin/quality/questions")
def admin_quality_questions(response: Response, x_admin_token: str | None = Header(None)):
    _admin(x_admin_token)
    response.headers["Cache-Control"] = "no-store"
    with connect() as conn:
        return quality.questions(conn)


@app.patch("/api/admin/quality/questions/{question_id}/places/{content_id}")
def admin_quality_relevance(question_id: str, content_id: int, data: RelevanceUpdate,
                            response: Response, x_admin_token: str | None = Header(None)):
    _admin(x_admin_token)
    response.headers["Cache-Control"] = "no-store"
    with connect() as conn:
        status = quality.save_relevance(conn, question_id, content_id, data.verdict, data.note)
    if status == "refresh_required":
        raise HTTPException(409, "먼저 이 질문의 현재 후보를 새로 가져오세요")
    if status != "ok":
        raise HTTPException(404, "검수 후보가 아닙니다")
    return {"ok": True}


@app.post("/api/admin/quality/questions/{question_id}/refresh")
def admin_quality_refresh(question_id: str, response: Response, x_admin_token: str | None = Header(None)):
    _admin(x_admin_token)
    response.headers["Cache-Control"] = "no-store"
    with connect() as conn:
        status = quality.refresh_question(conn, question_id)
    if status == "missing":
        raise HTTPException(404, "검수 질문이 아닙니다")
    if status == "recent":
        raise HTTPException(429, "이 질문은 10분 안에 갱신했습니다")
    return {"ok": True}


@app.get("/api/admin/quality/labels")
def admin_quality_labels(x_admin_token: str | None = Header(None)):
    _admin(x_admin_token)
    with connect() as conn:
        rows, total = quality.labels(conn)
    content = ("# 사람 판정이 완료되고 적합한 후보가 있는 질문만 포함합니다.\n"
               f"# 전체 {total}개 중 {len(rows)}개 질문\n"
               + yaml.safe_dump(rows, allow_unicode=True, sort_keys=False))
    return Response(content=content, media_type="application/x-yaml; charset=utf-8",
                    headers={"Cache-Control": "no-store",
                             "Content-Disposition": 'attachment; filename="national-reviewed-labels.yaml"'})


@app.get("/api/admin/quality/issues")
def admin_quality_issues(response: Response, per_rule: int = Query(8, ge=1, le=15),
                         x_admin_token: str | None = Header(None)):
    _admin(x_admin_token)
    response.headers["Cache-Control"] = "no-store"
    with connect() as conn:
        return {"items": quality.issue_rows(conn, per_rule=per_rule)}


@app.get("/api/admin/quality/place/{content_id}")
def admin_quality_place(content_id: int, response: Response, x_admin_token: str | None = Header(None)):
    _admin(x_admin_token)
    response.headers["Cache-Control"] = "no-store"
    with connect() as conn:
        result = quality.place(conn, content_id)
    if result is None:
        raise HTTPException(404, "장소를 찾을 수 없습니다")
    return result


@app.patch("/api/admin/quality/place/{content_id}/{field_name}")
def admin_quality_field_check(content_id: int,
                              field_name: Literal["coords", "event_dates", "indoor", "overview", "intro",
                                                  "usetime", "restdate", "parking"],
                              data: FieldCheckUpdate, response: Response,
                              x_admin_token: str | None = Header(None)):
    _admin(x_admin_token)
    if not quality.evidence_valid(data.verdict, data.source_kind, data.evidence_url, data.note):
        raise HTTPException(422, "확인·불일치 판정에는 출처 URL 또는 확인 방법과 메모가 필요합니다")
    response.headers["Cache-Control"] = "no-store"
    with connect() as conn:
        saved = quality.save_field_check(conn, content_id, field_name, data.verdict,
                                         data.source_kind, data.evidence_url, data.note)
    if not saved:
        raise HTTPException(404, "장소를 찾을 수 없습니다")
    return {"ok": True}


@app.patch("/api/admin/quality/place/{content_id}/{field_name}/correction")
def admin_publish_correction(content_id: int,
                             field_name: Literal["indoor", "usetime", "restdate", "parking"],
                             data: CorrectionUpdate, response: Response,
                             x_admin_token: str | None = Header(None)):
    _admin(x_admin_token)
    response.headers["Cache-Control"] = "no-store"
    with connect() as conn:
        status = quality.publish_correction(conn, content_id, field_name, data.value)
    if status == "missing":
        raise HTTPException(404, "장소를 찾을 수 없습니다")
    if status != "ok":
        raise HTTPException(422, {"stale": "원천 값이 바뀌어 다시 확인해야 합니다",
                                  "evidence_required": "공식 출처가 있는 불일치 판정이 필요합니다",
                                  "same": "원천 값과 다른 교정값을 입력하세요"}.get(status, "교정값을 확인하세요"))
    return {"ok": True}


@app.delete("/api/admin/quality/place/{content_id}/{field_name}/correction")
def admin_retract_correction(content_id: int,
                             field_name: Literal["indoor", "usetime", "restdate", "parking"],
                             response: Response, x_admin_token: str | None = Header(None)):
    _admin(x_admin_token)
    response.headers["Cache-Control"] = "no-store"
    with connect() as conn:
        if not quality.retract_correction(conn, content_id, field_name):
            raise HTTPException(404, "공개 중인 교정값이 없습니다")
    return {"ok": True}


@app.get("/admin")
def admin_page():
    if not ADMIN_TOKEN:
        raise HTTPException(404)
    return FileResponse("static/admin.html")


@app.get("/contact")
def contact_page():
    return FileResponse("static/contact.html")


@app.get("/trip")
def trip_page():
    return FileResponse("static/trip.html")


@app.get("/manifest.webmanifest")
def manifest():
    """홈 화면에 추가(PWA). 확장자를 모르는 서버가 text/plain 으로 주면 일부 브라우저가 무시해서 직접 준다."""
    return FileResponse("static/manifest.webmanifest", media_type="application/manifest+json")


@app.get("/lab")
def lab():
    """검색 방식 비교 화면 (포트폴리오 설명용)."""
    return FileResponse("static/lab.html")


app.include_router(pages.router)       # 검색엔진용 고정 페이지 (/area, /festival, /theme, /place, /sitemap.xml)
app.mount("/", StaticFiles(directory="static", html=True), name="static")
