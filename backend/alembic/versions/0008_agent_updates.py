"""Per-node agent rollout settings and recent attempts."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0008"
down_revision = "0007"
branch_labels = depends_on = None


def upgrade():
    op.create_table("agent_updates",
        sa.Column("node_id", sa.String(64), sa.ForeignKey("cluster_nodes.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("automatic", sa.Boolean(), nullable=False),
        sa.Column("history", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False))


def downgrade():
    op.drop_table("agent_updates")
