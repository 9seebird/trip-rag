-- detailIntro2의 빈 성공 응답과 실제 API 오류를 구분한다.
-- 기존 failed 행의 원인은 저장되지 않았으므로 추측해 일괄 변환하지 않는다.
ALTER TABLE places ADD COLUMN IF NOT EXISTS intro_reason TEXT;
ALTER TABLE places ADD COLUMN IF NOT EXISTS intro_checked_at TIMESTAMPTZ;
