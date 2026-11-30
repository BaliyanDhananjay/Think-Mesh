import sqlalchemy as sa
from alembic import op

revision = "0003_artifact_attempts"
down_revision = "0002_research"
branch_labels = None
depends_on = None

TABLES = (
    (
        "research_tasks",
        "research_tasks_research_id_task_key_search_query_key",
        "uq_research_tasks_attempt",
        ["task_key", "search_query"],
    ),
    ("sources", "sources_research_id_source_key_key", "uq_sources_attempt", ["source_key"]),
    ("evidence", "evidence_research_id_evidence_key_key", "uq_evidence_attempt", ["evidence_key"]),
)


def upgrade() -> None:
    for table, old, new, columns in TABLES:
        op.add_column(table, sa.Column("attempt", sa.Integer(), server_default="1", nullable=False))
        op.drop_constraint(old, table, type_="unique")
        op.create_unique_constraint(new, table, ["research_id", "attempt", *columns])
        op.alter_column(table, "attempt", server_default=None)


def downgrade() -> None:
    for table, old, new, columns in reversed(TABLES):
        op.drop_constraint(new, table, type_="unique")
        op.create_unique_constraint(old, table, ["research_id", *columns])
        op.drop_column(table, "attempt")
