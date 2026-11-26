"""Create the schema and add columns introduced after the first release.

``create_all`` only creates missing tables, so existing databases need the
small forward-only upgrades below. Each statement is idempotent and runs inside
the backend lifespan.
"""

from sqlalchemy import inspect, text

from src.config.database import Base, engine
from src.models import account, audit, checkpoint, correction, dataset, review, run  # noqa: F401

ADDED_COLUMNS = {
    'datasets': {'revision': 'INTEGER NOT NULL DEFAULT 1'},
    'analysis_runs': {
        'result_revision': 'INTEGER',
        'target_revision': 'INTEGER',
        'stats': 'JSON',
    },
    'reviews': {'result_revision': 'INTEGER'},
}


def _add_missing_columns():
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    with engine.begin() as connection:
        for table, columns in ADDED_COLUMNS.items():
            if table not in existing_tables:
                continue
            present = {column['name'] for column in inspector.get_columns(table)}
            for name, ddl in columns.items():
                if name not in present:
                    connection.execute(text(f'ALTER TABLE {table} ADD COLUMN {name} {ddl}'))


BACKFILLS = (
    ("UPDATE analysis_runs SET result_revision = 1 "
     "WHERE result IS NOT NULL AND result_revision IS NULL",),
    ("UPDATE reviews SET result_revision = 1 WHERE result_revision IS NULL",),
)


def _backfill():
    with engine.begin() as connection:
        for (statement,) in BACKFILLS:
            connection.execute(text(statement))


def bootstrap():
    Base.metadata.create_all(engine)
    _add_missing_columns()
    _backfill()
