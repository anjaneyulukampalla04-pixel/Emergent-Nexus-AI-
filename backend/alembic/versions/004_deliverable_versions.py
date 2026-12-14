"""Add deliverable version metadata.

Revision ID: 004_deliverable_versions
Revises: 003_workspace_invitations
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "004_deliverable_versions"
down_revision: Union[str, None] = "003_workspace_invitations"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("deliverables"):
        return
    columns = {column["name"] for column in inspector.get_columns("deliverables")}
    if "version_group" not in columns:
        op.add_column("deliverables", sa.Column("version_group", sa.String(length=255), nullable=True))
    if "version_number" not in columns:
        op.add_column("deliverables", sa.Column("version_number", sa.Integer(), nullable=False, server_default="1"))
    inspector = sa.inspect(bind)
    indexes = {index["name"] for index in inspector.get_indexes("deliverables")}
    if "ix_deliverables_version_group" not in indexes:
        op.create_index("ix_deliverables_version_group", "deliverables", ["version_group"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("deliverables"):
        return
    indexes = {index["name"] for index in inspector.get_indexes("deliverables")}
    if "ix_deliverables_version_group" in indexes:
        op.drop_index("ix_deliverables_version_group", table_name="deliverables")
    columns = {column["name"] for column in inspector.get_columns("deliverables")}
    if "version_number" in columns:
        op.drop_column("deliverables", "version_number")
    if "version_group" in columns:
        op.drop_column("deliverables", "version_group")
