"""
Database setup and session management (Phase 4: SQLite & PostgreSQL ready).

Configures SQLAlchemy engine, session factory, and declarative Base.
Supports SQLite (local/testing) and PostgreSQL (production with connection pooling).
"""

import logging

from sqlalchemy import create_engine, text
from sqlalchemy.orm import declarative_base, sessionmaker

from app.config import settings

logger = logging.getLogger(__name__)

_is_sqlite = settings.DATABASE_URL.startswith("sqlite")

if _is_sqlite:
    # SQLite requires check_same_thread=False for FastAPI's threaded usage
    engine = create_engine(
        settings.DATABASE_URL,
        connect_args={"check_same_thread": False},
        echo=settings.DEBUG,
    )
else:
    # Production PostgreSQL engine with connection pooling & health pre-ping
    engine = create_engine(
        settings.DATABASE_URL,
        pool_size=settings.DB_POOL_SIZE,
        max_overflow=settings.DB_MAX_OVERFLOW,
        pool_pre_ping=True,
        echo=settings.DEBUG,
    )

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db():
    """
    FastAPI dependency that yields a SQLAlchemy session.

    Ensures the session is properly closed after each request.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _ensure_sqlite_phase4_columns() -> None:
    """Safely add Phase 4 columns to pre-existing SQLite tables if upgrading in place."""
    if not _is_sqlite:
        return
    migrations = {
        "tasks": [
            ("workspace_id", "VARCHAR(36) NOT NULL DEFAULT 'default'"),
            ("created_by", "VARCHAR(36)"),
            ("active_provider", "VARCHAR(50)"),
            ("active_model", "VARCHAR(120)"),
            ("failover_status", "VARCHAR(50)"),
            ("failover_message", "TEXT"),
        ],
        "workflows": [
            ("workspace_id", "VARCHAR(36) NOT NULL DEFAULT 'default'"),
            ("created_by", "VARCHAR(36)"),
            ("active_provider", "VARCHAR(50)"),
            ("active_model", "VARCHAR(120)"),
            ("failover_status", "VARCHAR(50)"),
            ("failover_message", "TEXT"),
        ],
        "agent_jobs": [
            ("model_override", "VARCHAR(100)"),
            ("is_custom_agent", "BOOLEAN DEFAULT 0"),
        ],
        "projects": [
            ("workspace_id", "VARCHAR(36) NOT NULL DEFAULT 'default'"),
            ("created_by", "VARCHAR(36)"),
        ],
        "knowledge_documents": [
            ("workspace_id", "VARCHAR(36) NOT NULL DEFAULT 'default'"),
        ],
        "agent_traces": [
            ("workspace_id", "VARCHAR(36) NOT NULL DEFAULT 'default'"),
            ("model_used", "VARCHAR(100)"),
            ("estimated_cost_usd", "FLOAT"),
        ],
    }
    with engine.begin() as conn:
        for table, cols in migrations.items():
            existing = {
                row[1]
                for row in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
            }
            if not existing:
                continue
            for col_name, col_def in cols:
                if col_name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}"))
                    logger.info("Migrated SQLite table %s: added column %s", table, col_name)


def init_db() -> None:
    """
    Create all database tables defined by ORM models.

    In production with Alembic, schema migrations manage DDL changes while
    `create_all` remains idempotent for fresh environments.
    """
    logger.info("Initializing database tables (%s)...", "SQLite" if _is_sqlite else "PostgreSQL")
    Base.metadata.create_all(bind=engine)
    _ensure_sqlite_phase4_columns()
    logger.info("Database tables ready.")
