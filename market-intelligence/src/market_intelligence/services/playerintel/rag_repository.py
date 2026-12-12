"""Registry for immutable PlayerIntel RAG documents and current citation eligibility."""

from contextlib import closing, contextmanager

from market_intelligence.services.playerintel.policy import warnings_for

ELIGIBLE = "s.review_status='approved' AND a.processing_status='completed'"
FIELDS = """s.signal_id, s.player_name, s.team_name, s.status_normalized,
            s.confidence, s.claim_state, s.game_link_status, s.affected_game_date,
            s.evidence_quote, s.observed_at, a.source_url, a.title"""


class PlayerintelRagRepository:
    def __init__(self, database):
        self.database = database

    @contextmanager
    def sync_lock(self):
        # A session lock serializes manual and scheduled jobs without holding a SQL transaction.
        with self.database.connection() as connection:
            with closing(connection.cursor()) as cursor:
                cursor.execute("SELECT pg_try_advisory_lock(215012)")
                acquired = cursor.fetchone()[0]
            connection.rollback()
            if not acquired:
                raise RuntimeError("Another PlayerIntel RAG sync is already running.")
            try:
                yield
            finally:
                with closing(connection.cursor()) as cursor:
                    cursor.execute("SELECT pg_advisory_unlock(215012)")
                connection.rollback()

    def _read(self, sql, params=()):
        with self.database.connection() as connection:
            try:
                with closing(connection.cursor()) as cursor:
                    cursor.execute("SET LOCAL statement_timeout = '8s'")
                    cursor.execute(sql, params)
                    fields = [column[0] for column in cursor.description]
                    return [dict(zip(fields, row)) for row in cursor.fetchall()]
            finally:
                connection.rollback()

    def pending(self, corpus_name, limit):
        return self._read(
            f"""SELECT {FIELDS}
                FROM market_intel.playerintel_signals s
                JOIN market_intel.playerintel_articles a USING(article_id)
                LEFT JOIN market_intel.playerintel_rag_files r USING(signal_id)
                WHERE {ELIGIBLE} AND
                  (r.signal_id IS NULL OR (r.rag_file_name IS NULL AND r.corpus_name=%s))
                ORDER BY s.observed_at,s.signal_id LIMIT %s""",
            (corpus_name, limit),
        )

    def obsolete(self, corpus_name, limit):
        return self._read(
            f"""SELECT r.* FROM market_intel.playerintel_rag_files r
                WHERE r.corpus_name<>%s OR NOT EXISTS (
                    SELECT 1 FROM market_intel.playerintel_signals s
                    JOIN market_intel.playerintel_articles a USING(article_id)
                    WHERE s.signal_id=r.signal_id AND {ELIGIBLE})
                ORDER BY r.created_at LIMIT %s""",
            (corpus_name, limit),
        )

    def _write(self, sql, params):
        with self.database.connection() as connection:
            with closing(connection.cursor()) as cursor:
                cursor.execute(sql, params)
            connection.commit()

    def stage(self, signal_id, corpus_name, source_uri):
        self._write(
            """INSERT INTO market_intel.playerintel_rag_files(signal_id,corpus_name,source_uri)
               VALUES(%s,%s,%s) ON CONFLICT(signal_id) DO NOTHING""",
            (signal_id, corpus_name, source_uri),
        )

    def indexed(self, signal_id, source_uri, file_name):
        self._write(
            """UPDATE market_intel.playerintel_rag_files SET rag_file_name=%s,indexed_at=now()
               WHERE signal_id=%s AND source_uri=%s""",
            (file_name, signal_id, source_uri),
        )

    def forget(self, signal_id):
        self._write(
            "DELETE FROM market_intel.playerintel_rag_files WHERE signal_id=%s",
            (signal_id,),
        )

    def game_evidence(self, corpus_name, home, away, game_date):
        records = self._read(
            f"""SELECT {FIELDS}, r.source_uri, r.rag_file_name,
                    EXISTS (
                        SELECT 1 FROM market_intel.playerintel_signals other
                        JOIN market_intel.playerintel_articles oa USING(article_id)
                        WHERE other.signal_id<>s.signal_id AND other.review_status='approved'
                          AND oa.processing_status='completed'
                          AND lower(btrim(other.player_name))=lower(btrim(s.player_name))
                          AND lower(btrim(other.team_name))=lower(btrim(s.team_name))
                          AND other.status_normalized<>s.status_normalized
                          AND other.status_normalized<>'unknown' AND s.status_normalized<>'unknown'
                          AND other.affected_game_date IS NOT DISTINCT FROM s.affected_game_date
                          AND abs(extract(epoch FROM other.observed_at-s.observed_at))<=604800
                    ) AS conflict
                FROM market_intel.playerintel_signals s
                JOIN market_intel.playerintel_articles a USING(article_id)
                JOIN market_intel.playerintel_rag_files r USING(signal_id)
                WHERE {ELIGIBLE} AND r.corpus_name=%s AND r.rag_file_name IS NOT NULL
                  AND lower(btrim(s.team_name)) IN (lower(btrim(%s)),lower(btrim(%s)))
                  AND (s.affected_game_date IS NULL OR s.affected_game_date=%s)
                  AND s.observed_at>=now()-interval '7 days'
                ORDER BY s.observed_at DESC,s.signal_id LIMIT 20""",
            (corpus_name, home, away, game_date),
        )
        for item in records:
            item["warnings"] = warnings_for(item)
        return records

    def consume_budget(self, subscriber_key):
        with self.database.connection() as connection:
            with closing(connection.cursor()) as cursor:
                cursor.execute(
                    """INSERT INTO market_intel.askmike_usage VALUES(%s,now(),1)
                       ON CONFLICT(subscriber_key) DO UPDATE SET
                         window_start=CASE WHEN askmike_usage.window_start<=now()-interval '1 hour'
                                           THEN now() ELSE askmike_usage.window_start END,
                         requests=CASE WHEN askmike_usage.window_start<=now()-interval '1 hour'
                                       THEN 1 ELSE askmike_usage.requests+1 END
                       WHERE askmike_usage.requests<20
                          OR askmike_usage.window_start<=now()-interval '1 hour'
                       RETURNING requests""",
                    (subscriber_key,),
                )
                allowed = cursor.fetchone() is not None
            connection.commit()
        return allowed
