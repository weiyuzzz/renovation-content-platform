"""Provisional Q05 rule. All arguments are naive UTC database timestamps."""
from datetime import timedelta

BEIJING_OFFSET = timedelta(hours=8)


def valid_observation(published_at, observed_at, milestone, now):
    if observed_at is None or not published_at <= observed_at <= now:
        return False
    published = (published_at + BEIJING_OFFSET).date()
    observed = (observed_at + BEIJING_OFFSET).date()
    return (observed - published).days == milestone
