"""procrastinate 3.12 post-migrations

The "contract" half of the Procrastinate 3.12 upgrade (the "expand" half is 41ab03f12a75): drop
procrastinate_defer_jobs_v1, its type and defer_periodic_job_v2, which only 3.11 code called, and
the (id, lock) index the new lock index replaced. Shipped one deploy after 41ab03f12a75, once
every pod ran 3.12 (verified on staging 2026-12-01).

03.12.00_51 drops an index CONCURRENTLY, which Postgres refuses inside a transaction: it runs in
an autocommit block, after 03.12.00_50 is committed.

Revision ID: e1c4a512b083
Revises: 41ab03f12a75
Create Date: 2026-12-01 15:35:00.000000

"""

from collections.abc import Sequence
from pathlib import Path

from alembic import op
from sqlalchemy.util import await_only

# revision identifiers, used by Alembic.
revision: str = "e1c4a512b083"
down_revision: str | Sequence[str] | None = "41ab03f12a75"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQL = Path(__file__).parent.parent / "sql" / "procrastinate"
IN_TRANSACTION = "03.12.00_50_post_add_lock_mode.sql"
CONCURRENT = "03.12.00_51_post_drop_id_lock_index.sql"
DOWNGRADE = "3.12.0-post-downgrade.sql"


def run_script(sql: str) -> None:
    """A multi-statement script through asyncpg's simple query protocol (see d2db981322c5)."""
    raw = op.get_bind().connection.driver_connection
    assert raw is not None  # noqa: S101  (always set inside a migration)
    await_only(raw.execute(sql))


def upgrade() -> None:
    run_script((SQL / IN_TRANSACTION).read_text(encoding="utf-8"))
    with op.get_context().autocommit_block():
        run_script((SQL / CONCURRENT).read_text(encoding="utf-8"))


def downgrade() -> None:
    run_script((SQL / DOWNGRADE).read_text(encoding="utf-8"))
