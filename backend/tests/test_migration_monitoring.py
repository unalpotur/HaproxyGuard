"""Verify production migrations instead of letting create_all hide missing columns."""
import asyncio
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

from sqlalchemy import inspect, select
from sqlalchemy.ext.asyncio import create_async_engine

from app.orm import Base, ClusterNodeRow

BACKEND = Path(__file__).resolve().parents[1]


def migrate(url, revision, operation="upgrade"):
    env = {**os.environ, "DATABASE_URL": url}
    result = subprocess.run([sys.executable, "-m", "alembic", operation, revision],
                            cwd=BACKEND, env=env, capture_output=True, text=True, timeout=40)
    assert result.returncode == 0, result.stdout + result.stderr


def test_production_migrations_match_orm_and_preserve_existing_node(tmp_path):
    path = tmp_path / "migration.db"
    url = "sqlite+aiosqlite:///" + path.as_posix()
    migrate(url, "0002")
    with sqlite3.connect(path) as db:
        db.execute("""INSERT INTO cluster_nodes
            (id,name,address,labels,enrolled_at,metrics,token_hash,version_counter)
            VALUES ('old-node','Existing edge','127.0.0.1','{}','2026-01-01','{}','hash',0)""")
    migrate(url, "0004")
    with sqlite3.connect(path) as db:
        db.execute("UPDATE cluster_nodes SET ssh_password='synthetic-legacy-password'")
    migrate(url, "head")
    with sqlite3.connect(path) as db:
        assert "ssh_password" not in {row[1] for row in db.execute("PRAGMA table_info(cluster_nodes)")}

    async def verify():
        engine = create_async_engine(url)
        try:
            async with engine.connect() as conn:
                def check_schema(sync):
                    actual = inspect(sync)
                    for table in Base.metadata.sorted_tables:
                        assert actual.has_table(table.name), table.name
                        actual_columns = {c["name"] for c in actual.get_columns(table.name)}
                        assert set(table.columns.keys()) <= actual_columns, table.name
                await conn.run_sync(check_schema)
                row = (await conn.execute(select(ClusterNodeRow))).mappings().one()
                assert row["name"] == "Existing edge"
                assert row["service_status"] == "unknown"
                assert row["deploy_status"] == "pending"
        finally:
            await engine.dispose()

    asyncio.run(verify())
    migrate(url, "0002", "downgrade")
    migrate(url, "head")
    asyncio.run(verify())
