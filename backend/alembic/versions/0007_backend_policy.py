"""Per-server backend monitoring preferences."""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("backend_policies",
        sa.Column("node_id", sa.String(64), sa.ForeignKey("cluster_nodes.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("pool", sa.String(256), primary_key=True),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("until", sa.DateTime(timezone=True)),
        sa.Column("muted", sa.Boolean(), nullable=False),
        sa.Column("mute_until", sa.DateTime(timezone=True)),
        sa.Column("actor", sa.String(128), nullable=False))


def downgrade():
    op.drop_table("backend_policies")
