"""Build the new operational due-time index from older encrypted V2 records while stopped."""
from datetime import datetime
from sqlalchemy import select

from app.core.config import Settings
from app.core.database import make_engine
from app.persistence import tables as db
from app.services.leads import Vault, reminder_time


def backfill(conn, settings):
    if settings.environment not in ("development", "testing") or settings.enable_mock_data:
        raise ValueError("仅限独立 V2 演练库。")
    if conn.scalar(select(db.seed_dataset.c.name).limit(1)):
        raise ValueError("不可使用 Mock 库。")
    lead = db.lead
    vault = None
    count = 0
    while True:
        rows = conn.execute(select(lead.c.id, lead.c.stage, lead.c.details).where(
            lead.c.reminder_pending, lead.c.seed_namespace.is_(None)).order_by(
            lead.c.id).limit(250).with_for_update()).all()
        if not rows:
            return count
        vault = vault or Vault(settings, conn)
        for row in rows:
            value = vault.open(row.details).get("next_at")
            due = reminder_time(row.stage, datetime.fromisoformat(value) if value else None)
            conn.execute(lead.update().where(lead.c.id == row.id).values(due_at=due, reminder_pending=False))
            count += 1


if __name__ == "__main__":
    config = Settings()
    config.validate_startup()
    engine = make_engine(config.database_url)
    try:
        with engine.begin() as connection:
            count = backfill(connection, config)
        print(f"已核对 {count} 份历史跟进。")
    finally:
        engine.dispose()
