from __future__ import annotations

from pathlib import Path
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    pass


Path(settings.data_dir).mkdir(parents=True, exist_ok=True)
engine = create_engine(f"sqlite:///{settings.db_path}", echo=False, future=True)
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)


def initialize_database() -> None:
    import app.models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _migrate_graph_columns(engine)
    _migrate_profile_columns(engine)
    _migrate_qa_oracle_tables(engine)


def _migrate_graph_columns(database_engine=engine) -> None:
    """Keep databases created before commit-scoped graphs readable."""
    inspector = inspect(database_engine)
    with database_engine.begin() as connection:
        for table in ("code_nodes", "graph_edges"):
            if table not in inspector.get_table_names():
                continue
            if "snapshot_id" not in {column["name"] for column in inspector.get_columns(table)}:
                connection.execute(text(f"ALTER TABLE {table} ADD COLUMN snapshot_id INTEGER"))


def _migrate_profile_columns(database_engine=engine) -> None:
    """Add profile identity columns to databases created before profile support."""
    inspector = inspect(database_engine)
    columns = {
        "analysis_artifacts": [("profile_id", "INTEGER"), ("profile_name", "VARCHAR(64) DEFAULT 'DEFAULT'"),
                               ("profile_configuration_hash", "VARCHAR(64) DEFAULT ''"), ("profile_configuration_version", "INTEGER DEFAULT 1")],
        "feature_records": [("profile_id", "INTEGER"), ("profile_name", "VARCHAR(64) DEFAULT 'DEFAULT'"),
                            ("profile_configuration_hash", "VARCHAR(64) DEFAULT ''"), ("profile_configuration_version", "INTEGER DEFAULT 1")],
        "risk_assessments": [("profile_id", "INTEGER"), ("profile_name", "VARCHAR(64) DEFAULT 'DEFAULT'"),
                              ("profile_configuration_hash", "VARCHAR(64) DEFAULT ''"), ("profile_configuration_version", "INTEGER DEFAULT 1")],
    }
    with database_engine.begin() as connection:
        for table, additions in columns.items():
            if table not in inspector.get_table_names():
                continue
            existing = {column["name"] for column in inspector.get_columns(table)}
            for name, definition in additions:
                if name not in existing:
                    connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {definition}"))


def _migrate_qa_oracle_tables(database_engine=engine) -> None:
    """Recreate QA Oracle tables when an incompatible pre-release schema is present.

    The feature is still pre-release, so dropping and recreating is safer than
    attempting a complex SQLite column migration for the old broken schema.
    """
    inspector = inspect(database_engine)
    tables = inspector.get_table_names()
    if "branch_impact_analyses" not in tables:
        return

    expected_columns = {
        "status",
        "is_bug_fix",
        "is_bug_fix_manual",
        "error_message",
        "computed_at",
        "cached_until",
    }
    existing = {column["name"] for column in inspector.get_columns("branch_impact_analyses")}

    # Non-destructive: add the cache payload column (Task 1.7) if missing.
    if "payload" not in existing:
        with database_engine.begin() as connection:
            connection.execute(
                text("ALTER TABLE branch_impact_analyses ADD COLUMN payload JSON")
            )
        existing.add("payload")

    if expected_columns.issubset(existing):
        return

    qa_oracle_tables = [
        "test_recommendations",
        "impact_nodes",
        "symbol_changes",
        "branch_impact_analyses",
    ]
    with database_engine.begin() as connection:
        for table in qa_oracle_tables:
            if table in tables:
                connection.execute(text(f"DROP TABLE IF EXISTS {table}"))


def get_db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
