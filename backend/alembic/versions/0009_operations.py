"""Staged configuration plans and minute-level service observations."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0009"
down_revision = "0008"
branch_labels = depends_on = None


def upgrade():
    data = sa.JSON().with_variant(JSONB(), "postgresql")
    op.create_table("service_minutes",
        sa.Column("node_id", sa.String(64), sa.ForeignKey("cluster_nodes.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("minute", sa.Integer, primary_key=True, index=True),
        sa.Column("running", sa.Boolean, nullable=False))
    op.create_table("config_rollouts",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("created", sa.Integer, nullable=False),
        sa.Column("due", sa.Integer, nullable=False, index=True),
        sa.Column("actor", sa.String(128), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("reason", sa.String(96), nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("files", data, nullable=False),
        sa.Column("digest", sa.String(32), nullable=False),
        sa.Column("targets", data, nullable=False),
        sa.Column("batch", sa.Integer, nullable=False),
        sa.Column("pause", sa.Integer, nullable=False),
        sa.Column("steps", data, nullable=False))


def downgrade():
    op.drop_table("config_rollouts")
    op.drop_table("service_minutes")
