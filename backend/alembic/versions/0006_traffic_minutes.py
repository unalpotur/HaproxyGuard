"""Store bounded per-node traffic history."""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("traffic_minutes",
        sa.Column("node_id", sa.String(64), sa.ForeignKey("cluster_nodes.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("minute", sa.Integer(), primary_key=True),
        sa.Column("requests", sa.Integer(), nullable=True),
        sa.Column("sessions", sa.Integer(), nullable=True))
    op.create_index("ix_traffic_minutes_minute", "traffic_minutes", ["minute"])


def downgrade():
    op.drop_table("traffic_minutes")
