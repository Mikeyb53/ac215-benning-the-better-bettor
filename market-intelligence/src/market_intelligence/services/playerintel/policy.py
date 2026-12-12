"""Playerintel source allowlist, publication policy and warning labels."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from urllib.parse import urlsplit

from market_intelligence.shared.public_sources import (
    PublicSourceError,
    canonicalize_public_url,
)

logger = logging.getLogger(__name__)


FEED_URL = "https://collegefootballnews.com/feed"


MAX_ITEMS = 100


NOTICE = (
    "Automatically approved source reports, not independently verified medical facts. "
    "Reports may be incomplete, conflicting, or outdated. No forecast adjustment is made."
)


def source_url(value: str) -> str:
    url = canonicalize_public_url(value)
    if urlsplit(url).hostname not in {
        "collegefootballnews.com",
        "www.collegefootballnews.com",
    }:
        raise PublicSourceError(
            "Playerintel only accepts College Football News article links."
        )
    return url


def warnings_for(item: dict) -> list[str]:
    warnings = ["automatically_approved", "publication_time_unverified"]
    if item["confidence"] == "low":
        warnings.append("low_confidence")
    if item["claim_state"] != "confirmed":
        warnings.append("unconfirmed_report")
    if item["game_link_status"] == "unresolved":
        warnings.append("unresolved_game")
    if item["conflict"]:
        warnings.append("conflicting_reports")
    if (datetime.now(timezone.utc) - item["observed_at"]).total_seconds() > 7 * 86400:
        warnings.append("stale_report")
    return warnings
