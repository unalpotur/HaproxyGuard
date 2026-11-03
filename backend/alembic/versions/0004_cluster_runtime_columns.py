"""Reconcile cluster runtime columns omitted by the older production migrations.

Revision ID: 0004
Revises: 0003
"""
from alembic import context, op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def _columns():
    return [
        sa.Column("ssh_host", sa.String(256), nullable=True),
        sa.Column("ssh_user", sa.String(128), nullable=True),
        sa.Column("ssh_password", sa.String(512), nullable=True),
        sa.Column("deploy_status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("service_status", sa.String(32), nullable=False, server_default="unknown"),
        sa.Column("last_action_result", sa.JSON(), nullable=True),
        sa.Column("pending_action", sa.JSON(), nullable=True),
    ]


def upgrade():
    # Development databases may already have these columns from create_all.
    existing = set() if context.is_offline_mode() else {
        col["name"] for col in sa.inspect(op.get_bind()).get_columns("cluster_nodes")
    }
    for column in _columns():
        if column.name not in existing:
            op.add_column("cluster_nodes", column)


def downgrade():
    existing = {column.name for column in _columns()} if context.is_offline_mode() else {
        col["name"] for col in sa.inspect(op.get_bind()).get_columns("cluster_nodes")
    }
    for column in reversed(_columns()):
        if column.name in existing:
            op.drop_column("cluster_nodes", column.name)
