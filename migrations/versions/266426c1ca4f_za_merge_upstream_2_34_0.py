"""za_merge_upstream_2_34_0

Revision ID: 266426c1ca4f
Revises: ba7aa1f63832, e5a8c1d7b3f2
Create Date: 2026-12-29 10:16:14.418887

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '266426c1ca4f'
down_revision: Union[str, None] = ('ba7aa1f63832', 'e5a8c1d7b3f2')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
