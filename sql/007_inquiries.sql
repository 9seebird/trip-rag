-- 이용자 문의·개선 제안. 검색 결과 투표(feedback)와 별도로 관리한다.
-- IP·좌표는 저장하지 않는다. 접수 내용과 선택 이메일은 180일 후 삭제 대상이다.
CREATE TABLE IF NOT EXISTS inquiries (
  id            BIGSERIAL PRIMARY KEY,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  category      TEXT NOT NULL CHECK (category IN ('question', 'bug', 'improvement', 'other')),
  body          TEXT NOT NULL,
  email         TEXT,
  email_consented_at TIMESTAMPTZ,
  source_path   TEXT NOT NULL,
  search_query  TEXT,
  status        TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'reviewing', 'done')),
  admin_note    TEXT NOT NULL DEFAULT '',
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at    TIMESTAMPTZ NOT NULL DEFAULT (now() + interval '180 days'),
  CONSTRAINT inquiries_email_consent CHECK (email IS NULL OR email_consented_at IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS inquiries_status_id_idx ON inquiries (status, id DESC);
CREATE INDEX IF NOT EXISTS inquiries_expires_idx ON inquiries (expires_at);
