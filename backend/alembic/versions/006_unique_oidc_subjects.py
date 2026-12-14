"""Enforce one OIDC subject per account.

Revision ID: 006_unique_oidc_subjects
Revises: 005_oidc_login_tickets
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "006_unique_oidc_subjects"
down_revision: Union[str, None] = "005_oidc_login_tickets"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("users"):
        return
    columns = {column["name"] for column in inspector.get_columns("users")}
    if "sso_subject" not in columns:
        op.add_column("users", sa.Column("sso_subject", sa.String(length=255), nullable=True))
    duplicates = bind.execute(sa.text(
        "SELECT sso_subject FROM users WHERE sso_subject IS NOT NULL "
        "GROUP BY sso_subject HAVING COUNT(*) > 1 LIMIT 1"
    )).first()
    if duplicates:
        raise RuntimeError("Cannot enforce unique OIDC subjects: duplicate sso_subject values already exist.")
    indexes = {index["name"]: index for index in sa.inspect(bind).get_indexes("users")}
    if "ix_users_sso_subject" not in indexes:
        op.create_index("ix_users_sso_subject", "users", ["sso_subject"], unique=True)
    elif not indexes["ix_users_sso_subject"].get("unique"):
        op.drop_index("ix_users_sso_subject", table_name="users")
        op.create_index("ix_users_sso_subject", "users", ["sso_subject"], unique=True)


def downgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("users"):
        return
    indexes = {index["name"] for index in sa.inspect(bind).get_indexes("users")}
    if "ix_users_sso_subject" in indexes:
        op.drop_index("ix_users_sso_subject", table_name="users")
