"""za_merge_upstream_2_33_6

Revision ID: ba7aa1f63832
Revises: b9e4c2a1d8f3, d94b7c2e1755
Create Date: 2026-12-26 17:50:25.092246

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'ba7aa1f63832'
down_revision: Union[str, None] = ('b9e4c2a1d8f3', 'd94b7c2e1755')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
