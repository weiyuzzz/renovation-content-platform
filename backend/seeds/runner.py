from sqlalchemy import delete, func, insert, select

from app.core.seed_policy import DATASET, require_seed_target
from app.persistence import tables
from seeds.dataset import build_rows


def dataset_counts(connection):
    return {
        table.name: connection.scalar(
            select(func.count()).select_from(table).where(table.c.seed_namespace == DATASET)
        )
        for table in tables.metadata.sorted_tables
        if table is not tables.seed_dataset
    }


def initialize(settings, engine, *, reset=False):
    require_seed_target(settings, engine)
    with engine.begin() as connection:
        marker = connection.scalar(
            select(tables.seed_dataset.c.name).where(tables.seed_dataset.c.name == DATASET).with_for_update()
        )
        if marker and not reset:
            return dataset_counts(connection)

        if marker:
            for table in reversed(tables.metadata.sorted_tables):
                if table is not tables.seed_dataset:
                    connection.execute(delete(table).where(table.c.seed_namespace == DATASET))
        else:
            connection.execute(insert(tables.seed_dataset).values(name=DATASET))

        for table, rows in build_rows().items():
            if rows:
                connection.execute(insert(table), [{**row, "seed_namespace": DATASET} for row in rows])
        return dataset_counts(connection)
