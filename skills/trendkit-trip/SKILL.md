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
