# Gemini 한도 시 OpenAI 백업

운영 모델/키는 Gemini를 유지한다. HTTP 429일 때만 별도 `OPENAI_FALLBACK_API_KEY`로
공식 `gpt-5.4-mini-2026-03-17`을 호출하는 선택 기능이다. 기본은 꺼져 있다.
키를 두 앱에 따로 넣지 않아도 공용 `/ai-fallback/openai-api-key` 파일에서 읽을 수 있다.
서버의 `portal-portfolio/tools/set_openai_fallback_key.py`가 숨김 입력을 처리한다.
임베딩과 벡터 차원은 전환하지 않는다. 백업도 실패하면 기존 코스 규칙 대체가 적용된다.

portal과 같은 Ubuntu 서버의 `/home/koo/server/ai-fallback-budget`를 마운트해
두 앱+수집기의 사용량을 하나의 SQLite DB로 센다. 호출 전 예약, usage 정산, UTC 자정 초기화,
합계 기본 200만 토큰 상한이다. 400/401/403/5xx/시간 초과는 무료 소진으로 판정하지 않는다.
기존 `FALLBACK_CHAT_BASE`의 로컬 백업 설정은 별개로 유지한다.

**이것은 청구 보증이 아니다.** OpenAI의 무료 전용 API 옵션은 없고,
다른 프로그램의 같은 조직 모델 그룹 사용은 이 DB에 잡히지 않는다.
계정 공유 혜택·프로젝트·모델별 실제 정산을 확인한 후 활성화한다.
확인 전에는 `.env.example`의 활성화/검증 플래그 0을 유지한다.

두 저장소의 `ingest/openai_fallback.py`와 `portal/app/llm/openai_fallback.py`는 동일 모듈이다.
수정 시 양쪽과 예산 테스트를 같이 갱신한다. DB를 지우거나 앱별 다른 경로로 분리하지 않는다.

전체 환경변수 설명, Git 반영, 서버 배포, 안전한 상태 조회 명령은
[portal 배포 문서](https://github.com/9seebird/portal-portfolio/blob/main/docs/ai-fallback.md)에 있다.
배포 문서는 Mac의 `/Users/axteam/Documents/claude/portal-portfolio/docs/ai-fallback.md`에서도 읽을 수 있다.

사용자 실행:

```bash
cd /Users/axteam/Documents/claude/trip-rag
uv run --python 3.11 --with-requirements requirements.txt python -m unittest eval.test_chat_quota eval.test_openai_fallback -v
git add ingest/bizrouter.py ingest/openai_fallback.py docker-compose.prod.yml .env.example eval/test_chat_quota.py eval/test_openai_fallback.py docs/ai-fallback.md skills/trendkit-trip/SKILL.md README.md
git commit -m "Add shared-budget OpenAI backup for Gemini quota errors"
git push origin main
```

Ubuntu에서 사용자 실행:

```bash
mkdir -p /home/koo/server/ai-fallback-budget
cd /home/koo/server/trip-rag
git status --short
git pull --ff-only origin main
docker compose -f docker-compose.prod.yml up -d --build api
docker exec triprag-prod-api python -m ingest.openai_fallback
```

환경변수는 문서를 확인해 `.env`에 별도로 입력한다. 실제 키를 Git에 추가하지 않는다.

## 2026-12-01 실제 검증과 활성화

- 공용 키의 프로젝트가 입력/출력 공유 대상 `portfolio`임을 API 응답 헤더와 Platform 화면으로 대조했다.
- 계정의 일일 무료 토큰 프로그램 참여를 확인했다.
- `gpt-5.4-mini-2026-03-17` 텍스트 14토큰, 사용자 정의 함수 호출 149토큰,
  고정 tool 결과의 최종 응답 170토큰, 합계 3건/333토큰이 모두 HTTP 200이었다.
- Analytics의 **데이터 공유 인센티브 등급**이 기존 5건/83토큰에서 8건/416토큰으로 증가했다.
  차이가 이번 API usage와 일치했다. API의 `service_tier=default`나 반올림 잔액만으로 무료 판정하지 않았다.
- 검증 333토큰도 공유 예산에 기록했다. 비공개 메타데이터 증거 파일은 호스트 공용 폴더의
  `verification-20261201.jsonl`이다. 키와 실제 직원 자료는 기록하지 않았다.
- 운영에서 `OPENAI_FALLBACK_ENABLED=1`, `OPENAI_FALLBACK_ELIGIBLE_CONFIRMED=1`을 적용한다.
  trip은 함수 도구를 보내지 않으므로 `OPENAI_FALLBACK_TOOLS_VERIFIED=0`을 유지한다.
- Gemini 주 모델, 임베딩, 기존 로컬 백업은 유지한다. 두 앱의 공용 상한은 하루 200만 토큰이다.
- 검증은 현재 키/모델/요청 형식에 한정하며, 유료 호스팅 도구나 향후 조건의 무료 보장이 아니다.
  새 환경의 예시 플래그는 0을 유지한다. 상세 증거와 명령은 위 portal 배포 문서를 참고한다.
