"""Application covers and featured listings."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("apps", sa.Column("cover", sa.String(2048), nullable=True))
    op.add_column(
        "apps", sa.Column("priority", sa.Integer(), server_default="0", nullable=False)
    )
    op.create_index("ix_apps_featured", "apps", ["priority", "deleted_at", "id"])


def downgrade() -> None:
    op.drop_index("ix_apps_featured", table_name="apps")
    op.drop_column("apps", "priority")
    op.drop_column("apps", "cover")
