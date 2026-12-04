"""TourAPI 원문과 분리된, 출처를 확인해 공개한 장소 교정값."""

FIELDS = ("indoor", "usetime", "restdate", "parking")


def row(value):
    """public_places 행의 공개 필드를 원문 대신 넣는다. 원문은 DB에 보존된다."""
    result = dict(value)
    for field in FIELDS:
        public = f"public_{field}"
        if public in result:
            result[field] = result[public]
    return result


def revision(conn):
    return conn.execute("SELECT revision FROM public_correction_revision WHERE id = TRUE").fetchone()["revision"]


def bump(conn):
    conn.execute("UPDATE public_correction_revision SET revision = revision + 1 WHERE id = TRUE")
