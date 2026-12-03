# 관리자 요청 기록 조회

`/admin` 통계 화면의 **요청 기록**은 `search_log`의 검색(`find`), 반나절 코스(`course`), 여러 날 일정(`trip`)을 한국 시간 날짜 범위와 종류로 조회한다. 과거에는 통계 기간 선택과 관계없이 가장 최근 40건만 보였다.

- `GET /api/admin/requests?from=YYYY-MM-DD&to=YYYY-MM-DD&kind=all|find|course|trip&before=ID`는 기존 `ADMIN_TOKEN`을 `X-Admin-Token`으로 확인한다. `from`·`to`는 포함 날짜이며 한국 시간 자정 기준이다. `before`는 이전 페이지의 마지막 ID다.
- 한 번에 최대 40건과 다음 커서만 반환한다. 날짜 조건은 `search_log.ts`의 기존 인덱스를 활용하고 조회에 5초 제한을 둔다. 전체 로그나 IP를 조회하지 않는다. 역순 날짜는 422로 거절한다.
- 검색 횟수는 방문자 수가 아니다. 기존 `search_log`에는 IP·브라우저·방문자 ID가 없고, 제가 돌린 품질 테스트도 검색 기록에 섞인다. 과거 기록만으로 사용자와 운영자, 사람과 봇을 확정 분리할 수 없다. GA4 측정 ID는 홈·여러 날·장소 페이지에 있으므로 유입 경로와 사용자 추정치는 GA4에서 별도로 본다.
- 앞으로 자체 방문자를 구분하려면 원본 IP 저장보다는 짧게 유지하는 무작위 브라우저 식별값, 운영자 테스트 제외 표시, 보관기간과 처리방침 문구를 함께 설계해야 한다. 브라우저 ID도 여러 기기·시크릿 모드·쿠키 삭제에 따라 바뀌고 봇을 사람으로 오인할 수 있으므로 `실제 사람 수`라고 표시하지 않는다. [TrendKit 개인정보처리방침](https://trendkit.app/privacy)은 쿠키·IP·이용 기록 항목을 폭넓게 안내하지만, trip-rag가 새 식별자를 저장한다면 목적·기간·삭제 방법을 구체적으로 보강해야 한다. 이 변경에는 새 식별자를 추가하지 않았다.

로컬 확인: `uv run --python 3.11 --with-requirements requirements.txt python -m unittest eval.test_admin_requests -v`, `node --check`로 `static/admin.html`의 스크립트 검사. 운영 반영은 API 이미지를 재빌드하면 된다. DB 마이그레이션은 없다. 배포는 사용자가 수행한다.
