"""검색 파이프라인.

    질문
     └→ 조건 뽑기 (규칙)        지역·실내·반려동물·아이·유형
         └→ 조건 필터 (SQL)      먼저 좁힌다. 반대로 하면 조건 밖의 것이 상위에 온다
             └→ 벡터 검색 top N  의미로 후보를 넓게
                 └→ 리랭커 top k 질문과 문서를 같이 읽고 다시 줄세우기

키워드 검색은 비교 화면의 대조군이다. 대조군을 일부러 약하게 만들면 비교가 의미를 잃으므로
조사·어미를 제대로 털어서 공정하게 맞춘다.
"""
import math
import os
import re
import time

from ingest.bizrouter import embed, rerank, to_pgvector
from ingest.config import EMBED_MODEL

from .extract import extract
from .vocab import content_tokens, judge, search_text, stems
from .hours import parse as parse_hours
from . import verified

# 서비스 화면에서 리랭크를 기다리는 최대 시간(초). 넘으면 벡터 순서로 보여준다.
# Gemini 생성 모델로 순위를 매기면 20~40초가 걸리기도 해서 둔 상한.
RERANK_TIMEOUT = 5.0

TYPE_NAME = {12: "관광지", 14: "문화시설", 15: "축제공연행사", 28: "레포츠", 39: "음식점"}

# 긴 것부터 떼야 한다 ("에서" 를 "에" 로 먼저 떼면 "서" 가 남는다)
JOSA = ["으로부터", "에서부터", "이랑", "에서", "으로", "에게", "한테", "부터", "까지",
        "보다", "처럼", "같이", "하고", "이나", "의", "은", "는", "이", "가", "을", "를",
        "에", "와", "과", "도", "만", "랑", "로"]

# 검색어로서 뜻이 없는 말들. 이걸 안 털면 "있는" 이 온 데이터에 다 걸린다.
STOP = {
    "있는", "없는", "하는", "가는", "오는", "되는", "좋은", "괜찮은", "만한", "갈만한",
    "데리고", "가지고", "다니는", "즐기는", "먹는", "보는", "놀만한", "지내는", "쉬는",
    "곳", "장소", "데", "추천", "때", "날", "정도", "느낌", "분위기", "여기", "거기",
    "가능한", "괜찮", "어디", "무엇", "뭐", "좀", "같은", "위한", "위해",
    # 무엇을 하러 가는지만 말하는 동사. 안 털면 '맥주 마시기' 의 '마시기' 가 "커피 마시기 좋은" 카페를 끌어온다
    "마시기", "마실", "마시는", "마시러", "먹기", "먹을", "먹으러", "즐기기", "즐길", "즐기러",
    "보기", "보면서", "보러", "가기", "가볼", "가보기", "놀기", "놀러", "쉬기", "쉬러",
    # 부탁·물음 말투 ('가맥집 추천좀', '괜찮은데 있어?')
    "추천좀", "추천해", "추천해줘", "추천해주세요", "알려줘", "알려주세요", "찾아줘", "찾아주세요",
    "있어", "있나", "있나요", "있을까", "있을까요", "어디야", "어디있어", "괜찮은데", "좋은데", "가볼만한",
    # '어디 가지', '뭐 먹지', '어디 갈까' — 고민하는 말투
    "가지", "갈까", "갈래", "가볼까", "가자", "먹지", "먹을까", "먹을래", "뭐먹지", "할까", "놀까", "어딜", "어디로", "어디가",
    # '맥주 한잔 하기' — '한잔' 이 '차 한잔' 카페를 끌어온다
    "한잔", "한번", "하기", "해보기", "먹어보기",
}


# 말하듯 쓴 부탁·물음 ('추천 해줄래', '알려줘', '골라 주세요', '있을까?') — 찾는 말이 아니다
REQUEST = re.compile(r"(추천|알려|찾아|골라|소개|부탁)?(해|해줘|해줄래|해주라|해주세요|해줄|해줄수|해봐|줘|줄래|주라|주세요|"
                     r"줄수|좀|부탁해|부탁해요|부탁드려요|드려요|있어|있나|있나요|있을까|있을까요|없나|없을까|어때|어떨까)")


def tokens(q):
    out = []
    for raw in re.split(r"[\s,·/]+", (q or "").strip()):
        t = re.sub(r"[^0-9A-Za-z가-힣]", "", raw)
        if not t:
            continue
        if t in STOP or REQUEST.fullmatch(t):
            continue
        for j in JOSA:                       # 조사 떼기 (떼고도 2글자 이상일 때만)
            if t.endswith(j) and len(t) - len(j) >= 2:
                t = t[: -len(j)]
                break
        if len(t) >= 2 and t not in STOP:
            out.append(t)
    return list(dict.fromkeys(out))          # 중복 제거, 순서 유지


def _where(f):
    """조건 → SQL.

    파생·수집값(indoor, pet_allowed)은 **'아니다'로 확인된 것만 뺀다.**
    값이 비어 있는 곳까지 빼면, 아직 수집 안 한 컬럼에 필터를 거는 순간 결과가 0건이 된다.
    (2차 평가 q01·q03·q06 — detailIntro2 를 받기 전이라 baby_ok·pet_allowed 가 전부 NULL 이었다)
    모르는 건 남겨 두고 순위는 의미 검색·리랭커에 맡긴다.

    지역·유형은 원본에 항상 있는 값이라 그대로 건다.

    '아이 동반'(baby)은 **거르지 않는다.** 재료인 baby_ok 가 '유모차 대여/동반 가능' 이라서다.
    유모차를 못 끌어도 아이랑 가는 체험 박물관은 많다. 4차 평가에서 이 조건으로 거르자
    q06(아이랑 체험할 수 있는 박물관)의 정답이 빠졌다. 그래서 조건은 뽑되 결과 카드에 유모차 정보만 보여준다.
    """
    where, params = [], {}
    if f.get("area"):
        where.append("p.area_code = %(area)s"); params["area"] = f["area"]
    if f.get("city") and f.get("area"):
        # '광명' → 주소 낱말이 '광명' 으로 시작하는 곳 (도 조건과 같이 걸어 다른 도의 같은 이름은 안 걸린다)
        where.append("(p.addr LIKE %(city0)s OR p.addr LIKE %(city1)s)")
        params.update(city0=f["city"] + "%", city1="% " + f["city"] + "%")
    if f.get("types"):
        where.append("p.content_type = ANY(%(types)s)"); params["types"] = list(f["types"])
    if f.get("indoor") is not None:
        where.append("p.public_indoor IS DISTINCT FROM %(not_indoor)s"); params["not_indoor"] = not f["indoor"]
    if f.get("side") in _SIDE_SQL and f.get("area"):
        # "제주 동쪽" — 그 지역의 동서(남북) 폭 가운데를 기준으로 반을 가른다. 지역이 있을 때만.
        # 중앙값으로 가르면 장소가 몰린 시내 쪽으로 기준이 쏠린다(제주시 용두암이 '동쪽'에 들어감).
        # 양 끝 2%는 빼고 폭을 잰다 — 추자도·마라도 같은 먼 섬에 기준이 끌려가지 않게.
        col, op = _SIDE_SQL[f["side"]]
        where.append(f"p.{col} {op} (SELECT (percentile_cont(0.02) WITHIN GROUP (ORDER BY {col})"
                     f" + percentile_cont(0.98) WITHIN GROUP (ORDER BY {col})) / 2"
                     f" FROM places WHERE area_code = %(area)s AND {col} IS NOT NULL)")
    if f.get("pet"):
        # 반려동물 동반여행 목록(KorPetTourService2)에 있는 곳만. 목록을 아직 못 받은 지역이면 후보가 말라
        # filtered_candidates 가 이 조건부터 푼다(SOFT_FILTERS)
        where.append("p.pet_allowed IS TRUE")
    if f.get("access"):
        where.append("p.access_listed IS TRUE")      # 무장애 여행 목록(KorWithService2)
    if f.get("near"):
        # 내 위치 반경. 위경도 사각형으로 먼저 좁히고(인덱스) 정확한 거리로 자른다
        lat, lon, r = f["near"]
        dlat, dlon = r / 111.0, r / (111.0 * max(0.2, math.cos(math.radians(lat))))
        where.append("p.lat BETWEEN %(nlat0)s AND %(nlat1)s AND p.lon BETWEEN %(nlon0)s AND %(nlon1)s")
        where.append(f"{_KM_SQL} <= %(nr)s")
        params.update(nlat=lat, nlon=lon, nr=r, nlat0=lat - dlat, nlat1=lat + dlat,
                      nlon0=lon - dlon, nlon1=lon + dlon)
    if f.get("when"):
        # 축제 기간이 질문의 기간과 겹치는 것만. 기간을 모르는 축제는 남긴다
        where.append("(p.content_type <> 15 OR (coalesce(p.event_start, '-infinity'::date) <= %(we)s"
                     " AND coalesce(p.event_end, 'infinity'::date) >= %(ws)s))")
        params.update(ws=f["when"][0], we=f["when"][1])
    # 이미 끝난 축제는 언제나 뺀다
    where.append("(p.content_type <> 15 OR p.event_end IS NULL OR p.event_end >= (now() AT TIME ZONE 'Asia/Seoul')::date)")
    return where, params


_SIDE_SQL = {"E": ("lon", ">"), "W": ("lon", "<"), "N": ("lat", ">"), "S": ("lat", "<")}

_KM_SQL = """6371 * 2 * asin(sqrt(
    power(sin(radians(p.lat - %(nlat)s) / 2), 2) +
    cos(radians(%(nlat)s)) * cos(radians(p.lat)) * power(sin(radians(p.lon - %(nlon)s) / 2), 2)))"""


def km_between(a_lat, a_lon, b_lat, b_lon):
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    h = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b_lon - a_lon) / 2) ** 2)
    return 2 * 6371 * math.asin(math.sqrt(h))


def _row(r):
    r = verified.row(r)
    ov = r.get("overview") or ""
    return {
        "content_id": r["content_id"],
        "title": r["title"],
        "type": TYPE_NAME.get(r["content_type"], str(r["content_type"])),
        "content_type": r["content_type"],
        "addr": r.get("addr"),
        "image": r.get("image_url"),
        "lat": r.get("lat"), "lon": r.get("lon"),
        "indoor": r.get("indoor"),
        "baby_ok": r.get("baby_ok"),          # 유모차 가능/불가 — 거르지 않고 표시만
        "pet_allowed": r.get("pet_allowed"),
        "snippet": (ov[:160] + "…") if len(ov) > 160 else ov,
        "area_code": r.get("area_code"),
        # 상세 보기용 (서비스 화면). 비교 화면은 안 쓴다.
        "overview": ov,
        "usetime": r.get("usetime"), "restdate": r.get("restdate"),
        "parking": r.get("parking"), "usefee": r.get("usefee"),
        "tel": r.get("tel") or r.get("infocenter"), "menu": r.get("menu"),
        "homepage": r.get("homepage"),
        "corrections": r.get("public_corrections") or {},
        "event_start": r.get("event_start"), "event_end": r.get("event_end"),
        "pet_info": r.get("pet_info"), "access_info": r.get("access_info"),
        "stroller_ok": r.get("stroller_ok"), "wheelchair_ok": r.get("wheelchair_ok"),
        "access_listed": r.get("access_listed"),
        # 운영시간·쉬는 요일을 계산 가능한 값으로 ('오늘 휴무' 배지, 코스 도착 시각 경고). 못 읽으면 None
        "hours": parse_hours(r.get("usetime"), r.get("restdate")),
    }


def crowd_level(rate):
    if rate is None:
        return None
    return "여유" if rate < 50 else ("보통" if rate < 80 else "붐빔")


def attach_crowd(conn, items, days=7):
    """혼잡도 예측(관광지 집중률)을 붙인다. 이어진 관광지만 — 나머지는 crowd 가 없다.
    오늘부터 days 일. 화면이 오늘/코스 날짜 값을 고른다."""
    ids = [i["content_id"] for i in items if i.get("content_type") in (12, 14, 28)]
    if not ids:
        return items
    try:
        rows = conn.execute("""
            SELECT content_id, to_char(ymd, 'YYYY-MM-DD') d, rate FROM crowd_forecast
            WHERE content_id = ANY(%s) AND ymd >= (now() AT TIME ZONE 'Asia/Seoul')::date
              AND ymd < (now() AT TIME ZONE 'Asia/Seoul')::date + %s
            ORDER BY content_id, ymd""", (ids, days)).fetchall()
    except Exception:                    # 표가 아직 없으면(마이그레이션 전) 그냥 넘어간다 (autocommit 이라 되돌릴 것 없음)
        return items
    by = {}
    for r in rows:
        by.setdefault(r["content_id"], []).append([r["d"], round(float(r["rate"]), 1) if r["rate"] is not None else None])
    for it in items:
        days_ = by.get(it["content_id"])
        if days_:
            it["crowd"] = days_
    return items


def keyword_search(conn, q, limit=8, filters=None):
    ts = tokens(q)
    if not ts:
        return []
    where, params = _where(filters or {})
    params.update(toks=ts, q=q, limit=limit)
    sql = f"""
    WITH scored AS (
      SELECT p.*,
        (SELECT count(*) FROM unnest(%(toks)s::text[]) t WHERE p.title ILIKE '%%'||t||'%%') * 3
      + (SELECT count(*) FROM unnest(%(toks)s::text[]) t
         WHERE coalesce(p.overview,'') ILIKE '%%'||t||'%%') AS hits,
        similarity(p.title, %(q)s) AS sim
      FROM public_places p
      {"WHERE " + " AND ".join(where) if where else ""}
    )
    SELECT * FROM scored WHERE hits > 0 ORDER BY hits DESC, sim DESC, title LIMIT %(limit)s
    """
    out = []
    for r in conn.execute(sql, params).fetchall():
        d = _row(r); d["hits"] = int(r["hits"]); out.append(d)
    return out


def vector_candidates(conn, q, pool=30, filters=None, model=EMBED_MODEL):
    """model 은 chunks 안의 벡터 묶음을 가리키는 '이름표'다.

    실험용 변형은 '모델명#변형' 으로 저장하므로, 질문을 임베딩할 때는 앞부분만 쓴다.
    (이름표를 그대로 API 에 보내면 model_not_found 가 난다.)
    """
    qv = embed(conn, [q], model.split("#")[0], query=True)[0]
    where, params = _where(filters or {})
    where.append("c.model = %(model)s")
    params.update(model=model, qv=to_pgvector(qv), pool=pool)
    sql = f"""
    SELECT p.*, c.text AS chunk_text, c.embedding <=> %(qv)s::vector AS distance
    FROM chunks c JOIN public_places p ON p.content_id = c.content_id
    WHERE {" AND ".join(where)} ORDER BY distance LIMIT %(pool)s
    """
    seen, out = set(), []
    for r in conn.execute(sql, params).fetchall():
        if r["content_id"] in seen:
            continue
        seen.add(r["content_id"])
        d = _row(r)
        d["distance"] = round(float(r["distance"]), 4)
        d["similarity"] = round(1 - float(r["distance"]), 4)
        d["_text"] = r["chunk_text"]
        out.append(d)
    return out


def apply_rerank(conn, q, items, top_n=8, timeout=None):
    if not items:
        return []
    res = rerank(conn, q, [i["_text"] for i in items], top_n=top_n, timeout=timeout)
    out = []
    for rank, r in enumerate(res, 1):
        idx = r.get("index")
        if idx is None or idx >= len(items):
            continue
        it = dict(items[idx])
        it["rerank_score"] = round(float(r.get("relevance_score") or r.get("score") or 0), 4)
        it["was_rank"] = idx + 1
        it["rank"] = rank
        out.append(it)
    return out


def strip_private(items):
    return [{k: v for k, v in i.items() if not k.startswith("_")} for i in items]


HINT_ONLY = ("baby",)                 # 뽑기는 하되 SQL 로 거르지 않는 조건
SOFT_FILTERS = ("access", "pet", "side", "indoor", "types", "city")   # 먼저 푸는 순서 (약한 조건부터). 시군은 맨 나중에 도로 넓힌다
MIN_CANDIDATES = 3


def filtered_candidates(conn, q, pool=30, filters=None, model=EMBED_MODEL):
    """조건 필터 + 벡터 검색. 후보가 말라붙으면 약한 조건부터 하나씩 푼다.

    화면(run)과 평가(run_eval)가 **반드시 이 함수 하나를 같이 탄다.**
    2차 평가에서는 평가가 이 단계를 건너뛰고 필터를 직접 걸어 실제보다 불리하게 쟀다.
    """
    filters = dict(filters or {})
    dropped = []
    cand = vector_candidates(conn, q, pool, filters, model)
    for soft in SOFT_FILTERS:
        if len(cand) >= MIN_CANDIDATES:
            break
        if filters.get(soft) not in (None, False):
            filters.pop(soft, None)
            dropped.append(soft)
            cand = vector_candidates(conn, q, pool, filters, model)
    return cand, filters, dropped


# ── 하이브리드 (키워드 + 의미) ──────────────────────────────────────────────────
# 두 목록의 '순위' 만 가지고 합친다 (Reciprocal Rank Fusion). 점수 단위가 달라도(일치 낱말 수 vs 코사인)
# 섞을 수 있고, 모델 호출이 없어 빠르다. 고유명사("천지연폭포")는 키워드가, 상황("비 오는 날")은 의미가 잡는다.
#   점수 = Σ 가중치 / (RRF_K + 순위)
# Gemini 리랭커가 20~40초라 꺼 둔 자리를 이게 메운다.
RRF_K = 60
KW_WEIGHT = float(os.getenv("HYBRID_KW_WEIGHT", "0.7"))   # 키워드는 흔한 낱말에 끌리기 쉬워 조금 낮게


def rrf(vec, kw, k=RRF_K, kw_weight=KW_WEIGHT):
    score, item, via = {}, {}, {}
    for weight, lst, name in ((1.0, vec, "의미"), (kw_weight, kw, "키워드")):
        for rank, it in enumerate(lst, 1):
            cid = it["content_id"]
            score[cid] = score.get(cid, 0.0) + weight / (k + rank)
            item.setdefault(cid, it)                      # 의미 쪽 항목(조각 본문 포함)을 우선
            via.setdefault(cid, []).append(name)
    order = sorted(score, key=lambda c: -score[c])
    return [dict(item[c], rrf=round(score[c], 5), via="+".join(via[c])) for c in order]


def hybrid_candidates(conn, q, pool=30, filters=None, model=EMBED_MODEL):
    """조건 필터 + (의미 검색 ⊕ 키워드 검색). 필터 완화는 의미 쪽 기준으로 한 번 정하고 키워드도 같은 조건으로."""
    cand, filters, dropped = filtered_candidates(conn, q, pool, filters, model)
    kw = keyword_search(conn, q, pool, filters)
    return rrf(cand, kw), filters, dropped


def run(conn, q, limit=8, compare="keyword", use_filters=True, pool=30, overrides=None):
    """compare='keyword' → 키워드 vs 의미 / 'rerank' → 의미 vs 의미+리랭커 / 'hybrid' → 의미 vs 하이브리드"""
    ex = extract(q)
    filters = dict(ex["filters"]) if use_filters else {}
    if overrides:
        filters.update({k: v for k, v in overrides.items() if v is not None})

    t0 = time.time()
    cand, filters, dropped = filtered_candidates(conn, q, pool, filters)
    t1 = time.time()

    out = {
        "query": q,
        "tokens": tokens(q),
        "extracted": ex["why"],
        "filters": {k: v for k, v in filters.items() if v not in (None, False) and k not in HINT_ONLY},
        "hints": [k for k in HINT_ONLY if filters.get(k)],
        "dropped_filters": dropped,
        "took_ms": {},
    }

    vec = cand[:limit]
    out["vector"] = strip_private(vec)
    out["took_ms"]["vector"] = int((t1 - t0) * 1000)

    if compare == "hybrid":
        t2 = time.time()
        kw = keyword_search(conn, q, pool, filters if use_filters else None)
        out["hybrid"] = strip_private(rrf(cand, kw)[:limit])
        out["took_ms"]["hybrid"] = int((time.time() - t2) * 1000) + out["took_ms"]["vector"]
        out["left_key"], out["right_key"] = "vector", "hybrid"
    elif compare == "rerank":
        t2 = time.time()
        out["reranked"] = strip_private(apply_rerank(conn, q, cand, limit))
        out["took_ms"]["rerank"] = int((time.time() - t2) * 1000)
        out["left_key"], out["right_key"] = "vector", "reranked"
    else:
        t2 = time.time()
        kws = keyword_search(conn, q, limit, filters if use_filters else None)
        out["keyword"] = kws
        out["took_ms"]["keyword"] = int((time.time() - t2) * 1000)
        out["left_key"], out["right_key"] = "keyword", "vector"

    left = {r["content_id"] for r in out[out["left_key"]]}
    right = {r["content_id"] for r in out[out["right_key"]]}
    out["only_in_right"] = sorted(right - left)
    out["overlap"] = len(left & right)
    return out


def has_any(conn, words):
    """그 말들 중 하나라도 전국 어느 장소의 이름·소개글에 나오나 (vocab.judge 가 쓴다)."""
    pats = ["%" + w + "%" for w in words]
    r = conn.execute("""SELECT EXISTS (SELECT 1 FROM places
                          WHERE title ILIKE ANY(%(p)s) OR coalesce(overview,'') ILIKE ANY(%(p)s)) AS ok""",
                     {"p": pats}).fetchone()
    return bool(r["ok"])


# 질문 속 '드문 낱말' (전체 장소의 2% 미만에만 나오는 말: 맥주·억새·야경 …)
# 의미 검색은 '마시기 좋은 곳' 같은 분위기에 끌려 이런 낱말을 놓칠 때가 있다 ('맥주 마시기 좋은 곳' → 카페만).
# 그럴 때만, 그 낱말이 들어간 곳을 결과의 절반까지 2·4·6… 번째 자리에 끼워 넣는다.
RARE_DF = 0.02
CAFE_Q = re.compile(r"카페|커피|디저트|브런치|베이커리|빵집")
CAFE_T = re.compile(r"카페|커피|디저트|브런치|베이커리|빵|cafe|coffee", re.I)
_N = {"t": 0, "n": 0}


def doc_count(conn, words):
    """그 말들 중 하나라도 이름·소개글에 나오는 장소 수."""
    pats = ["%" + w + "%" for w in words]
    return conn.execute("""SELECT count(*) AS n FROM places
                           WHERE title ILIKE ANY(%(p)s) OR coalesce(overview,'') ILIKE ANY(%(p)s)""",
                        {"p": pats}).fetchone()["n"]


def total_places(conn):
    if time.time() - _N["t"] > 3600:
        _N.update(t=time.time(), n=conn.execute("SELECT count(*) AS n FROM places").fetchone()["n"])
    return _N["n"]


def promote_rare(conn, items, rare, filters, limit):
    if not rare or not items:
        return items
    kw = keyword_search(conn, " ".join(rare), limit, filters)
    if not kw:
        return items
    has = {it["content_id"] for it in kw}
    top = items[:limit]
    need = limit // 2 - sum(1 for it in top if it["content_id"] in has)
    if need <= 0:
        return items
    shown = {it["content_id"] for it in top}
    extra = [dict(it, via="키워드(드문 낱말)", _text=f"{it['title']} {it.get('snippet') or ''}")
             for it in kw if it["content_id"] not in shown][:need]
    out, pos = list(top), 1
    for it in extra:
        out.insert(min(pos, len(out)), it)
        pos += 2
    out = out[:limit]
    keep = {it["content_id"] for it in out}
    return out + [it for it in items if it["content_id"] not in keep]


def find(conn, q, limit=12, pool=30, overrides=None, use_rerank=True, near=None, hybrid=True, off=()):
    """서비스 화면용: 조건 필터 + 벡터 + 리랭커 한 줄. 비교용 대조군(키워드)은 돌리지 않는다.

    near = (위도, 경도, 반경km) 이면 그 반경 안에서만. 이때 지역 조건(질문 속 '부산' 등)은 쓰지 않는다.
    off  = 질문에서 뽑았지만 사용자가 화면의 조건 칩에서 끈 것 ('area', 'indoor' …).
    overrides = 사용자가 칩으로 직접 켠 조건 (질문에서 뽑은 것보다 우선).
    """
    ex = extract(q)
    off = set(off or ())
    ex["why"] = [w for w in ex["why"] if w["field"] not in off]
    filters = {k: v for k, v in ex["filters"].items() if k not in off}
    if overrides:
        filters.update({k: v for k, v in overrides.items() if v is not None})
    if near:
        filters["near"] = near
        filters.pop("area", None)
        filters.pop("city", None)
    t0 = time.time()
    # 줄임말은 넓혀서 찾고('가맥집' → 맥주·호프…), 데이터 어디에도 없는 말은 알아챈다 (app/vocab.py)
    ct = content_tokens(tokens(q), ex["why"])
    vc = judge(ct, lambda ws: has_any(conn, ws))
    qs = search_text(q, vc["expanded"])
    if hybrid:
        cand, filters, dropped = hybrid_candidates(conn, qs, pool, filters)
    else:
        cand, filters, dropped = filtered_candidates(conn, qs, pool, filters)
    n = total_places(conn)
    rare = [t for t in ct if t not in vc["unknown"] and 0 < doc_count(conn, stems(t)) < RARE_DF * n]
    cand = promote_rare(conn, cand, rare, filters, limit)
    # '카페' 를 물으면 음식점(39) 안에서 카페를 앞으로 (관광공사는 카페도 음식점으로 분류한다)
    # 카페끼리는 질문의 낱말('강릉 바다 커피' 의 바다)이 들어간 곳을 앞으로 — 시내 체인점보다 바닷가 카페
    if CAFE_Q.search(q):
        def cafe_key(it):
            text = f"{it.get('title') or ''} {it.get('_text') or it.get('snippet') or ''}"
            hits = sum(any(w in text for w in stems(t)) for t in ct if not CAFE_Q.search(t))
            return (not CAFE_T.search(f"{it.get('title') or ''} {text[:80]}"), -hits)
        cand = sorted(cand, key=cafe_key)
    # 반려동물·무장애 조건은 맞는 곳이 적으면 풀린다(SOFT_FILTERS). 풀렸더라도 맞는 곳은 앞으로 올린다
    boost = [f for f, col in (("pet", "pet_allowed"), ("access", "access_listed")) if f in dropped]
    if boost:
        col = {"pet": "pet_allowed", "access": "access_listed"}
        cand = sorted(cand, key=lambda it: -sum(1 for f in boost if it.get(col[f]) is True))
    items = cand[:limit]
    if use_rerank and cand:
        try:
            items = apply_rerank(conn, q, cand, limit, timeout=RERANK_TIMEOUT)
        except Exception:                 # 리랭커가 죽어도 벡터 순서로는 보여준다
            items = cand[:limit]
    # 카페를 물었는데 이 지역 데이터에 카페가 적으면(광명 3곳) 카카오에서 더 찾게 표시한다 (main.find)
    thin = None
    if CAFE_Q.search(q) and sum(1 for it in items if CAFE_T.search(
            f"{it.get('title') or ''} {(it.get('_text') or it.get('snippet') or '')[:80]}")) < 4:
        thin = "카페"
    items = attach_crowd(conn, strip_private(items))
    if near:
        for it in items:
            if it.get("lat") is not None:
                it["dist_km"] = round(km_between(near[0], near[1], it["lat"], it["lon"]), 1)
    return {
        "query": q,
        "extracted": [w for w in ex["why"] if not (near and w["field"] == "area")],
        "filters": {k: v for k, v in filters.items()
                    if v not in (None, False) and k not in HINT_ONLY and k != "near"},
        "near": bool(near),
        "hints": [k for k in HINT_ONLY if filters.get(k)],
        "dropped_filters": dropped,
        "off": sorted(off),
        "items": items,
        "expanded": vc["expanded"],      # {낱말: [넓힌 말]}
        "unknown": vc["unknown"],        # 데이터에 없는 낱말
        "weak": vc["weak"],              # 찾는 말이 전부 없는 말 → 화면이 결과를 접는다
        "absent": vc["absent"],
        "thin": thin,                    # 데이터에 적은 종류 ('카페') → 카카오에서 보충
        "thin_lookup": " ".join([w["matched"] for w in ex["why"] if w["field"] == "area" and not near] + [thin]) if thin else None,          # 그 말 그대로는 데이터에 없는 낱말 (넓혀 찾았어도) → 화면이 카카오 결과를 위로
        # 바깥 검색(카카오)에 넘길 짧은 말: 질문 속 지역 + 찾는 낱말 ('전주 가맥집 분위기 좋은 곳' → '전주 가맥집')
        # 데이터에 없던 말·넓혀 찾은 말만 보낸다 (질문의 다른 말까지 붙이면 카카오가 0건을 돌려준다: '전주 가맥집 가지')
        "lookup": " ".join([w["matched"] for w in ex["why"] if w["field"] == "area" and not near]
                           + (list(dict.fromkeys(vc["absent"] + vc["unknown"] + list(vc["expanded"]))) or ct)),
        "took_ms": int((time.time() - t0) * 1000),
    }
