# 공식 출처 확인값의 공개 교정

2026-12-04 구현. 이전 검수 근거는 `eval/quality-review-20261204.md`에 있다.

## 저장 원칙

- `places`의 관광공사 원문과 파생 `indoor` 판정은 보존한다. 관리자 `quality_field_checks`의 **불일치** 판정 중 운영 주체 `official_site` 주소가 있는 `indoor`, `usetime`, `restdate`, `parking`에만 교정값을 공개할 수 있다.
- `sql/010_verified_corrections.sql`은 교정값·공개 시각 컬럼과 `public_places` 읽기 전용 뷰를 만든다. 뷰는 검수 당시 원문 해시가 현재 원문과 일치할 때만 교정값을 적용한다. 원문이 바뀌면 교정값과 출처가 공개에서 자동으로 빠지고 관리자에 `재검수`가 표시된다.
- 관리자가 판정을 다시 저장하거나 교정을 중지하면 공개값은 원문으로 돌아간다. 공개·중지·원문 변경은 캐시 수정 번호를 올린다. 검색, 반나절 코스, 지역·테마·장소 페이지의 캐시 키는 이 번호를 사용한다. 브라우저가 이미 받은 HTML은 최대 10분 동안 남을 수 있다.
- 공개 검색의 실내 필터·결과 배지, 지역/테마의 실내 목록, 장소 상세, 반나절 코스와 여러 날 일정의 운영시간 판단이 같은 교정값을 사용한다. 장소 상세와 해당 코스 카드에는 운영 주체 출처와 확인 날짜를 표시한다. 주차 설명을 교정하면 `/api/parking`에도 반영된다.
- 공식 사이트 URL은 관리자 화면에 기록한 근거를 재사용한다. 교정 입력 API는 관리자 인증·현재 원문 해시·공식 출처·원문과 다른 값·필드별 타입을 확인한다. 임의의 검색 결과나 LLM 판정만으로 공개하지 않는다.

## 초기 교정 대상

운영에서 이미 공식 출처를 붙여 `mismatch`로 기록한 다음 세 건은 **새 API 이미지 배포와 마이그레이션 성공 후** 적용한다. `scripts/publish_verified_corrections.py`는 세 건의 원문 해시·불일치 판정·공식 URL·기존 공개 상태를 먼저 확인한다. 기본 실행은 읽기 전용이고 `--apply`는 모두 통과할 때만 한 트랜잭션으로 공개한다. 새 장소는 관리자 화면에서 별도 검수한다.

| ID | 필드 | 교정값 | 출처 |
|---:|---|---|---|
| 125648 직연폭포 | `indoor` | `false` | [양구군 관광](https://www.ygtour.kr/Home/Home/H30000/H30100/placeDetail?place_no=623) |
| 126122 부산 송도해수욕장 | `indoor` | `false` | [부산시 관광](https://www.visitbusan.net/kr/index.do?menuCd=DOM_000000201001001000&uc_seq=286) |
| 2647847 낭만포차거리 | `usetime` | `18:00~01:00 (익일, 동·하절기 동일)` | [여수시 관광](https://yeosu.go.kr/tour/leisure/bambada/gun_carriage) |

여수 시간 표기는 공식 안내의 `18:00~익일 01:00`을 같은 뜻으로 표현하면서 기존 시간 파서가 다음 날 01:00으로 계산할 수 있게 한 것이다. 개별 포차의 영업시간과 거리 전체 운영시간은 다를 수 있다.

## 검증과 운영

- `eval.test_verified_corrections_sql`을 격리 PostgreSQL 16에서 실행해 공개·중지·원문 변경·검색 필터·코스·여러 날 일정을 검증했다. `eval.test_verified_public`과 전체 `eval/test_*.py`, 인라인 JS 문법, 관리자 320/390px를 확인한다.
- 배포는 API 이미지 재빌드가 필요하다. 시작 시 `010_verified_corrections.sql`이 적용되며 실패하면 API 기동에 실패한다. 수집 cron과 TourAPI 한도는 바뀌지 않는다.
- 운영 확인은 `/api/health`, API 시작 로그 최근 50줄, 위 세 장소의 공개 API·장소 페이지·실내 검색 조건, 관리자 공개 판정의 `stale=false`만 소량 조회한다. 서버 전체 로그나 장소 전체 목록을 덤프하지 않는다.

## 배포 명령 (사용자 실행)

작업 PC에서 프로젝트 파일만 Git에 올린다. 로컬 커밋이 이미 있으면 첫 두 줄은 생략한다.

```sh
cd /Users/axteam/Documents/claude/trip-rag
git status --short
git push origin main
```

운영 서버에서 다음 순서로 실행한다. 수집 스크립트·cron은 실행하지 않는다.

```sh
cd /home/koo/server/trip-rag
git pull --ff-only origin main
docker compose -f docker-compose.prod.yml up -d --build api
docker logs --tail 50 triprag-prod-api
docker compose -f docker-compose.prod.yml exec -T api python -m scripts.publish_verified_corrections
docker compose -f docker-compose.prod.yml exec -T api python -m scripts.publish_verified_corrections --apply
curl -fsS https://trip.trendkit.app/api/health
```

마지막 세 장소의 공개값과 `corrections` 출처는 `/api/place/125648`, `/api/place/126122`, `/api/place/2647847`에서 각각 확인한다. `--apply` 전에 점검이 실패하면 원문·공식 안내·관리자 검수 상태를 다시 확인한다. 롤백은 관리자 품질 검수 화면의 `공개 교정 중지` 또는 인증된 `DELETE /api/admin/quality/place/{id}/{field}/correction`으로 한다.
