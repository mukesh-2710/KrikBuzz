"""add authoritative match cutoff state

Revision ID: 0004_match_cutoff
Revises: 0002_match_state
Create Date: 2026-12-25
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004_match_cutoff"
down_revision: Union[str, Sequence[str], None] = "0002_match_state"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("match_state")}
    if "innings" not in columns:
        op.add_column("match_state", sa.Column("innings", sa.Integer(), nullable=False, server_default="1"))
    if "over_number" not in columns:
        op.add_column("match_state", sa.Column("over_number", sa.Integer(), nullable=False, server_default="1"))


def downgrade() -> None:
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("match_state")}
    if "over_number" in columns:
        op.drop_column("match_state", "over_number")
    if "innings" in columns:
        op.drop_column("match_state", "innings")
