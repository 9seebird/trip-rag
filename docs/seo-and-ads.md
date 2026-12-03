# 반나절 검색 연결·광고 폭 개선

2026-12-03 로컬 구현·검증. 이 작업에서는 운영 서버를 변경하거나 AI·TourAPI·카카오 로컬 API를 호출하지 않았다. 기존 주변 숙소 기능은 유지한다.

## 검색 연결

- `static/index.html`에 지역·테마·축제로 이어지는 실제 HTML 링크 9개와 서비스 내용을 설명하는 제목·description·WebSite 구조화 데이터를 추가했다. 검색 결과에서는 지역 탐색 부분을 접어 결과 이용 흐름을 유지한다.
- `app/pages.py`의 `/area/{slug}/places/{page_number}`는 전체 여행지를 `content_id` 오름차순, 24개 단위로 나눈다. 각 페이지에 자기 주소 canonical, 제목·설명, ItemList, 이전·다음·첫·끝 페이지의 실제 href 링크가 있다. 모든 페이지를 1페이지 canonical로 합치지 않는다.
- 지역·장소 상세에서 전체 목록으로 이동한다. 기존 날짜별 추천과 전체 목록을 구분한다. 전체 목록은 사진이 없어도 소개가 있으면 포함한다.
- 디렉터리와 sitemap은 `INDEXABLE_PLACE_SQL` 조건을 공유한다. 제목/소개가 공백·HTML 태그만 있는 장소, 종료된 축제와 종료일을 모르는 축제는 제외한다. 소개 글자 수를 임의로 기준 삼지 않는다. 소개·제목이 없는 상세는 noindex다.
- sitemap에서 리디렉션 별칭 `/festival`과 개발용 `/lab`을 제외하고 실제 월별 축제 주소, 지역별 전체 목록의 1페이지를 넣었다. 다음 페이지는 href로 연결한다. 상세는 기존 45,000개 상한을 유지한다. 사실과 다른 수정 시각을 만들지 않는다.
- 공유 `page()`는 JSON-LD 안의 `<`를 이스케이프한다. HTML DB 캐시는 버전 `seo-20261203`으로 분리해 이전 1시간 캐시가 새 배치를 가리지 않게 했다. 캐시 테이블을 삭제하지 않는다. PWA 홈 캐시는 `banajeol-v4`다.

이 연결은 검색봇이 장소를 발견하는 데 도움이 되는 구조다. 색인 생성·검색 순위·AdSense 승인을 보장하지 않는다. TourAPI 소개를 가져온 사실은 그대로이며, 구조화 데이터나 소개 글자 수만으로 원본 콘텐츠가 되는 것은 아니다.

## 광고 배치·단위

AdFit의 요청 수, 렌더링 수, **실제 노출 수**는 다르다. 실제 노출률은 `노출수 / 렌더링수`로 계산하고, 보고서의 하루 예상 적립금을 클릭당 단가와 혼동하지 않는다. 단위별·PC/모바일별 같은 기간으로 비교한다. 소수 클릭으로 CPC 추세나 위치별 수익 증가를 단정하지 않는다. 계정별 수익 원본은 저장소에 넣지 않는다.

| 위치 | PC | 모바일 |
| --- | --- | --- |
| 콘텐츠 중간 | `DAN-yoxzeBvBvwaxCJUU` · 728×90 | `DAN-BMRMkweIsZEuR7IZ` · 320×100 |
| 하단 | `DAN-30fMubWb77Sswjvi` · 728×90 | `DAN-05aYFOoiSIa6Ch4w` · 320×100 |
| 넓은 화면 측면 | `DAN-iylrRnJVgnPgObT8` · 160×600 | 표시하지 않음 |

기존 승인 단위·배너 종류·슬롯 수는 유지했다. 상세와 홈이 `static/adfit.js` 하나를 사용한다.

- SDK 실행 전에 뷰포트가 아닌 **광고 칸 실제 폭**으로 단위를 고른다. 320px 미만이면 요청하지 않고, 320~727px은 모바일, 728px 이상은 PC다. 광고 크기를 CSS로 늘이거나 줄이지 않는다.
- 400px 이하에서는 좌우 16px 여백을 활용해 모바일 배너를 확보한다. 기존 360px 화면에서 313px 안에 320px 배너가 잘리던 문제를 바로잡았다.
- 모바일 문의 카드의 버튼과 제목을 남기고 부가 문구를 접어 첫 광고 위 공간을 줄였다. 중간·하단 광고는 콘텐츠로 구분되고 광고 표기를 둔다.
- 측면 광고는 기존 CSS의 화면·높이 조건을 만족하고 실제 160px 공간이 있을 때만 만든다. 본문에 겹치지 않는다.
- SDK는 `trip.trendkit.app`에서만 한 번 실행한다. localhost·미리보기에서 실제 광고 노출을 만들지 않는다. 창 크기가 바뀌어 기존 배너가 들어가지 않으면 숨기며 광고를 자동 새로고침하지 않는다.
- 다른 도메인의 단위로 대체하거나 임의의 새 광고 유형을 넣지 않는다. AdSense는 미승인 상태여서 이번에 넣지 않았다. 승인 후 매체·코드·자동 광고 설정을 확인하고, 콘텐츠를 사이에 둔 수동 슬롯이나 같은 영역의 단일 광고사 선택을 검토한다.

## 검증

```sh
cd /Users/axteam/Documents/claude/trip-rag
uv run --python 3.11 --with-requirements requirements.txt python -m unittest eval.test_seo_pages eval.test_refresh_links eval.test_lodgings -v
node --test eval/test_adfit.mjs
python3 -m py_compile app/pages.py
node --check static/adfit.js
```

기본 Python 17건·광고 JS 3건을 통과했다. 추가 `eval.test_seo_sql`은 선택적 로컬 PostgreSQL 통합 검사다. 격리된 PostgreSQL 16에서 `TRIP_SEO_TEST_DATABASE_URL`을 지정해 실행했고, 58건의 합성 자료로 빈 제목/소개·축제 경계일·지역 분리·전체 페이지 중복/누락·sitemap 조건을 확인했다. 임시 테이블만 사용하며 테스트 컨테이너는 종료했다. 이 검사를 포함한 Python 18건을 통과했다. 운영 DB를 테스트 목적으로 사용하지 않는다.

Chrome의 합성 자료 미리보기에서 다음 페이지 이동·각 페이지 canonical·모바일 가용 폭 345px·320px 단위 선택·가로 넘침 없음·SDK 요청 0개를 확인했다. 실제 운영의 전체 여행지 데이터·소재 노출·수익은 배포 후 확인 범위다.

## 사용자 업로드·서버 반영

```sh
cd /Users/axteam/Documents/claude/trip-rag
git status --short
git add app/pages.py static/index.html static/adfit.js static/sw.js eval/test_adfit.mjs eval/test_seo_pages.py eval/test_seo_sql.py docs/seo-and-ads.md skills/trendkit-trip/SKILL.md
git commit -m "Improve travel discovery and responsive ad placements"
git push origin main
```

이어서 Ubuntu 서버에서:

```sh
cd /home/koo/server/trip-rag
git pull --ff-only origin main
docker compose -f docker-compose.prod.yml up -d --build api
docker logs --tail 50 triprag-prod-api
```

기존 compose 환경변수·키·DB·볼륨을 유지한다. 이번 수정에는 DB 마이그레이션, 수집 실행, 크론 변경이 없다. 확인을 위해 전체 일일 수집을 실행하지 않는다.

배포 후 `/api/health`, `/area/seoul/places/1`과 다음 페이지, `/sitemap.xml`, 모바일 첫 화면을 확인한다. Search Console의 도메인 속성 `trendkit.app`에서 `https://trip.trendkit.app/sitemap.xml` 처리와 핵심 URL의 Google 선택 canonical을 확인한다. 모든 상세를 일일이 색인 요청하지 않는다. 광고 성과는 변경 전후 같은 기간·같은 기기·같은 단위의 요청/렌더링/실제 노출/적립금을 비교한다.

## 공식 근거

- [Google 페이지 나누기·실제 href·페이지별 canonical](https://developers.google.com/search/docs/specialty/ecommerce/pagination-and-incremental-page-loading)
- [Google SEO 기본 가이드](https://developers.google.com/search/docs/fundamentals/seo-starter-guide)
- [sitemap 작성](https://developers.google.com/search/docs/crawling-indexing/sitemaps/build-sitemap)
- [AdFit 공식 Web SDK](https://github.com/adfit/adfit-web-sdk)
- [AdFit 운영정책](https://adfit.kakao.com/web/html/use_kakao.html)
- [AdSense 타 광고 네트워크 병행](https://support.google.com/adsense/answer/9728)
- [AdSense 배치 권장사항](https://support.google.com/adsense/answer/1282097)
