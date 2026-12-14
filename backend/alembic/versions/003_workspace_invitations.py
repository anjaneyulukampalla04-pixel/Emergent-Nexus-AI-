"""Add expiring, one-time workspace invitations.

Revision ID: 003_workspace_invitations
Revises: 002_llm_provider_failover
Create Date: 2026-12-13
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "003_workspace_invitations"
down_revision: Union[str, None] = "002_llm_provider_failover"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("workspace_invitations"):
        op.create_table(
            "workspace_invitations",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("workspace_id", sa.String(length=36), sa.ForeignKey("workspaces.id"), nullable=False),
            sa.Column("email", sa.String(length=255), nullable=False),
            sa.Column("role", sa.String(length=30), nullable=False),
            sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
            sa.Column("invited_by", sa.String(length=36), nullable=True),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.Column("accepted_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
        )

    # Revision 001 uses current ORM metadata on fresh installs, which may have
    # already created this table and its indexes. Add only indexes that are absent.
    inspector = sa.inspect(bind)
    existing_indexes = {index["name"] for index in inspector.get_indexes("workspace_invitations")}
    for name, column in (
        ("ix_workspace_invitations_workspace_id", "workspace_id"),
        ("ix_workspace_invitations_email", "email"),
        ("ix_workspace_invitations_token_hash", "token_hash"),
    ):
        if name not in existing_indexes:
            op.create_index(name, "workspace_invitations", [column])


def downgrade() -> None:
    op.drop_index("ix_workspace_invitations_token_hash", table_name="workspace_invitations")
    op.drop_index("ix_workspace_invitations_email", table_name="workspace_invitations")
    op.drop_index("ix_workspace_invitations_workspace_id", table_name="workspace_invitations")
    op.drop_table("workspace_invitations")
