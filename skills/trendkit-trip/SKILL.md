---
name: trendkit-trip
description: 반나절 여행 trip-rag의 검색·코스 생성과 Gemini/OpenAI 백업을 개발하고 검증한다. Trip11 업무 앱에는 적용하지 않는다.
---

# 반나절 여행

- 원본 저장소 `9seebird/trip-rag`, 운영 경로 `/home/koo/server/trip-rag`, 컨테이너 `triprag-prod-api`.
- 2026-12-01 읽기 확인 시 Gemini 3.5 Flash-Lite 생성 + gemini-embedding-001/1024차원이다.
  배포 환경은 코드 기본값과 다를 수 있으므로 키 값 없이 모델/호스트만 확인한다.
- 조건 추출/거리/코스 검증은 코드가 처리한다. 임베딩 제공처·차원은 생성 모델과 별개이다.
- 백업 변경은 `docs/ai-fallback.md`와 `ingest/openai_fallback.py`를 읽는다.
  portal과 같은 호스트 폴더를 사용하는 공유 예약 DB, UTC 일 경계, 429만 전환하는 조건을 유지한다.
  OpenAI 무료 전용 옵션이나 $0 청구 보장이 있다고 설명하지 않는다. 기본 비활성 플래그를
  실제 계정/프로젝트 정산 확인 없이 켜지 않는다. 키는 별도 `OPENAI_FALLBACK_API_KEY`이다.
  또는 공용 `/ai-fallback/openai-api-key` 파일에서 읽는다. 호스트 파일과 입력 명령은 portal 배포 문서를 참고한다.
- 공유 모듈과 예산 테스트는 portal-portfolio의 대응 파일과 함께 수정한다.
- 실제 API 호출 없이 `uv run --python 3.11 --with-requirements requirements.txt python -m unittest eval.test_chat_quota eval.test_openai_fallback -v`로 오류 전환/동시 예약을 검증한다.
- 서버 조회는 한정된 컨테이너 설정 또는 `docker logs --tail 50` 수준으로 한다.
  서버에 남아 있는 `.env.old`, `mybackupdump.sql`, `eval/results.md`를 버리지 않는다.
  Dockerfile의 `COPY . .` 때문에 환경변수 사본과 DB 덤프는 빌드 컨텍스트에서 제외한다.
  배포/키 저장은 사용자 지시 범위에 따른다. main 기반으로 수정하고 필요 없는 브랜치를 만들지 않는다.

- 2026-12-01 공용 키로 텍스트·사용자 정의 함수 호출·tool 결과 응답 3건/333토큰을 실제 검증했다.
  `portfolio` Analytics의 데이터 공유 인센티브 등급이 5건/83 → 8건/416토큰으로 증가해 API usage와 일치했다.
  검증 범위와 운영 활성화 값은 `docs/ai-fallback.md`에 있다. trip은 도구를 보내지 않아 tools 검증 플래그는 0이다.
  이 키/모델/형식의 증거이지 모든 도구의 무료 보장이 아니다. 새 키·프로젝트·모델로 바꾸면 재확인한다.

## 문의·개선 제안 (2026-12-03)

- `docs/inquiries.md`를 먼저 읽는다. 기존 `feedback`은 검색 결과 좋아요/별로 전용이고, 글로 받는 문의는 `sql/007_inquiries.sql`의 `inquiries` 테이블에 분리한다.
- 이용자 진입점은 `static/index.html`과 `app/pages.py`, 폼은 `static/contact.html`, API는 `app/main.py`, 어드민 화면은 `static/admin.html`이다. `/contact`에서 익명 또는 선택 이메일로 접수하며 검색어는 이용자가 제외할 수 있다.
- `POST /api/inquiries`는 이메일 동의·입력 검증 후 `app/limits.py`의 별도 IP당 1시간 3건 제한을 적용한다. 통계 첫 화면에 새 문의 건수를 표시하고 `/api/admin/inquiries`는 `ADMIN_TOKEN` 인증 후 30건 커서 조회, 상태·내부 메모 수정, 개별 삭제를 제공한다. 이메일 답변은 자동 전송하지 않는다.
- 접수 내용·이메일은 운영 DB에서 180일 경과 후 삭제한다. API 시작·접수·관리 조회와 `scripts/daily_collect.sh`의 `ingest.prune_inquiries`가 정리한다. DB 백업은 로컬 14일·NAS 최대 60일 보관되므로 공개 안내에 백업 잔존 기간을 반영했다.
- 배포 시 API 이미지 재빌드가 필요하고 시작 마이그레이션 `007_inquiries.sql` 적용 여부를 `docker logs --tail 50 triprag-prod-api`로 확인한다. 문의 정리만 검증할 때 전체 수집 스크립트를 돌리지 않는다. TourAPI 한도가 소비된다.
- `static/sw.js`는 `/`만 오프라인 홈 캐시로 갱신한다. `/contact`·지역·장소 페이지를 홈 캐시에 쓰지 않는다.

## 공개 UI · 날씨 가로 이동 (2026-12-03)

- `docs/ui-refresh.md`를 읽고 화면별 진입점과 색상 기준을 확인한다. 첫 화면의 작은 문의 칩 대신 `static/index.html`의 `voice-card`, 상단 `feedback-nav`, 광고 아래 `footer-voice`를 쓴다. 검색 결과에서도 상단 버튼과 결과 아래 자세한 의견 링크를 유지한다.
- `app/pages.py`의 지역·축제·테마·장소 페이지는 상단 의견 버튼과 하단 `feedback-band`를 쓴다. `static/contact.html`, `static/admin.html`, `static/lab.html`도 같은 하늘색·청록색 팔레트로 맞췄다.
- 날씨의 `.wxd-hours`는 스크롤바를 숨기고 내용이 넘칠 때만 힌트·좌우 버튼·끝 페이드를 표시한다. `syncWxHours()`가 렌더링·스크롤·창 크기 변경 후 상태를 갱신한다. 날씨 API 응답 구조는 그대로다.
- 모바일 결과 화면은 상단 공간이 좁아져 `처음으로`·날씨·저장의 글자만 숨긴다. 저장 건수는 아이콘 위에 겹쳐 표시해 너비를 늘리지 않는다. 아이콘의 접근성 이름과 글자가 있는 의견 버튼은 유지한다. 320px·390px에서 오른쪽 잘림을 확인한다.
- PWA 배경·테마색을 바꿔 `static/manifest.webmanifest`와 `static/sw.js`의 `banajeol-v3`를 함께 갱신했다. 광고 단위·위치는 건드리지 않는다.

## 외부 후기 · 정보 갱신 (2026-12-03)

- `docs/reviews-and-refresh.md`를 읽는다. 검색 카드·상세 창은 장소명+주소로 네이버 후기 검색과 Google 지도 검색을 연다. `/place/{id}` 서버 렌더링 페이지는 `app/pages.py`의 `review_urls()`를 쓴다. 외부 후기·평점을 서비스 DB로 가져오지 않는다.
- 상세 창의 장소 정보 오류 링크는 문의 출처를 `/place/{id}`로 넘긴다. 기존 `feedback`의 검색 적합도 투표와 구분한다.
- 방문자 요청은 저장된 DB를 읽는다. `ingest.daily`는 축제 `searchFestival2`를 먼저 받고, 신규 지역 목록을 우선 완료한 뒤 `area_lists.done_at`이 오래된 지역 3곳을 KST 하루마다 순환 재수집한다. 지역 목록에서 없어진 장소의 자동 삭제는 아직 없다. 홈·페이지 DB 캐시는 1시간, 렌더링 HTML 브라우저 캐시는 최대 10분이다.
- 축제 요청·페이지 실패는 비정상 종료해 일일 작업에 전파한다. `HC_PING_URL`이 설정된 운영 서버라면 Healthchecks에도 실패 신호를 보낸다. 지역 목록의 중간 페이지·항목 저장 실패도 완료로 표시하지 않고 일일 작업에 전파한다. 한도 도달(종료코드 2)은 다음 날 이어서 받는다. 원본 `modifiedtime` 또는 축제 기간 변경 시 상세·소개정보를 다시 받고, `build_index.PICK`는 상세 수집 시각보다 오래된 임베딩을 갱신한다.
- 사용자 확인 운영계정 허용량은 일일 10만 회, `scripts/daily_collect.sh`가 cron 수집기에 주입하는 내부 상한은 기본 5,000회다. `.env`의 `TOUR_DAILY_LIMIT`는 cron 외 수동 실행 기본값이다. 실제 운영 cron·허용량·실행 성공은 서버에서 확인한다. `crontab -l | grep 'trip-rag 매일 수집'`과 해당 날짜 로그의 `tail -n 40`만 사용한다. 전체 수집 스크립트를 확인 목적으로 실행하지 않는다.

## 주변 숙소 외부 검색 (2026-12-03)

- `docs/nearby-lodgings.md`를 읽는다. 검색 장소 상세·코스에서 선택한 장소(기본은 마지막 장소)·`/place/{id}`에서 주변 숙소로 이동한다. `GET /api/lodgings?id={id}`는 DB에 저장된 좌표만 사용하고 기존 공개 요청 제한을 따른다.
- `app/kakao.py`는 기존 `KAKAO_REST_KEY`로 카카오 로컬 카테고리 `AD5`를 반경 10km·거리순·최대 6건 조회한다. `KAKAO_DAILY_LIMIT`를 기존 키워드 조회와 공유하며 호출을 `api_calls`에 기록한다. 응답은 숙소명·주소·직선거리·카카오맵 장소 URL만 내보낸다. 숙소 목록은 DB에 저장하지 않는다.
- `static/index.html`은 NOL·여기어때·네이버의 숙소명 **검색** 링크를 만든다. 각 사이트에 해당 숙소가 있는지와 실제 요금은 이용자가 날짜·인원을 고른 뒤 확인한다. 가격·평점·후기를 수집하거나 최저가를 주장하지 않는다. NOL·여기어때 검색 경로는 2026-12-03 화면에서 확인했으며 변경되면 다시 검증한다.
- 숙소 조회 응답은 기준 장소 `center`와 카카오 숙소 `lat`/`lon`을 함께 준다. 기존 카카오 지도 JS SDK로 상세 창과 코스 끝의 숙소 목록 위에 기준 장소·번호 숙소를 표시한다. 8m 안의 숙소 좌표는 핀이 겹치지 않게 `2·3`처럼 묶어 보이고 목록 번호와 연결한다. 핀은 위치 표시용이며 숙소별 카카오맵 링크는 같은 번호의 목록 카드에 둔다. 상세 창의 지도 컨테이너는 `overflow:clip!important`로 숨겨진 스크롤을 막는다(카카오 SDK가 인라인 `overflow:hidden`을 지정하며, 이 값은 오버레이 클릭 시 `scrollTop`이 바뀌어 핀이 어긋났다). 모바일 스크롤을 위해 지도 휠/터치 확대·드래그만 기본 잠근다. `KAKAO_JS_KEY`가 없거나 SDK 로드가 실패하면 목록과 외부 링크만 남긴다. 지도는 숙소 버튼을 누른 뒤에만 생성한다.
- 운영 `.env`에 `KAKAO_REST_KEY`가 없으면 조회는 비활성 상태를 반환한다. DB 마이그레이션·크론 변경 없이 API 이미지만 재빌드하면 된다. `eval.test_lodgings`와 `eval.test_refresh_links`, 인라인 JS 문법을 검증한다.
- 코스 숙소 패널은 `static/index.html`의 `courseLodgingStops`/`courseLodgingAnchor`에서 현재 코스 장소를 검색 기준으로 선택한다. 기본은 마지막 장소이며 장소를 교체해 기준이 사라지면 다시 마지막 장소를 쓴다. 장소별 숙소 응답은 열린 탭의 `lodgingState`에서 재사용하고 새 장소는 버튼을 눌러 조회한다. 추천은 선택 장소 반경 10km의 **직선거리순**이지 코스 전체의 숙박 최적화가 아니다.
- 숙소 지도는 코스 화면에서 주황색 코스 순서·직선 안내선과 청록색 숙소 번호를 함께 표시한다. `lodgingMaps` WeakMap에 지도와 전체 범위를 보관하고 `＋`·`－`·`전체` 버튼으로 제어한다. 데스크톱은 기본 드래그·휠 확대, 터치 기기는 기본 잠금 후 지도 누르기/`조작`으로 활성화한다. `고정`으로 다시 잠근다. 960px 이하에서 숙소 패널이 화면에 들어오면 상단 고정 코스 지도를 접어 두 지도를 동시에 보이지 않게 한다. 숙소 기준 드롭다운은 `<details>`와 버튼으로 맞춤 렌더링한다. 상세 창의 `overflow:clip!important`를 유지한다. 카카오 지도 SDK가 없으면 기존 숙소 목록과 링크를 보여 준다.
- 현재 반나절 코스 API는 날짜별 방문 순서·체크인/체크아웃·실제 도로 이동시간을 계산하지 않는다. 숙소 기준 여러 날 계획은 아래의 별도 `/trip` 기능을 따른다.

## 숙소 기준 1~3일 여행 (2026-12-03)

- `docs/multiday-trip.md`를 먼저 읽는다. 기존 반나절 코스와 분리된 `/trip`(`static/trip.html`)에서 카카오 숙박(`AD5`) 키워드 검색 후 이용자가 숙소·여행 날짜·일수·첫날/마지막 날 시각·동행·취향·속도를 선택한다. `app/kakao.py::search_hotels`, `GET /api/trip/hotels`, `POST /api/trip/plan`, `app/trip_plan.py`가 핵심이다.
- 계획기는 운영 DB `places`에서 숙소 반경 30km의 관광지·문화시설·기간 내 축제·레포츠·식당 후보를 읽고, 휴무·영업시간·숙소 복귀·중복 방문을 고려해 하루 최대 3/4/5곳을 정한다. 속도별 체류시간을 달리 두고 구내·사내 식당은 제외하며 일반 도서관은 관광 후보로 우선하지 않는다. 일정 종료 후 남는 시간은 자유 시간으로 표시한다. AI·TourAPI·길찾기 API를 호출하지 않는다. 이동 시간은 직선거리 보정 추정치이며 도로 경로를 뜻하지 않는다. 정보가 불명확한 동반 가능 여부와 운영시간은 카드에서 확인을 요청한다.
- Day별 카카오 지도는 한 개이고 장소 고정·한 장소 교체·하루 재생성·기기 localStorage 저장/삭제·URL 공유를 제공한다. 예약정보·가격·평점·후기를 수집하지 않고 서버에 개인 일정을 저장하지 않는다. `/api/trip/plan`은 기존 공개 요청 제한을 따르고 `search_log`에는 건수·결과 수·걸린 시간만 기록한다. GA4는 실제 호스트에서 완료·저장·공유 건수와 여행 일수만 받는다(숙소·좌표·날짜 전송 금지). 어드민에는 `trip` 호출 수를 별도로 표시한다.
- 메인 홈에서 `/trip` 진입과 한국관광공사 운영시간·휴무 변동 안내를 눈에 띄게 둔다. `/trip`은 지역 페이지 탐색 링크와 sitemap에 포함한다. 검증은 `eval.test_trip_plan`·기존 `eval.test_lodgings`·`eval.test_seo_pages`와 인라인 JS 문법, 격리된 PostgreSQL 후보 SQL 및 390px 모바일 동선을 확인한다. 운영 API 빌드만 필요하며 DB 마이그레이션·수집 cron 변경은 없다.
- 여러 날 화면의 광고는 일정 결과를 처음 생성한 뒤 결과 아래에서 기존 승인 하단 단위만 `static/adfit.js`로 한 번 호출한다. 입력·장소 수정 버튼 곁에 두거나 일정 재생성 때 새 광고를 요청하지 않는다. localhost 미리보기는 실제 광고를 호출하지 않는다.
- `334fc85`는 2026-12-03 운영 서버에 반영·재빌드했고, `/api/health` 성공·실제 카카오 숙소 6건·공개 화면 표시를 확인했다. 확인 당시 백업 크론과 NAS 복사는 정상이나 `HC_PING_URL`·`HC_BACKUP_URL`은 비어 있었다. 상세 증거는 `docs/nearby-lodgings.md`에 있다. 이 상태는 날짜가 지난 뒤 재확인한다.

## 전국 데이터 품질 점검 (2026-12-03)

- `docs/quality-audit-20261203.md`에 운영 15,395건의 유형·지역별 집계, 소개정보 실패 표본, 검색 6지역 점검을 기록했다. 이 수치는 해당 날짜 스냅샷이므로 다시 측정한다.
- `eval/quality_audit.py`는 DB를 읽기 전용으로 열어 유형·지역·색인·최근 `detailIntro2` 호출을 집계하고 유형당 최대 3개, 총 최대 20개 실패 사례만 보여 준다. 쿼리 10초 제한을 지키며 TourAPI·LLM을 호출하지 않는다. 로그 원문 전체나 `ingest.intro_check`의 무제한 실패 목록을 운영에서 출력하지 않는다.
- 운영 배포 전 스냅샷의 소개정보 실패 1,271건 중 레포츠 1,221건이다. 전체 소개정보 API 호출 15,434건 중 오류는 2건, 실패 표본 2건은 정상 응답 `totalCount=0`이었다. 새 `sql/008_intro_outcome.sql`과 `ingest/fetch_intro.py`는 이후의 빈 성공을 `unavailable/empty_items`, 실제 오류를 `failed/api_error:*`로 기록한다. 기존 1,271건은 과거 미분류로 남기고 `ingest/daily.py`가 신규 수집 뒤 남은 한도에서 하루 최대 20건씩 재확인한다. `--retry-failed`는 원인 기록된 오류, `--retry-legacy`는 과거 미분류다. 수정 시 `modifiedtime`·축제 기간 변경의 상태 초기화도 확인한다.
- 예전 `eval/results.md`의 879건/Qwen 결과는 현재 전국 검색 점수가 아니다. `eval/labels.yaml` 20건 모두 미검수여서 `eval/run_eval.py`는 기본 실행 시 점수를 내지 않는다. `--include-unreviewed`는 별도 초안 결과만 만든다. `eval/national_questions.yaml`의 17지역 질문은 정답이 아닌 검수 초안이며, `eval/build_pool.py --questions ... --labels ... --only ...`로 기존 제주 정답과 분리해 후보를 생성한다. 사람 검수 완료 후에만 점수를 비교한다.
- `eval/national_smoke.py`는 공개 검색 17지역 상위 5건을 6초 간격으로 조회해 지역 일치·빈 결과·완화 조건과 사람 검수 표를 만든다. 적합도 점수가 아니며 GPT/로컬 LLM 교체 근거로 쓰지 않는다. `docs/parking-and-quality-20261203.md`에 배포와 평가 한계를 기록했다.
- 2026-12-03 공개 검색 17질문은 지역 일치 85/85·빈 결과 0이었지만 인천 걷기 질문에 카페가 섞였다. `app/extract.py`는 명시적 식당·카페 규칙 뒤에 산책 목적 질문용 `[12,28]` 유형을 뒀다. `eval/test_extract.py`에서 카페 명시가 우선하는지 확인한다. 이 변경 뒤의 적합성 점수는 아직 없다.

## 관리자 품질 검수 (2026-12-03)

- `docs/quality-review.md`를 먼저 읽는다. `sql/009_quality_review.sql`은 질문별 후보 스냅샷·관리자 검색 판정·장소 필드 확인을 분리한다. 자동 규칙은 의심 사례만 올리고 `places` 원천 값을 수정하지 않는다. 확인 시각은 관광공사 수집 시각과 분리하며 값 해시가 바뀌면 재검수다.
- `/admin`의 **품질 검수**에서 17지역 질문을 하나씩 새로 가져온다. `app/quality.py::refresh_question`은 현재 하이브리드·키워드·의미 검색 각 상위 5건을 합쳐 질문당 최대 15후보를 만들고 10분 재호출을 막는다. 과거 85건 보고서는 캐시된 변경 전 참고 자료이며 첫 판정 전에 현재 후보 갱신이 필수다. `app/main.py`의 `find` 캐시 버전 3은 산책 유형 규칙 결과를 이전 캐시와 분리한다.
- 후보를 `good/bad/uncertain`으로 사람이 판정하며 질문·후보 내용 해시가 바뀌면 예전 판정은 재검수한다. 모든 후보가 good/bad이고 good이 하나 이상인 질문만 `GET /api/admin/quality/labels` 또는 `eval/export_quality_labels.py`에서 `reviewed: true` YAML로 내보낸다. `run_eval.py`의 S@5·MRR은 후보 풀 편향이 있어 절대 성능이 아니다. 모델을 정답 판정자로 쓰거나 불확실한 판정을 참값으로 바꾸지 않는다.
- 장소 점검은 좌표 범위·축제 기간 역전·제목/실내 상충·정보 누락과 운영시간/휴무/주차 값의 표본을 규칙당 최대 8건씩, 5초 쿼리 제한으로 읽는다. 관리자만 `quality_field_checks`에 공식 URL 또는 전화·현장 확인 근거를 남긴다. `unknown`·`mismatch`는 해결 전까지 후보에서 유지한다. 실제 불일치의 공개 교정은 별도 정책을 정한 후 진행한다. `eval.test_quality_review`·`eval.test_quality_admin`과 격리 PostgreSQL SQL, 관리자 320/390px를 검증한다. 배포는 사용자가 API 이미지를 재빌드해 009 마이그레이션을 적용한다.
- 운영자는 처음에 질문 하나의 여행 적합성을 보거나, 공식 안내/전화/현장 근거가 있는 장소 필드 하나만 확인하면 된다. 모르면 `uncertain`/`unknown`으로 둔다. YAML 내보내기·모델 비교·수정안은 개발·분석 작업이며 관리자 화면의 기술 버튼은 숨겼다. `confirmed`/`mismatch`는 `official_site`·`phone`·`on_site`만 허용하고 블로그·검색 결과만으로 확정하지 않는다. 공개 `/api/admin/quality/questions`는 토큰 없이 401, `/api/health`는 정상 응답을 2026-12-03에 확인했지만 실제 검수 데이터는 확인하지 않았다.

## 주변 주차 정보 (2026-12-03)

- `GET /api/parking?id=...`는 DB에 저장된 기준 장소 좌표·TourAPI 주차 설명을 읽고, 버튼을 눌렀을 때만 `app/kakao.py::parking`의 카카오 `PK6` 반경 1.5km·최대 3건을 호출한다. 기존 `KAKAO_REST_KEY`/일일 한도를 숙소·키워드와 공유하며 새 주차 API 키나 환경변수는 없다. 정부 주차 API는 키가 서버에 없고 실제 응답 스키마가 미확인이라 미연동이다.
- `static/index.html`·`static/trip.html`의 접힌 패널은 장소명·직선거리·카카오맵 링크, 기존 코스 지도 P1~P3 핀만 표시한다. 요금·운영시간·빈자리·도로 이동시간을 추정하지 않는다. 코스 경유지로 자동 넣지 않는다. `app/pages.py`의 장소 페이지는 `/?parking={id}`로 연다. 여러 날 카드의 주차 패널은 사진 옆 열이 아닌 카드 전체 너비로 두고 320px·390px 가로 넘침을 확인한다.
- `app/course.py`와 `app/trip_plan.py`는 공통 식당 제외 정규식을 사용한다. SQL 별칭·후보 필터를 격리 PostgreSQL에서 검증한다. 배포는 API 재빌드와 시작 마이그레이션 `008_intro_outcome.sql`이 필요하다. API 시작 마이그레이션은 실패를 숨기지 않는다. `eval.test_intro_outcomes`·`eval.test_parking`·기존 코스/여러 날 테스트, JS 문법을 확인한다.


## 검색 발견·광고 폭 점검

- 프로젝트 `docs/seo-and-ads.md`를 읽는다. `/area/{slug}/places/{page_number}`는 실제 DB의 소개·제목이 있는 장소를 content_id 순서로 24개씩 나누며, 디렉터리와 sitemap은 `INDEXABLE_PLACE_SQL`을 공유한다. 종료된/종료일 없는 축제와 빈 소개·제목은 제외한다. 페이지별 self canonical과 실제 이전·다음 href를 유지하며 전체 페이지를 1페이지 canonical로 합치지 않는다.
- 홈의 지역·테마 링크와 지역/장소의 전체 목록 진입점을 유지한다. sitemap은 리디렉션 `/festival` 대신 실제 월별 주소를 쓰고 `/lab`을 제외한다. 설명을 임의로 늘리거나 색인·AdSense 승인을 보장하지 않는다. 공유 page JSON-LD의 `<` 이스케이프, HTML DB 캐시 버전과 PWA 홈 캐시 버전을 함께 확인한다.
- `static/adfit.js`가 홈과 서버 렌더링 페이지의 기존 승인 5개 단위를 관리한다. 실제 칸 폭 320/728px으로 선택하고 320px 미만은 요청하지 않는다. 400px 이하 양옆 여백 확보, 광고 표기, 넓은 화면의 측면 공간을 유지한다. SDK는 trip.trendkit.app에서 한 번만 부르며 미리보기·자동 새로고침·창 크기 변경으로 추가 노출을 만들지 않는다. 모바일 문의 버튼은 남기고 카드 부가 문구만 접었다.
- AdFit 보고서의 요청/렌더링/실제 노출과 하루 적립금/CPC를 구분한다. 계정 보고서의 표 병합 셀을 고려하고 단위별 합계가 매체 합계와 맞는지 확인한다. 단위 발급 자체가 수익을 높인다고 설명하지 않으며 계정별 비공개 수익을 Git에 넣지 않는다. AdSense 병행은 실제 승인·발급 코드·자동 광고 설정을 확인한 뒤 콘텐츠를 사이에 두고 구성한다.
- `eval.test_seo_pages`, `eval.test_refresh_links`, `eval.test_lodgings`와 `node --test eval/test_adfit.mjs`를 실행한다. 실제 SQL은 선택적 `eval.test_seo_sql`과 로컬 전용 `TRIP_SEO_TEST_DATABASE_URL`로 임시 테이블에서 검증한다. 실제 운영 DB/AI/수집 API를 검사 fixture로 사용하지 않는다. 이번 변경은 API 이미지 재빌드만 필요하며 DB 마이그레이션·일일 수집·크론 변경이 없다. 배포 명령은 문서에서 현재 사용자 지시에 맞게 전달한다.

## 긴 공개 화면의 맨 위로 가기 (2026-12-03)

- 원본 저장소 `docs/scroll-navigation.md`를 읽는다. `static/back-to-top.js`·`.css`를 홈·`/trip`·`/lab`·`/contact`와 `app/pages.py` 서버 렌더링 페이지에 연결한다. 홈의 `처음으로`는 첫 검색 화면 복귀이며 새 버튼은 스크롤만 맨 위로 이동한다.
- 문서가 뷰포트보다 600px 넘게 길고 300px 또는 화면 높이 절반 이상 내렸을 때만 하단 버튼을 보인다. 결과 높이 변화·대화상자·모션 줄이기·인쇄·390px 가로 넘침을 확인한다.
- 홈 PWA 셸에 새 CSS/JS를 넣고 `static/sw.js` 버전을 `banajeol-v6`으로 갱신한다. 검색·코스·API 데이터를 캐싱하지 않는다. 광고·GA·추천 로직은 변경하지 않는다. 로컬 UI와 `eval.test_seo_pages`·`eval/test_adfit.mjs`를 검증하고 운영 배포는 현재 사용자 지시를 따른다.
