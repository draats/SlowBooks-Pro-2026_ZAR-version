"""merge_upstream_v2_33_0_and_za_localization

Revision ID: 8e83c3cbbbe8
Revises: a1569c3e7d2b, c9f4a7b2e5d3
Create Date: 2026-12-20 17:40:49.657276

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8e83c3cbbbe8'
down_revision: Union[str, None] = ('a1569c3e7d2b', 'c9f4a7b2e5d3')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
