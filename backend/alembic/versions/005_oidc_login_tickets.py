"""Add short-lived, one-time OIDC browser login tickets.

Revision ID: 005_oidc_login_tickets
Revises: 004_deliverable_versions
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "005_oidc_login_tickets"
down_revision: Union[str, None] = "004_deliverable_versions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("sso_login_tickets"):
        op.create_table(
            "sso_login_tickets",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("code_hash", sa.String(length=64), nullable=False, unique=True),
            sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.Column("consumed_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
        )
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("sso_login_tickets")}
    for name, column in (
        ("ix_sso_login_tickets_code_hash", "code_hash"),
        ("ix_sso_login_tickets_user_id", "user_id"),
    ):
        if name not in indexes:
            op.create_index(name, "sso_login_tickets", [column])


def downgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("sso_login_tickets"):
        return
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("sso_login_tickets")}
    for name in ("ix_sso_login_tickets_user_id", "ix_sso_login_tickets_code_hash"):
        if name in indexes:
            op.drop_index(name, table_name="sso_login_tickets")
    op.drop_table("sso_login_tickets")
