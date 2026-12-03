# 긴 공개 화면의 맨 위로 가기

2026-12-03 로컬 독립 체크아웃 구현. 운영 서버에는 반영하지 않았다.

- `static/back-to-top.js`와 `.css`를 홈·여러 날 여행·검색 실험실·문의·서버 렌더링 지역/장소 페이지에 연결했다. 홈의 `처음으로`는 첫 검색 화면으로 돌아가는 기존 동작으로 유지하고, 새 버튼은 현재 화면의 스크롤만 맨 위로 이동한다.
- 문서가 뷰포트보다 600px 넘게 길고 사용자가 300px 또는 화면 높이 절반 이상 내렸을 때만 버튼을 보인다. `ResizeObserver`가 결과 생성 후 길이 변화를 반영한다. 열린 `dialog`와 인쇄에서는 숨기고, 모션 줄이기 설정에서는 즉시 이동한다.
- 홈 PWA가 새 스크립트와 스타일을 오프라인에서도 읽도록 `static/sw.js` 셸에 추가하고 캐시 버전을 `banajeol-v6`으로 올렸다. 검색·코스·API 응답을 캐싱하지 않는다. 광고 단위·SDK·GA·여행 추천 로직은 바꾸지 않았다.
- `node --check`로 스크립트·서비스워커, `python3 -m py_compile app/pages.py`, `node --test eval/test_adfit.mjs` 3건, `uv run --python 3.11 --with-requirements requirements.txt python -m unittest eval.test_seo_pages -v` 4건을 확인했다. 로컬 정적 서버에서 390px 홈·여러 날 화면을 내려 버튼 표시와 상단 복귀, 가로 넘침 없음을 확인했다. 정적 서버의 `/api/*` 404는 백엔드 없이 UI만 확인한 결과다.
