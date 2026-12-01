"""procrastinate 3.12 pre-migrations

Procrastinate 3.12 splits its schema change in two, the expand/contract pattern:
- "pre" files (this migration) only add things: a lock_mode column, procrastinate_defer_jobs_v2
  and its type, defer_periodic_job_v3, a better lock index. 3.11 code keeps working on the
  result, so this can run while old API and worker pods are still up during a rollout.
- "post" files drop what 3.11 code calls (procrastinate_defer_jobs_v1, defer_periodic_job_v2)
  and the old index. They belong in a later migration, deployed only after every pod runs 3.12;
  run now, the old worker would fail for the minute the rollout takes.

The files are copies (migrations/sql/procrastinate/), for the reason given in d2db981322c5.
03.12.00_03 builds an index CONCURRENTLY, which Postgres refuses inside a transaction: it runs
in an autocommit block, after the first two files are committed.

Revision ID: 41ab03f12a75
Revises: 69836a83a288
Create Date: 2026-12-01 15:14:13.233193

"""

from collections.abc import Sequence
from pathlib import Path

from alembic import op
from sqlalchemy.util import await_only

# revision identifiers, used by Alembic.
revision: str = "41ab03f12a75"
down_revision: str | Sequence[str] | None = "69836a83a288"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQL = Path(__file__).parent.parent / "sql" / "procrastinate"
IN_TRANSACTION = (
    "03.12.00_01_pre_add_lock_mode.sql",
    "03.12.00_02_pre_retry_job_fail_on_queueing_lock_conflict.sql",
)
CONCURRENT = "03.12.00_03_pre_add_todo_doing_lock_index.sql"
DOWNGRADE = "3.12.0-pre-downgrade.sql"


def run_script(sql: str) -> None:
    """A multi-statement script through asyncpg's simple query protocol (see d2db981322c5)."""
    raw = op.get_bind().connection.driver_connection
    assert raw is not None  # noqa: S101  (always set inside a migration)
    await_only(raw.execute(sql))


def upgrade() -> None:
    for name in IN_TRANSACTION:
        run_script((SQL / name).read_text(encoding="utf-8"))
    with op.get_context().autocommit_block():
        run_script((SQL / CONCURRENT).read_text(encoding="utf-8"))


def downgrade() -> None:
    run_script((SQL / DOWNGRADE).read_text(encoding="utf-8"))
