"""Add platforms column for catalog visibility per client surface.

Revision ID: 0068
Revises: 0067
Create Date: 2026-12-05
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0068"
down_revision: Union[str, None] = "0067"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLES = ("content", "series", "home_sections", "genres")


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(
            table,
            sa.Column(
                "platforms",
                postgresql.ARRAY(sa.Text()),
                nullable=False,
                server_default="{mobile,tv,web}",
            ),
        )


def downgrade() -> None:
    for table in _TABLES:
        op.drop_column(table, "platforms")