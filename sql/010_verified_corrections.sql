-- 검수 근거와 TourAPI 원문을 보존한 채 공개값만 별도로 교정한다.
-- 원문 해시가 바뀌면 교정은 자동으로 공개에서 빠지고 재검수가 필요하다.
ALTER TABLE quality_field_checks ADD COLUMN IF NOT EXISTS corrected_bool BOOLEAN;
ALTER TABLE quality_field_checks ADD COLUMN IF NOT EXISTS corrected_text TEXT;
ALTER TABLE quality_field_checks ADD COLUMN IF NOT EXISTS published_at TIMESTAMPTZ;

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint
                 WHERE conname = 'quality_published_correction_valid'
                   AND conrelid = 'quality_field_checks'::regclass) THEN
    ALTER TABLE quality_field_checks ADD CONSTRAINT quality_published_correction_valid CHECK (
      published_at IS NULL OR (
        verdict = 'mismatch' AND source_kind = 'official_site' AND evidence_url IS NOT NULL
        AND ((field_name = 'indoor' AND corrected_bool IS NOT NULL AND corrected_text IS NULL)
          OR (field_name IN ('usetime', 'restdate', 'parking')
              AND corrected_bool IS NULL AND nullif(btrim(corrected_text), '') IS NOT NULL))
      )
    );
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS public_correction_revision (
  id BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (id),
  revision BIGINT NOT NULL DEFAULT 0
);
INSERT INTO public_correction_revision (id) VALUES (TRUE) ON CONFLICT (id) DO NOTHING;

CREATE OR REPLACE FUNCTION bump_correction_revision_on_source_change() RETURNS trigger AS $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM quality_field_checks c
    WHERE c.content_id = NEW.content_id AND c.published_at IS NOT NULL
      AND ((c.field_name = 'indoor' AND OLD.indoor IS DISTINCT FROM NEW.indoor)
        OR (c.field_name = 'usetime' AND OLD.usetime IS DISTINCT FROM NEW.usetime)
        OR (c.field_name = 'restdate' AND OLD.restdate IS DISTINCT FROM NEW.restdate)
        OR (c.field_name = 'parking' AND OLD.parking IS DISTINCT FROM NEW.parking))
  ) THEN
    UPDATE public_correction_revision SET revision = revision + 1 WHERE id = TRUE;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS places_correction_source_change ON places;
CREATE TRIGGER places_correction_source_change
AFTER UPDATE OF indoor, usetime, restdate, parking ON places
FOR EACH ROW EXECUTE FUNCTION bump_correction_revision_on_source_change();

CREATE OR REPLACE VIEW public_places AS
SELECT p.*,
       coalesce(ci.corrected_bool, p.indoor) AS public_indoor,
       coalesce(cu.corrected_text, p.usetime) AS public_usetime,
       coalesce(cr.corrected_text, p.restdate) AS public_restdate,
       coalesce(cp.corrected_text, p.parking) AS public_parking,
       jsonb_strip_nulls(jsonb_build_object(
         'indoor', CASE WHEN ci.content_id IS NOT NULL THEN jsonb_build_object(
           'source_url', ci.evidence_url, 'verified_at', ci.checked_at) END,
         'usetime', CASE WHEN cu.content_id IS NOT NULL THEN jsonb_build_object(
           'source_url', cu.evidence_url, 'verified_at', cu.checked_at) END,
         'restdate', CASE WHEN cr.content_id IS NOT NULL THEN jsonb_build_object(
           'source_url', cr.evidence_url, 'verified_at', cr.checked_at) END,
         'parking', CASE WHEN cp.content_id IS NOT NULL THEN jsonb_build_object(
           'source_url', cp.evidence_url, 'verified_at', cp.checked_at) END
       )) AS public_corrections
FROM places p
LEFT JOIN quality_field_checks ci ON ci.content_id = p.content_id AND ci.field_name = 'indoor'
  AND ci.verdict = 'mismatch' AND ci.published_at IS NOT NULL
  AND ci.value_hash = md5(coalesce(p.indoor::text, '미정'))
LEFT JOIN quality_field_checks cu ON cu.content_id = p.content_id AND cu.field_name = 'usetime'
  AND cu.verdict = 'mismatch' AND cu.published_at IS NOT NULL
  AND cu.value_hash = md5(coalesce(p.usetime, ''))
LEFT JOIN quality_field_checks cr ON cr.content_id = p.content_id AND cr.field_name = 'restdate'
  AND cr.verdict = 'mismatch' AND cr.published_at IS NOT NULL
  AND cr.value_hash = md5(coalesce(p.restdate, ''))
LEFT JOIN quality_field_checks cp ON cp.content_id = p.content_id AND cp.field_name = 'parking'
  AND cp.verdict = 'mismatch' AND cp.published_at IS NOT NULL
  AND cp.value_hash = md5(coalesce(p.parking, ''));
