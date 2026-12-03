# 주변 숙소와 외부 예약 검색 (2026-12-03)

## 동작

- 검색 장소 상세 창에서 `주변 숙소 찾기`, 반나절 코스 끝에서 `마지막 장소 주변 숙소`를 누르면 조회한다. 서버 렌더링 `/place/{id}`에서도 `/?lodgings={id}`로 같은 화면을 연다.
- `GET /api/lodgings?id={content_id}`는 운영 DB의 장소 좌표만 사용한다. 임의 좌표를 받지 않는다. `app/limits.py`의 공개 요청 제한을 적용한다.
- `app/kakao.py`는 기존 `KAKAO_REST_KEY`로 카카오 로컬 카테고리 검색 `AD5`를 10km 안에서 가까운 순으로 최대 6건 호출한다. 기존 `KAKAO_DAILY_LIMIT`와 `api_calls` 호출 기록을 공유한다. 키가 없거나 한도에 닿으면 화면에 이유를 표시한다.
- 응답에는 숙소명, 주소, 카카오가 제공한 직선 거리, 카카오맵 장소 URL과 지도 표시용 좌표만 넣는다. 다른 응답 필드(가격, 평점, 후기 등)는 반환하거나 DB에 저장하지 않는다. 브라우저에서는 열린 탭의 메모리에만 조회 결과를 둔다.
- 각 숙소의 링크는 카카오맵 장소와 NOL·여기어때·네이버의 **숙소명 검색 결과**를 연다. 특정 숙소의 예약 상품으로 직접 연결되거나 네 사이트에 모두 같은 숙소가 있다는 보장은 없다. 이용자가 숙소명·주소를 확인하고 각 사이트에서 날짜·인원을 정해 요금을 확인한다. 순서는 거리 기준이며 최저가 비교 결과가 아니다.

## 숙소 위치 지도

- `GET /api/lodgings`는 서버 DB의 기준 장소 좌표를 `center`, 카카오 숙소 좌표를 각 `item.lat`/`item.lon`에 넣는다. 잘못된 좌표·링크는 제외한다. 별도 장소 API나 예약 사이트 API는 호출하지 않는다.
- `static/index.html`의 기존 카카오 지도 JavaScript SDK로 숙소 목록 바로 위에 지도를 만든다. 기준 장소와 최대 6개 숙소를 한 지도에 표시하고 번호를 목록과 맞춘다. 서로 8m 안의 숙소는 번호를 한 핀으로 묶어 겹침을 피한다. 핀은 위치 표시용이고, 숙소별 카카오맵 링크는 번호가 같은 목록 카드에 있다. 상세 창에서 CustomOverlay 핀 클릭 시 지도 컨테이너의 `overflow:hidden`이 숨겨진 스크롤을 허용해 오버레이가 어긋나는 현상을 확인했다. 카카오 SDK가 컨테이너에 `overflow:hidden`을 인라인으로 다시 지정하므로 숙소 지도에만 `overflow:clip!important`를 적용해 컨테이너 스크롤을 막고 핀 클릭 동작은 두지 않는다. 지도는 손가락 스크롤을 막지 않도록 이동·확대를 잠근다.
- `KAKAO_JS_KEY`가 없거나 SDK 로드가 실패하면 지도 영역을 빼고 기존 숙소 목록·외부 검색 링크를 유지한다. 지도는 숙소 조회 후에만 생성하며, 목록은 DB에 저장하지 않는다. 구현은 카카오의 [지도 Web API](https://apis.map.kakao.com/web/documentation/) `Map`·`CustomOverlay`·`LatLngBounds`를 사용한다.

## 링크와 운영

- NOL 검색 경로 `https://nol.yanolja.com/discovery/list/search/PRODUCT_CATEGORY_KOREA_ACCOMMODATION?q=...`와 여기어때 검색 경로 `https://www.yeogi.com/domestic-accommodations?keyword=...`는 2026-12-03 실제 검색 화면에서 확인했다. 경로가 바뀌면 직접 다시 확인한다. 예약 사이트의 콘텐츠는 수집하지 않는다.
- 카카오 카테고리 `AD5`와 거리 정렬은 [카카오 로컬 API 공식 문서](https://developers.kakao.com/docs/latest/ko/local/dev-guide#search-by-category)를 따른다. 카카오 API 키 사용 설정과 할당량은 운영 계정에서 확인한다.
- 검증: `uv run --python 3.11 --with-requirements requirements.txt python -m unittest eval.test_lodgings eval.test_refresh_links -v` (13개 통과), `static/index.html`의 인라인 스크립트 `node --check`, 모의 응답 화면 확인.
- 배포는 API 이미지 갱신만 필요하다. DB 마이그레이션이나 크론 변경은 없다. 서버 `.env`에 `KAKAO_REST_KEY`가 비어 있으면 버튼은 보이지만 조회는 준비 중 상태를 반환한다.

## 운영 확인 (2026-12-03)

- `334fc85`를 서버 `main`에 fast-forward로 반영하고 API 컨테이너를 다시 빌드했다. 기존 서버 수정 파일 `eval/results.md`, `scripts/backup_db.sh`와 `.env.old`는 유지했다.
- 운영 컨테이너에서 `KAKAO_REST_KEY`가 설정돼 있음을 값 없이 확인했다. 현재 서버의 API 바인딩은 `127.0.0.1:8080`이며 `/api/health`는 `{"ok":true}`를 반환했다.
- 운영 DB에서 좌표가 있는 장소 1건(`3067314`, 남산예장공원)을 선택해 `/api/lodgings?id=3067314`를 1회 호출했다. 응답은 `status=ok`, 숙소 6건이었다. 공개 주소 `/?lodgings=3067314`에서도 숙소명·거리·네 외부 링크가 표시됐다.
- 확인 당시 백업과 매일 수집 크론은 등록돼 있고, 당일 04:30 백업은 로컬 덤프와 NAS 복사를 완료했다. `HC_PING_URL`, `HC_BACKUP_URL`은 설정되지 않았다. 이후 상태는 서버에서 재확인한다.
