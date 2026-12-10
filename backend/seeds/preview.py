"""Run the localhost-only mock workspace without Docker or MySQL."""

import argparse
from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config
from sqlalchemy import URL

from app.core.config import Settings
from app.core.database import make_engine
from app.main import create_app
from seeds.runner import initialize


def main():
    backend = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=backend.parent / "data" / "preview")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    directory = args.directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    settings = Settings(
        environment="development", enable_mock_data=True, check_database=True,
        db_name="preview_dev", mock_material_directory=directory / "materials", minio_endpoint="",
    )
    url = URL.create("sqlite", database=str(directory / "preview_dev.sqlite"))
    engine = make_engine(url)
    try:
        config = Config(str(backend / "alembic.ini"))
        config.set_main_option("script_location", str(backend / "migrations"))
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        initialize(settings, engine)
    finally:
        engine.dispose()

    uvicorn.run(create_app(settings, preview_database=url), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
