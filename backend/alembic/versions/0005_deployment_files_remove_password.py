"""Snapshot deployment files and remove persisted SSH passwords.

Revision ID: 0005
Revises: 0004
"""
from alembic import context, op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def _columns(table):
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade():
    offline = context.is_offline_mode()
    if offline or "config_files" not in _columns("cluster_deployments"):
        op.add_column("cluster_deployments", sa.Column("config_files", sa.JSON(), nullable=True))
    if offline or "ssh_password" in _columns("cluster_nodes"):
        op.execute("UPDATE cluster_nodes SET ssh_password = NULL")
        op.drop_column("cluster_nodes", "ssh_password")


def downgrade():
    op.add_column("cluster_nodes", sa.Column("ssh_password", sa.String(512), nullable=True))
    op.drop_column("cluster_deployments", "config_files")
