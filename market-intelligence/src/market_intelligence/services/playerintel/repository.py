"""Playerintel publication storage, claim fencing and public read queries."""

from __future__ import annotations

import logging
import uuid
from contextlib import closing

from market_intelligence.services.playerintel.policy import warnings_for
from market_intelligence.shared.database import Database
from market_intelligence.shared.injury_extraction import (
    InjurySignalDraft,
)

logger = logging.getLogger(__name__)


class PlayerintelRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def claim(self, *, url: str, title: str, digest: str) -> tuple[str, str] | None:
        token = str(uuid.uuid4())
        with self.database.connection() as connection:
            with closing(connection.cursor()) as cursor:
                cursor.execute(
                    """INSERT INTO market_intel.playerintel_articles
                       (source_url,title,content_sha256,processing_status,claim_token,lease_until)
                       VALUES (%s,%s,%s,'processing',%s,now()+interval '30 minutes')
                       ON CONFLICT (source_url) DO UPDATE SET
                           title=EXCLUDED.title, content_sha256=EXCLUDED.content_sha256,
                           processing_status='processing', claim_token=EXCLUDED.claim_token,
                           lease_until=EXCLUDED.lease_until, observed_at=now(),
                           error_code=NULL, attempts=playerintel_articles.attempts+1
                       WHERE (playerintel_articles.processing_status <> 'processing'
                              OR playerintel_articles.lease_until < now())
                         AND (playerintel_articles.processing_status <> 'completed'
                              OR playerintel_articles.content_sha256 <> EXCLUDED.content_sha256)
                       RETURNING article_id""",
                    (url, title[:300], digest, token),
                )
                row = cursor.fetchone()
            connection.commit()
        return (str(row[0]), token) if row else None

    def complete(
        self, article_id: str, token: str, signals: list[InjurySignalDraft]
    ) -> None:
        with self.database.connection() as connection:
            with closing(connection.cursor()) as cursor:
                cursor.execute(
                    """UPDATE market_intel.playerintel_articles
                       SET processing_status='completed', completed_at=now(), error_code=NULL
                       WHERE article_id=%s AND claim_token=%s AND processing_status='processing'
                       RETURNING article_id""",
                    (article_id, token),
                )
                if cursor.fetchone() is None:
                    raise RuntimeError("Playerintel processing lease was superseded.")
                cursor.execute(
                    "DELETE FROM market_intel.playerintel_signals WHERE article_id=%s",
                    (article_id,),
                )
                for signal in signals:
                    cursor.execute(
                        """INSERT INTO market_intel.playerintel_signals
                           (article_id,player_name,team_name,affected_game_date,status_normalized,
                            claim_state,confidence,game_link_status,evidence_quote)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (
                            article_id,
                            signal.player_name,
                            signal.team_name,
                            signal.affected_game_date,
                            signal.status_normalized.value,
                            signal.claim_state.value,
                            signal.confidence.value,
                            signal.game_link_status.value,
                            signal.evidence_quote[:240],
                        ),
                    )
            connection.commit()

    def fail(self, article_id: str, token: str, error_code: str) -> None:
        with self.database.connection() as connection:
            with closing(connection.cursor()) as cursor:
                cursor.execute(
                    """UPDATE market_intel.playerintel_articles
                       SET processing_status='failed', error_code=%s
                       WHERE article_id=%s AND claim_token=%s AND processing_status='processing'""",
                    (error_code, article_id, token),
                )
            connection.commit()

    def list_injuries(self, *, player, team, status, limit, offset) -> list[dict]:
        clauses = ["s.review_status='approved'", "a.processing_status='completed'"]
        params = []
        for expression, value in (
            ("s.player_name ILIKE %s", f"%{player}%" if player else None),
            ("s.team_name ILIKE %s", f"%{team}%" if team else None),
            ("s.status_normalized=%s", status),
        ):
            if value:
                clauses.append(expression)
                params.append(value)
        params.extend([limit, offset])
        with self.database.connection() as connection:
            with closing(connection.cursor()) as cursor:
                cursor.execute("BEGIN READ ONLY")
                cursor.execute("SET LOCAL statement_timeout = '8s'")
                cursor.execute(
                    f"""SELECT s.signal_id,s.player_name,s.team_name,s.affected_game_date,
                               s.status_normalized,s.claim_state,s.confidence,s.game_link_status,
                               s.evidence_quote,s.observed_at,s.approval_policy,a.title,a.source_url,
                               EXISTS (
                                   SELECT 1 FROM market_intel.playerintel_signals other
                                   JOIN market_intel.playerintel_articles oa USING (article_id)
                                   WHERE other.signal_id<>s.signal_id
                                     AND other.review_status='approved'
                                     AND oa.processing_status='completed'
                                     AND lower(btrim(other.player_name))=lower(btrim(s.player_name))
                                     AND lower(btrim(other.team_name))=lower(btrim(s.team_name))
                                     AND other.status_normalized<>'unknown'
                                     AND s.status_normalized<>'unknown'
                                     AND other.status_normalized<>s.status_normalized
                                     AND (other.affected_game_date=s.affected_game_date
                                          OR (other.affected_game_date IS NULL
                                              AND s.affected_game_date IS NULL))
                                     AND abs(extract(epoch FROM other.observed_at-s.observed_at))<=604800
                               ) AS conflict
                        FROM market_intel.playerintel_signals s
                        JOIN market_intel.playerintel_articles a USING (article_id)
                        WHERE {" AND ".join(clauses)}
                        ORDER BY s.observed_at DESC,s.signal_id LIMIT %s OFFSET %s""",
                    tuple(params),
                )
                fields = [column[0] for column in cursor.description]
                items = [dict(zip(fields, row)) for row in cursor.fetchall()]
            connection.rollback()
        for item in items:
            item["warnings"] = warnings_for(item)
            item["approval"] = "automatic"
            item["signal_id"] = str(item["signal_id"])
        return items
