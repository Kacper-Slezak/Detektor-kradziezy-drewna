"""archiwizacja czujników: kto, kiedy i dlaczego wycofał czujnik na stałe

Revision ID: c5e8a2d71f30
Revises: 7d41b8c52e90
Create Date: 2026-12-01 12:00:00.000000

Zarchiwizowany czujnik znika z mapy i list, jego ramki są odrzucane, a alarmy i wydania
zostają jako ewidencja. Archiwizacja jest nieodwracalna. Istniejące wiersze: NULL = nie
zarchiwizowany.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c5e8a2d71f30"
down_revision: Union[str, Sequence[str], None] = "7d41b8c52e90"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("sensors", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("sensors", sa.Column("archived_by", sa.String(length=50), nullable=True))
    op.add_column("sensors", sa.Column("archive_reason", sa.String(length=500), nullable=True))


def downgrade() -> None:
    op.drop_column("sensors", "archive_reason")
    op.drop_column("sensors", "archived_by")
    op.drop_column("sensors", "archived_at")
