"""격리 PostgreSQL에서 원문 보존·공개 교정·원문 변경 시 자동 무효화를 확인한다."""
import os
from pathlib import Path
from datetime import datetime
import unittest

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from app import course, quality, search, trip_plan, verified
from app.hours import parse as parse_hours
from scripts import publish_verified_corrections as initial_corrections


ROOT = Path(__file__).resolve().parent.parent
DSN = os.getenv("TRIP_VERIFIED_TEST_DATABASE_URL")


@unittest.skipUnless(DSN, "격리 테스트 DB URL 필요")
class VerifiedCorrectionsSqlTests(unittest.TestCase):
    def setUp(self):
        self.conn = psycopg.connect(DSN, autocommit=True, row_factory=dict_row)
        self.schema = f"trip_verified_{os.getpid()}_{id(self) % 100000}"
        self.conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(self.schema)))
        self.conn.execute("""CREATE TABLE places (
            content_id BIGINT PRIMARY KEY, title TEXT, addr TEXT, area_code INT, content_type INT,
            image_url TEXT, overview TEXT, cat3 TEXT, baby_ok BOOLEAN, pet_allowed BOOLEAN,
            homepage TEXT, list_modified TEXT, fetched_at TIMESTAMPTZ, intro_checked_at TIMESTAMPTZ,
            lat DOUBLE PRECISION, lon DOUBLE PRECISION, event_start DATE, event_end DATE,
            intro_status TEXT, intro_reason TEXT,
            indoor BOOLEAN, usetime TEXT, restdate TEXT, parking TEXT)""")
        self.conn.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        self.conn.execute((ROOT / "sql/009_quality_review.sql").read_text())
        self.conn.execute((ROOT / "sql/010_verified_corrections.sql").read_text())
        self.conn.execute("""INSERT INTO places
            (content_id, title, area_code, content_type, lat, lon, overview, indoor, usetime) VALUES
            (125648, '직연폭포', 32, 12, 38.10, 127.90, '야외 폭포 산책로', TRUE, NULL),
            (2647847, '낭만포차거리', 38, 39, 34.75, 127.75, '여수 음식점', NULL, '17:00~24:00')""")
        self.conn.execute("""INSERT INTO quality_field_checks
            (content_id, field_name, value_hash, verdict, source_kind, evidence_url, note) VALUES
            (125648, 'indoor', md5('true'), 'mismatch', 'official_site',
             'https://example.org/waterfall', '야외 폭포'),
            (2647847, 'usetime', md5('17:00~24:00'), 'mismatch', 'official_site',
             'https://example.org/hours', '공식 시간과 다름')""")

    def tearDown(self):
        self.conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))
        self.conn.close()

    def test_publish_preserves_source_and_exposes_only_verified_value(self):
        self.assertEqual(quality.publish_correction(self.conn, 125648, "indoor", False), "ok")
        row = self.conn.execute("SELECT * FROM public_places WHERE content_id = 125648").fetchone()
        self.assertIs(row["indoor"], True)
        self.assertIs(row["public_indoor"], False)
        self.assertEqual(row["public_corrections"]["indoor"]["source_url"],
                         "https://example.org/waterfall")
        reviewed_at = quality.place(self.conn, 125648)["checks"]["indoor"]["checked_at"]
        self.assertEqual(datetime.fromisoformat(row["public_corrections"]["indoor"]["verified_at"]),
                         reviewed_at)
        self.assertEqual(verified.revision(self.conn), 1)
        self.assertEqual(quality.publish_correction(self.conn, 2647847, "usetime",
                                                     "18:00~01:00 (익일)"), "ok")
        row = self.conn.execute("SELECT * FROM public_places WHERE content_id = 2647847").fetchone()
        self.assertEqual(row["usetime"], "17:00~24:00")
        self.assertEqual(verified.row(row)["usetime"], "18:00~01:00 (익일)")
        self.assertEqual(parse_hours(verified.row(row)["usetime"], None)["close"], 25 * 60)

    def test_source_change_invalidates_published_correction_and_cache_revision(self):
        quality.publish_correction(self.conn, 125648, "indoor", False)
        self.conn.execute("UPDATE places SET indoor = FALSE WHERE content_id = 125648")
        row = self.conn.execute("SELECT * FROM public_places WHERE content_id = 125648").fetchone()
        self.assertIs(row["public_indoor"], False)
        self.assertEqual(row["public_corrections"], {})
        self.assertTrue(quality.place(self.conn, 125648)["checks"]["indoor"]["stale"])
        self.assertEqual(verified.revision(self.conn), 2)
        self.assertEqual(quality.publish_correction(self.conn, 125648, "indoor", True), "stale")

    def test_rereview_and_retract_remove_publication(self):
        quality.publish_correction(self.conn, 125648, "indoor", False)
        self.assertTrue(quality.retract_correction(self.conn, 125648, "indoor"))
        self.assertIs(self.conn.execute("SELECT public_indoor FROM public_places WHERE content_id=125648")
                      .fetchone()["public_indoor"], True)
        quality.publish_correction(self.conn, 125648, "indoor", False)
        self.assertTrue(quality.save_field_check(self.conn, 125648, "indoor", "unknown", None, None, ""))
        self.assertIsNone(quality.place(self.conn, 125648)["checks"]["indoor"]["published_at"])
        self.assertEqual(verified.revision(self.conn), 4)

    def test_unverified_or_same_value_cannot_be_published(self):
        self.assertEqual(quality.publish_correction(self.conn, 125648, "indoor", True), "same")
        self.assertEqual(quality.publish_correction(self.conn, 125648, "indoor", "false"), "invalid")
        self.assertEqual(quality.publish_correction(self.conn, 2647847, "usetime", "   "), "invalid")
        self.conn.execute("UPDATE quality_field_checks SET source_kind = 'other' WHERE content_id=125648")
        self.assertEqual(quality.publish_correction(self.conn, 125648, "indoor", False),
                         "evidence_required")

    def test_migration_can_restart_after_partial_application(self):
        self.conn.execute((ROOT / "sql/010_verified_corrections.sql").read_text())
        self.assertEqual(self.conn.execute("SELECT count(*) AS n FROM public_places").fetchone()["n"], 2)
        self.assertEqual(verified.revision(self.conn), 0)

    def test_search_course_and_multiday_use_the_same_effective_fields(self):
        quality.publish_correction(self.conn, 125648, "indoor", False)
        quality.publish_correction(self.conn, 2647847, "usetime", "18:00~01:00 (익일)")
        self.assertEqual(search.keyword_search(self.conn, "직연폭포", filters={"indoor": True}), [])
        found = search.keyword_search(self.conn, "직연폭포", filters={"indoor": False})
        self.assertEqual(found[0]["content_id"], 125648)
        self.assertIs(found[0]["indoor"], False)
        self.assertIn("indoor", found[0]["corrections"])
        self.assertIs(course._place(self.conn, 125648)["indoor"], False)
        hotel = {"lat": 34.75, "lon": 127.75}
        candidates = trip_plan.load_candidates(self.conn, hotel, radius_km=5)
        self.assertEqual(candidates[0]["usetime"], "18:00~01:00 (익일)")

    def test_initial_batch_checks_all_sources_and_freshness(self):
        urls = {row[0]: row[3] for row in initial_corrections.CORRECTIONS}
        self.conn.execute("""INSERT INTO places (content_id, title, indoor)
                             VALUES (126122, '부산 송도해수욕장', TRUE)""")
        self.conn.execute("""INSERT INTO quality_field_checks
                            (content_id, field_name, value_hash, verdict, source_kind, evidence_url)
                            VALUES (126122, 'indoor', md5('true'), 'mismatch', 'official_site', %s)""",
                          (urls[126122],))
        for content_id in (125648, 2647847):
            self.conn.execute("UPDATE quality_field_checks SET evidence_url=%s WHERE content_id=%s",
                              (urls[content_id], content_id))
        self.assertEqual(len(initial_corrections.inspect(self.conn)), 3)
        self.conn.execute("UPDATE places SET indoor=FALSE WHERE content_id=126122")
        with self.assertRaisesRegex(RuntimeError, "현재 원문"):
            initial_corrections.inspect(self.conn)


if __name__ == "__main__":
    unittest.main()
