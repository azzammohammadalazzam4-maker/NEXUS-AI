"""Database engine, session factory, and a small ordered migration runner.

The baseline migration creates the schema from the ORM metadata; later
migrations are Python callables that receive a connection. Every applied
migration is recorded in ``schema_migrations`` so upgrades are idempotent.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from nexus.logging_setup import get_logger
from nexus.storage.models import Base, SchemaMigration

logger = get_logger(__name__)

Migration = tuple[int, str, Callable[[Engine], None]]


def _baseline(engine: Engine) -> None:
    Base.metadata.create_all(engine)


def _add_task_meta_index(engine: Engine) -> None:
    with engine.begin() as conn:
        exists = conn.execute(text("PRAGMA index_list('tasks')")).fetchall()
        names = {row[1] for row in exists}
        if "ix_tasks_status_created" not in names:
            conn.execute(text("CREATE INDEX ix_tasks_status_created ON tasks (status, created_at)"))


MIGRATIONS: list[Migration] = [
    (1, "baseline_schema", _baseline),
    (2, "tasks_status_index", _add_task_meta_index),
]


def create_engine_for(db_path: Path) -> Engine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    url = f"sqlite:///{db_path.as_posix()}"
    return create_engine(
        url,
        future=True,
        connect_args={"check_same_thread": False, "timeout": 30},
        pool_pre_ping=True,
    )


def run_migrations(engine: Engine) -> list[int]:
    Base.metadata.create_all(engine, tables=[SchemaMigration.__table__])
    applied: list[int] = []
    with Session(engine) as session:
        known = {row for row in session.scalars(select(SchemaMigration.version))}
    for version, name, func in sorted(MIGRATIONS, key=lambda m: m[0]):
        if version in known:
            continue
        func(engine)
        with Session(engine) as session:
            session.add(SchemaMigration(version=version, name=name))
            session.commit()
        applied.append(version)
        logger.info("applied migration %s (%s)", version, name)
    return applied


class Database:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.engine = create_engine_for(db_path)
        self.session_factory = sessionmaker(bind=self.engine, expire_on_commit=False, future=True)
        with self.engine.connect() as conn:
            conn.execute(text("PRAGMA journal_mode=WAL"))
            conn.execute(text("PRAGMA foreign_keys=ON"))
        run_migrations(self.engine)

    @contextmanager
    def session(self) -> Iterator[Session]:
        session = self.session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def dispose(self) -> None:
        self.engine.dispose()

    def backup(self, target: Path) -> Path:
        """Consistent online backup using SQLite's backup API."""
        import sqlite3

        target.parent.mkdir(parents=True, exist_ok=True)
        dest = sqlite3.connect(str(target))
        source = sqlite3.connect(str(self.db_path))
        try:
            source.backup(dest)
        finally:
            dest.close()
            source.close()
        return target

    def restore(self, source: Path) -> None:
        if not source.exists():
            raise FileNotFoundError(source)
        self.engine.dispose()
        Path(self.db_path).write_bytes(source.read_bytes())
        self.engine = create_engine_for(self.db_path)
        self.session_factory = sessionmaker(bind=self.engine, expire_on_commit=False, future=True)
        run_migrations(self.engine)
