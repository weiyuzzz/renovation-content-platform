from alembic import context

from app.core.config import Settings
from app.core.database import make_engine
from app.persistence.tables import metadata


def run_migrations() -> None:
    settings = Settings()
    settings.validate_startup()
    url = settings.database_url
    if url is None:
        raise RuntimeError("Set APP_DB_HOST, APP_DB_USER, APP_DB_PASSWORD and APP_DB_NAME.")

    if context.is_offline_mode():
        context.configure(url=url, target_metadata=metadata, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
        return

    engine = make_engine(url)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


run_migrations()
