"""add device_tokens

Revision ID: c3d9e5a1b7f4
Revises: 1eba72d99965
Create Date: 2027-01-01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c3d9e5a1b7f4"
down_revision: Union[str, Sequence[str], None] = "1eba72d99965"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # The app's create_all() may already have made this table.
    if not sa.inspect(op.get_bind()).has_table("device_tokens"):
        op.create_table(
            "device_tokens",
            sa.Column("token", sa.String(length=512), primary_key=True),
            sa.Column("platform", sa.String(length=20), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )


def downgrade() -> None:
    op.drop_table("device_tokens")
