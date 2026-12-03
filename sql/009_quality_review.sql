-- 관리자의 검색 적합도 판정과 장소 필드 근거. 원천 places 값은 수정하지 않는다.
CREATE TABLE IF NOT EXISTS quality_relevance (
  question_id TEXT NOT NULL,
  content_id BIGINT NOT NULL,
  candidate_hash TEXT NOT NULL,             -- 판정 당시 질문·후보 내용; 바뀌면 재검수
  verdict TEXT NOT NULL CHECK (verdict IN ('good', 'bad', 'uncertain')),
  note TEXT NOT NULL DEFAULT '',
  judged_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (question_id, content_id)
);

CREATE TABLE IF NOT EXISTS quality_question_snapshots (
  question_id TEXT PRIMARY KEY,
  captured_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  items JSONB NOT NULL,
  weak BOOLEAN NOT NULL DEFAULT FALSE,
  dropped_filters JSONB NOT NULL DEFAULT '[]'::jsonb
);

CREATE TABLE IF NOT EXISTS quality_field_checks (
  content_id BIGINT NOT NULL,
  field_name TEXT NOT NULL CHECK (field_name IN
    ('coords', 'event_dates', 'indoor', 'overview', 'intro', 'usetime', 'restdate', 'parking')),
  value_hash TEXT NOT NULL,                 -- 검수 당시 값의 md5; 원문 중복 저장 방지
  verdict TEXT NOT NULL CHECK (verdict IN ('confirmed', 'mismatch', 'unknown')),
  source_kind TEXT CHECK (source_kind IN ('official_site', 'phone', 'on_site', 'other')),
  evidence_url TEXT,
  note TEXT NOT NULL DEFAULT '',
  checked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (content_id, field_name)
);
CREATE INDEX IF NOT EXISTS quality_field_checks_verdict_idx
  ON quality_field_checks (verdict, checked_at DESC);
