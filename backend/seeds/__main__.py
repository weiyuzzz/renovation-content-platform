import argparse
import json
from pathlib import Path

from alembic import command
from alembic.config import Config

from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.database import make_engine
from app.core.seed_policy import DATASET, require_mock_data
from seeds.dataset import fixture_id
from seeds.runner import initialize


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize or reset an isolated P0 mock dataset.")
    parser.add_argument("command", choices=("init", "reset"))
    options = parser.parse_args()

    settings = Settings()
    try:
        require_mock_data(settings)
    except (PermissionError, RuntimeError) as error:
        parser.exit(2, f"{error}\n")
    url = settings.database_url
    if url is None:
        parser.exit(2, "Set the development database connection environment variables.\n")

    engine = make_engine(url)
    try:
        command.upgrade(Config(str(Path(__file__).resolve().parents[1] / "alembic.ini")), "head")
        counts = initialize(settings, engine, reset=options.command == "reset")
    except SQLAlchemyError:
        parser.exit(1, "Seed failed. Check connectivity, Alembic migration, data conflicts, and environment.\n")
    finally:
        engine.dispose()
    print(json.dumps({
        "mode": "mock", "dataset": DATASET, "counts": counts,
        "mock_operator_id": fixture_id("user", 1),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
