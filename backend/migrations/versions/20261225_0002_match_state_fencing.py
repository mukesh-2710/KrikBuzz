"""add match state fencing and sequence guard

Revision ID: 0002_match_state
Revises: 0001_initial
Create Date: 2026-12-25
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_match_state"
down_revision: Union[str, Sequence[str], None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if "match_state" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "match_state",
        sa.Column("match_id", sa.String(length=40), primary_key=True),
        sa.Column("seq", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("fencing_token", sa.Integer(), nullable=True),
        sa.Column("leader_instance", sa.String(length=80), nullable=True),
    )


def downgrade() -> None:
    bind = op.get_bind()
    if "match_state" not in sa.inspect(bind).get_table_names():
        return
    op.drop_table("match_state")
