from alembic import op

revision = "0004_citation_evidence_index"
down_revision = "0003_artifact_attempts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(op.f("ix_citations_evidence_id"), "citations", ["evidence_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_citations_evidence_id"), table_name="citations")
