"""Multi-Provider LLM Configuration & Automatic Failover Schema

Revision ID: 002_llm_provider_failover
Revises: 001_phase4
Create Date: 2026-12-03
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "002_llm_provider_failover"
down_revision: Union[str, None] = "001_phase4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    from app.database import Base, _ensure_sqlite_phase4_columns
    import app.models  # noqa: F401
    import sqlalchemy as sa

    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)
    if bind.dialect.name == "sqlite":
        _ensure_sqlite_phase4_columns()
    else:
        inspector = sa.inspect(bind)
        for table in ("tasks", "workflows"):
            existing_columns = {column["name"] for column in inspector.get_columns(table)}
            for name, column_type in (
                ("active_provider", sa.String(50)),
                ("active_model", sa.String(120)),
                ("failover_status", sa.String(50)),
                ("failover_message", sa.Text()),
            ):
                if name not in existing_columns:
                    op.add_column(table, sa.Column(name, column_type, nullable=True))


def downgrade() -> None:
    op.drop_table("llm_failover_events")
    op.drop_table("llm_provider_configs")
