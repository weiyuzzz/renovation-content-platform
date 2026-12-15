"""One definition of current values across budgets, trend, batch totals and attribution."""
from sqlalchemy import func, select

from app.persistence import tables as db

METRICS = ("cost", "impressions", "clicks", "forms")


def current(actor):
    s, c = db.spend, db.spend_correction
    latest = select(c.c.spend_id, func.max(c.c.revision).label("revision")).where(
        c.c.seed_namespace == actor.seed_namespace).group_by(c.c.spend_id).subquery()
    source = s.outerjoin(latest, s.c.id == latest.c.spend_id).outerjoin(
        c, (c.c.spend_id == s.c.id) & (c.c.revision == latest.c.revision)
        & (c.c.seed_namespace == actor.seed_namespace))
    return select(
        s.c.id, s.c.campaign_id, s.c.day, s.c.batch_id, s.c.row_no, s.c.seed_namespace,
        func.coalesce(c.c.revision, 0).label("revision"),
        *(func.coalesce(c.c[key], s.c[key]).label(key) for key in METRICS),
    ).select_from(source).where(s.c.seed_namespace == actor.seed_namespace).subquery()
