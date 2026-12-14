"""Allow accounts to link identities from multiple OIDC providers.

Revision ID: 007_multi_oidc_identities
Revises: 006_unique_oidc_subjects
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "007_multi_oidc_identities"
down_revision: Union[str, None] = "006_unique_oidc_subjects"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("oidc_identities"):
        op.create_table(
            "oidc_identities",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("provider", sa.String(length=40), nullable=False),
            sa.Column("subject", sa.String(length=255), nullable=False),
            sa.Column("email", sa.String(length=255), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint("provider", "subject", name="uq_oidc_identity_provider_subject"),
        )
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("oidc_identities")}
    if "ix_oidc_identities_user_id" not in indexes:
        op.create_index("ix_oidc_identities_user_id", "oidc_identities", ["user_id"])


def downgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table("oidc_identities"):
        indexes = {item["name"] for item in sa.inspect(bind).get_indexes("oidc_identities")}
        if "ix_oidc_identities_user_id" in indexes:
            op.drop_index("ix_oidc_identities_user_id", table_name="oidc_identities")
        op.drop_table("oidc_identities")
